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


def test_input_errors_exit_two(tmp_path, capsys):
    db = tmp_path / "graph.sqlite3"
    assert run_cli(db, "remember", "a", "Bad Predicate", "b") == 2
    assert "predicate" in capsys.readouterr().out

    assert run_cli(db, "query", "--as-of", "not-a-date") == 2
    assert "ISO-8601" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        entrypoint(["--db", ":memory:", "remember", "a", "p", "b"])
    assert "persistent" in str(exc.value)
