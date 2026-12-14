import json

import pytest

from graphmem.cli import entrypoint


def test_demo_shows_closed_and_current_assignments(capsys):
    assert entrypoint(["demo"]) == 0
    out = capsys.readouterr().out
    assert "team:billing" in out
    assert "team:payments" in out
    assert "closed" in out and "current" in out
    assert "as of 2026-03-03T00:00:00+00:00" in out


def test_demo_json(capsys):
    assert entrypoint(["demo", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["timeline"]) == 2
    assert len(payload["as_of_2026_03_03"]) == 2
    assert payload["stats"]["facts"] == 7


def run_cli(db, *args):
    return entrypoint(["--db", str(db), *args])


def test_remember_query_timeline_stats(tmp_path, capsys):
    db = tmp_path / "graph.sqlite3"
    assert run_cli(
        db, "remember", "ticket:TCK-1", "assigned_to", "team:billing",
        "--from", "2026-03-02T09:30:00Z", "--source", "test",
    ) == 0
    assert "created" in capsys.readouterr().out
    assert run_cli(
        db, "remember", "ticket:TCK-1", "assigned_to", "team:payments",
        "--from", "2026-03-03T11:30:00Z",
    ) == 0
    capsys.readouterr()

    assert run_cli(db, "query", "--subject", "ticket:TCK-1", "--json") == 0
    facts = json.loads(capsys.readouterr().out)["facts"]
    assert [fact["object"] for fact in facts] == ["team:billing", "team:payments"]

    assert run_cli(db, "query", "--subject", "ticket:TCK-1", "--as-of", "2026-03-03T00:00:00Z") == 0
    assert "team:billing" in capsys.readouterr().out

    assert run_cli(db, "timeline", "ticket:TCK-1") == 0
    out = capsys.readouterr().out
    assert "closed" in out and "current" in out

    assert run_cli(db, "search", "payments", "--json") == 0
    assert len(json.loads(capsys.readouterr().out)["facts"]) == 1

    assert run_cli(db, "stats") == 0
    out = capsys.readouterr().out
    assert "facts 2" in out
    assert "open 1" in out


def test_export_writes_a_backup(tmp_path, capsys):
    db = tmp_path / "graph.sqlite3"
    assert run_cli(db, "remember", "customer:acme", "plan", "enterprise", "--from", "2025-11-01") == 0
    capsys.readouterr()
    target = tmp_path / "backup" / "graph.json"
    assert run_cli(db, "export", str(target)) == 0
    assert "exported 1 facts" in capsys.readouterr().out
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["format"] == "graphmem-export/1"


def test_input_errors_exit_two_on_stderr(tmp_path, capsys):
    db = tmp_path / "graph.sqlite3"
    assert run_cli(db, "remember", "a", "Bad Predicate", "b") == 2
    assert "predicate" in capsys.readouterr().err

    assert run_cli(db, "query", "--as-of", "not-a-date") == 2
    assert "ISO-8601" in capsys.readouterr().err

    with pytest.raises(SystemExit) as exc:
        entrypoint(["--db", ":memory:", "remember", "a", "p", "b"])
    assert "persistent" in str(exc.value)


def test_verify_clean_and_corrupt_store(tmp_path, capsys):
    db = tmp_path / "graph.sqlite3"
    assert run_cli(db, "remember", "ticket:1", "status", "open", "--from", "2026-03-02") == 0
    capsys.readouterr()
    assert run_cli(db, "verify") == 0
    assert "verified: True" in capsys.readouterr().out

    import sqlite3

    with sqlite3.connect(db) as connection:
        connection.execute(
            "INSERT INTO facts(subject, predicate, object, valid_from, recorded_at, source) "
            "VALUES('ticket:1', 'status', 'pending', '2026-03-02T12:00:00+00:00', "
            "'2026-03-02T12:00:00+00:00', 'corrupt')"
        )
    assert run_cli(db, "verify", "--json") == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert report["issues"][0]["kind"] == "overlap"


def test_import_roundtrip_and_bad_records(tmp_path, capsys):
    source = tmp_path / "source.sqlite3"
    assert run_cli(source, "remember", "ticket:1", "status", "open", "--from", "2026-03-02") == 0
    assert run_cli(source, "remember", "ticket:1", "status", "closed", "--from", "2026-03-03") == 0
    export_path = tmp_path / "backup.json"
    assert run_cli(source, "export", str(export_path)) == 0
    capsys.readouterr()

    target = tmp_path / "target.sqlite3"
    assert run_cli(target, "import", str(export_path), "--json") == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {"created": 2, "skipped": 0, "errors": []}
    assert run_cli(target, "stats") == 0
    assert "facts 2" in capsys.readouterr().out
    assert run_cli(target, "timeline", "ticket:1", "--json") == 0
    timeline = json.loads(capsys.readouterr().out)["timeline"]
    assert timeline[0]["superseded_by"] == timeline[1]["id"]
    assert run_cli(target, "verify") == 0

    bad = tmp_path / "bad.jsonl"
    bad.write_text(
        json.dumps({"subject": "a", "predicate": "p", "object": "b", "valid_from": "2026-01-01"})
        + "\n"
        + json.dumps({"subject": "a", "predicate": "Bad Predicate", "object": "b"})
        + "\n",
        encoding="utf-8",
    )
    other = tmp_path / "other.sqlite3"
    assert run_cli(other, "import", str(bad)) == 1
    out = capsys.readouterr().out
    assert "1 created" in out and "1 errors" in out
