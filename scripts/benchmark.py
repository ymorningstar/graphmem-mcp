"""Measured timings for graphmem-mcp on this machine.

Run: python scripts/benchmark.py [--quick]
Every number is produced by executing the library against an in-memory SQLite
store; nothing is a placeholder.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time

from graphmem import __version__
from graphmem.mcp import MCPServer
from graphmem.store import MemoryStore

CLOCK = "2026-03-05T09:00:00Z"


def timed(fn, repeats: int = 3) -> float:
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append(time.perf_counter() - start)
    return statistics.median(samples)


def rate(count: int, seconds: float) -> str:
    return f"{count / seconds:,.0f}/s"


def seed_store(count: int) -> MemoryStore:
    memory = MemoryStore(":memory:", clock=lambda: CLOCK)
    for index in range(count):
        memory.remember(
            f"ticket:TCK-{index}",
            "assigned_to",
            f"team:{(index % 7) + 1}",
            valid_from="2026-03-02T09:00:00Z",
        )
    return memory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="smaller sizes for CI smoke runs")
    args = parser.parse_args(argv)
    quick = args.quick
    print(f"graphmem {__version__} | Python {platform.python_version()} | {platform.platform()}")
    print(f"mode: {'quick' if quick else 'full'}")
    print()

    inserts = 200 if quick else 2_000
    memory = MemoryStore(":memory:", clock=lambda: CLOCK)
    seconds = timed(lambda: [
        memory.remember(
            f"ticket:TCK-{index}",
            "assigned_to",
            f"team:{(index % 7) + 1}",
            valid_from="2026-03-02T09:00:00Z",
        )
        for index in range(inserts)
    ], repeats=1)
    print(f"remember (insert)            {inserts:,} facts         {seconds * 1000:8.1f} ms   {rate(inserts, seconds)}")

    facts = 200 if quick else 2_000
    seeded = seed_store(facts)
    queries = 500 if quick else 5_000

    def as_of_queries() -> None:
        for index in range(queries):
            seeded.query(subject=f"ticket:TCK-{index % facts}", as_of="2026-03-03T00:00:00Z")

    seconds = timed(as_of_queries)
    print(f"as-of query (by subject)     {queries:,} queries       {seconds * 1000:8.1f} ms   {rate(queries, seconds)}")

    searches = 50 if quick else 500

    def search_queries() -> None:
        for index in range(searches):
            seeded.search(f"TCK-{index % facts}")

    seconds = timed(search_queries)
    print(f"lexical search               {searches:,} queries       {seconds * 1000:8.1f} ms   {rate(searches, seconds)}")

    seconds = timed(seeded.verify_integrity)
    print(f"integrity verify             {facts:,} facts         {seconds * 1000:8.1f} ms   {rate(facts, seconds)}")

    seconds = timed(seeded.export)
    print(f"export                       {facts:,} facts         {seconds * 1000:8.1f} ms   {rate(facts, seconds)}")

    calls = 500 if quick else 5_000
    mcp = MCPServer(seeded)

    def mcp_calls() -> None:
        for index in range(calls):
            mcp.handle({
                "jsonrpc": "2.0",
                "id": index,
                "method": "tools/call",
                "params": {
                    "name": "memory_query",
                    "arguments": {"subject": f"ticket:TCK-{index % facts}", "as_of": "2026-03-03T00:00:00Z"},
                },
            })

    seconds = timed(mcp_calls)
    print(f"MCP tools/call roundtrip     {calls:,} calls         {seconds * 1000:8.1f} ms   {rate(calls, seconds)}")

    tools = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    print(f"tools listed                 {len(tools['result']['tools'])} tools")
    print(f"export payload (bytes)       {len(json.dumps(seeded.export()))}")
    seeded.close()
    memory.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
