"""Command line: remember, query, timeline, search, stats, export, demo, mcp."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from graphmem import __version__
from graphmem.mcp import serve_stdio
from graphmem.store import MemoryStore, StoreError
from graphmem.temporal import TemporalError

DEFAULT_DB = "graphmem.sqlite3"


def _err(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


def _fact_line(fact: dict, *, status: str | None = None) -> str:
    end = fact["valid_to"] or "open"
    line = (
        f"[{fact['id']}] {fact['subject']} {fact['predicate']} -> {fact['object']} "
        f"({fact['valid_from']} .. {end})"
    )
    if status:
        line += f" {status}"
    return line


def _render_facts(facts: list[dict]) -> str:
    if not facts:
        return "(no facts)"
    return "\n".join(_fact_line(fact) for fact in facts)


def _open_store(args: argparse.Namespace) -> MemoryStore:
    return MemoryStore(args.db)


def _cmd_remember(args: argparse.Namespace) -> int:
    if args.db == ":memory:":
        raise SystemExit("error: remember needs a persistent --db file")
    try:
        with _open_store(args) as store:
            result = store.remember(
                args.subject,
                args.predicate,
                args.object,
                valid_from=args.valid_from,
                valid_to=args.valid_to,
                source=args.source,
            )
    except (StoreError, TemporalError, OSError) as exc:
        return _err(str(exc))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        verb = "created" if result["created"] else "already known"
        print(f"fact {result['id']} {verb}: {_fact_line(result['fact'])}")
    return 0


def _cmd_query(args: argparse.Namespace) -> int:
    try:
        with _open_store(args) as store:
            facts = store.query(
                subject=args.subject,
                predicate=args.predicate,
                obj=args.object,
                as_of=args.as_of,
                limit=args.limit,
            )
    except (StoreError, TemporalError, OSError) as exc:
        return _err(str(exc))
    if args.json:
        print(json.dumps({"as_of": args.as_of, "facts": facts}, indent=2))
    else:
        print(_render_facts(facts))
    return 0


def _cmd_timeline(args: argparse.Namespace) -> int:
    try:
        with _open_store(args) as store:
            rows = store.timeline(args.subject, args.predicate)
    except (StoreError, TemporalError, OSError) as exc:
        return _err(str(exc))
    if args.json:
        print(json.dumps({"subject": args.subject, "timeline": rows}, indent=2))
    else:
        if not rows:
            print("(no facts)")
        for fact in rows:
            print(_fact_line(fact, status="current" if fact["current"] else "closed"))
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    try:
        with _open_store(args) as store:
            facts = store.search(args.text, limit=args.limit)
    except (StoreError, OSError) as exc:
        return _err(str(exc))
    if args.json:
        print(json.dumps({"query": args.text, "facts": facts}, indent=2))
    else:
        print(_render_facts(facts))
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    try:
        with _open_store(args) as store:
            stats = store.stats()
    except OSError as exc:
        return _err(str(exc))
    if args.json:
        print(json.dumps(stats, indent=2))
    else:
        predicates = ", ".join(f"{name}={count}" for name, count in stats["predicates"].items())
        print(
            f"facts {stats['facts']} | entities {stats['entities']} | "
            f"open {stats['open_facts']} | predicates: {predicates or '(none)'}"
        )
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    try:
        with _open_store(args) as store:
            payload = store.export()
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        return _err(str(exc))
    print(
        f"exported {len(payload['facts'])} facts and {len(payload['entities'])} entities to {target}"
    )
    return 0


DEMO_CLOCK = "2026-03-05T09:00:00Z"

DEMO_FACTS = [
    ("team:billing", "owns_queue", "refunds", "2024-06-01T00:00:00Z", "seed"),
    ("customer:acme", "plan", "enterprise", "2025-11-01T00:00:00Z", "crm-sync"),
    ("policy:refund-window", "days", "5", "2025-01-01T00:00:00Z", "policy-doc"),
    ("ticket:TCK-1042", "status", "open", "2026-03-02T09:00:00Z", "triage-bot"),
    ("ticket:TCK-1042", "assigned_to", "team:billing", "2026-03-02T09:30:00Z", "triage-bot"),
    ("ticket:TCK-1042", "assigned_to", "team:payments", "2026-03-03T11:30:00Z", "agent:zeina"),
    ("ticket:TCK-1042", "status", "pending_customer", "2026-03-04T16:10:00Z", "agent:omar"),
]


def _cmd_demo(args: argparse.Namespace) -> int:
    with MemoryStore(":memory:", clock=lambda: DEMO_CLOCK) as store:
        for subject, predicate, obj, valid_from, source in DEMO_FACTS:
            store.remember(subject, predicate, obj, valid_from=valid_from, source=source)
        timeline = store.timeline("ticket:TCK-1042", "assigned_to")
        early = store.query(subject="ticket:TCK-1042", as_of="2026-03-03T00:00:00Z")
        late = store.query(subject="ticket:TCK-1042", as_of="2026-03-04T18:00:00Z")
        stats = store.stats()
    if args.json:
        print(json.dumps({
            "timeline": timeline,
            "as_of_2026_03_03": early,
            "as_of_2026_03_04": late,
            "stats": stats,
        }, indent=2))
        return 0
    print("timeline ticket:TCK-1042 assigned_to:")
    for fact in timeline:
        print("  " + _fact_line(fact, status="current" if fact["current"] else "closed"))
    print("as of 2026-03-03T00:00:00+00:00:")
    for fact in early:
        print("  " + _fact_line(fact))
    print("as of 2026-03-04T18:00:00+00:00:")
    for fact in late:
        print("  " + _fact_line(fact))
    print(
        f"stats: facts {stats['facts']} | entities {stats['entities']} | "
        f"open {stats['open_facts']} | predicates {len(stats['predicates'])}"
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    try:
        with _open_store(args) as store:
            report = store.verify_integrity()
    except OSError as exc:
        return _err(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"verified: {report['ok']} | {report['facts']} facts | {len(report['issues'])} issues")
        for issue in report["issues"][:20]:
            print(f"  [{issue['kind']}] {issue['detail']}")
        if len(report["issues"]) > 20:
            print(f"  ... ({len(report['issues']) - 20} more issues omitted)")
    return 0 if report["ok"] else 1


MAX_IMPORT_RECORDS = 100_000


def _load_import_records(path: str) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8")
    if not text.strip():
        raise StoreError("import file is empty")
    stripped = text.strip()
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        data = None
    if data is not None:
        if not isinstance(data, dict):
            raise StoreError("import JSON must be an object")
        if isinstance(data.get("facts"), list):
            records = data["facts"]
        else:
            records = [data]
    else:
        records = []
        for line_number, raw in enumerate(text.splitlines(), start=1):
            if not raw.strip():
                raise StoreError(f"blank import line {line_number}")
            try:
                records.append(json.loads(raw))
            except json.JSONDecodeError as exc:
                raise StoreError(f"invalid import JSON on line {line_number}: {exc}") from exc
    if len(records) > MAX_IMPORT_RECORDS:
        raise StoreError(f"import exceeds the {MAX_IMPORT_RECORDS}-record limit")
    return records


def _cmd_import(args: argparse.Namespace) -> int:
    if args.db == ":memory:":
        raise SystemExit("error: import needs a persistent --db file")
    try:
        records = _load_import_records(args.input)
    except (OSError, StoreError) as exc:
        return _err(str(exc))
    created = skipped = 0
    errors: list[dict] = []
    id_map: dict[int, int] = {}
    pending_links: list[tuple[int, int, int]] = []
    try:
        with _open_store(args) as store:
            for index, record in enumerate(records):
                try:
                    if not isinstance(record, dict):
                        raise StoreError("record must be an object")
                    result = store.remember(
                        record["subject"],
                        record["predicate"],
                        record["object"],
                        valid_from=record.get("valid_from"),
                        valid_to=record.get("valid_to"),
                        source=record.get("source", "import"),
                    )
                except (StoreError, TemporalError, KeyError, TypeError) as exc:
                    errors.append({"index": index, "error": str(exc)})
                    continue
                created += result["created"]
                skipped += not result["created"]
                if isinstance(record.get("id"), int):
                    id_map[record["id"]] = result["id"]
                if isinstance(record.get("superseded_by"), int):
                    pending_links.append((index, result["id"], record["superseded_by"]))
            for index, fact_id, old_target in pending_links:
                target = id_map.get(old_target)
                if target is None:
                    errors.append({
                        "index": index,
                        "error": f"superseded_by references unmapped fact {old_target}",
                    })
                    continue
                try:
                    store.link_supersession(fact_id, target)
                except StoreError as exc:
                    errors.append({"index": index, "error": str(exc)})
    except OSError as exc:
        return _err(str(exc))
    if args.json:
        print(json.dumps({"created": created, "skipped": skipped, "errors": errors}, indent=2))
    else:
        print(f"imported: {created} created | {skipped} already known | {len(errors)} errors")
        for error in errors[:10]:
            print(f"  [record {error['index']}] {error['error']}")
        if len(errors) > 10:
            print(f"  ... ({len(errors) - 10} more errors omitted)")
    return 0 if not errors else 1


def _cmd_mcp(args: argparse.Namespace) -> int:
    try:
        with _open_store(args) as store:
            serve_stdio(store)
    except OSError as exc:
        return _err(str(exc))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="graphmem",
        description="Bi-temporal knowledge-graph memory with an MCP stdio server.",
    )
    parser.add_argument("--version", action="version", version=f"graphmem {__version__}")
    parser.add_argument("--db", default=DEFAULT_DB, help="SQLite database path")
    sub = parser.add_subparsers(dest="command", required=True)

    remember = sub.add_parser("remember", help="assert a fact")
    remember.add_argument("subject")
    remember.add_argument("predicate")
    remember.add_argument("object")
    remember.add_argument("--from", dest="valid_from", default=None)
    remember.add_argument("--to", dest="valid_to", default=None)
    remember.add_argument("--source", default="manual")
    remember.add_argument("--json", action="store_true")
    remember.set_defaults(func=_cmd_remember)

    query = sub.add_parser("query", help="list facts, optionally as of an instant")
    query.add_argument("--subject", default=None)
    query.add_argument("--predicate", default=None)
    query.add_argument("--object", default=None)
    query.add_argument("--as-of", default=None)
    query.add_argument("--limit", type=int, default=50)
    query.add_argument("--json", action="store_true")
    query.set_defaults(func=_cmd_query)

    timeline = sub.add_parser("timeline", help="supersession history for a subject")
    timeline.add_argument("subject")
    timeline.add_argument("--predicate", default=None)
    timeline.add_argument("--json", action="store_true")
    timeline.set_defaults(func=_cmd_timeline)

    search = sub.add_parser("search", help="lexical search across the graph")
    search.add_argument("text")
    search.add_argument("--limit", type=int, default=50)
    search.add_argument("--json", action="store_true")
    search.set_defaults(func=_cmd_search)

    stats = sub.add_parser("stats", help="counts for the whole graph")
    stats.add_argument("--json", action="store_true")
    stats.set_defaults(func=_cmd_stats)

    export = sub.add_parser("export", help="write a JSON backup of facts and entities")
    export.add_argument("output")
    export.set_defaults(func=_cmd_export)

    verify = sub.add_parser("verify", help="check temporal and supersession invariants")
    verify.add_argument("--json", action="store_true")
    verify.set_defaults(func=_cmd_verify)

    importer = sub.add_parser("import", help="load an export or JSONL of facts")
    importer.add_argument("input")
    importer.add_argument("--json", action="store_true")
    importer.set_defaults(func=_cmd_import)

    demo = sub.add_parser("demo", help="show a ticket reassignment timeline")
    demo.add_argument("--json", action="store_true")
    demo.set_defaults(func=_cmd_demo)

    mcp = sub.add_parser("mcp", help="serve MCP over stdio")
    mcp.set_defaults(func=_cmd_mcp)
    from .byok.cli import add_commands as _add_byok

    _add_byok(sub)
    return parser


def entrypoint(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


def main() -> None:
    raise SystemExit(entrypoint())


if __name__ == "__main__":
    main()
