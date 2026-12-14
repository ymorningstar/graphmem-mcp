import pytest

from graphmem.store import MAX_FACTS, MemoryStore, StoreError

CLOCK = "2026-03-05T09:00:00Z"


def store(**kwargs) -> MemoryStore:
    return MemoryStore(":memory:", clock=lambda: CLOCK, **kwargs)


def test_remember_and_query_roundtrip():
    with store() as memory:
        result = memory.remember("ticket:TCK-1", "status", "open", valid_from="2026-03-02T09:00:00Z")
        assert result["created"] is True
        assert result["fact"]["valid_to"] is None
        facts = memory.query(subject="ticket:TCK-1")
        assert [fact["object"] for fact in facts] == ["open"]
        assert facts[0]["recorded_at"] == "2026-03-05T09:00:00+00:00"


def test_supersede_preserves_history_and_as_of_queries():
    with store() as memory:
        first = memory.remember(
            "ticket:TCK-1", "assigned_to", "team:billing", valid_from="2026-03-02T09:30:00Z"
        )
        second = memory.remember(
            "ticket:TCK-1", "assigned_to", "team:payments", valid_from="2026-03-03T11:30:00Z"
        )
        old = memory.query(subject="ticket:TCK-1", as_of="2026-03-03T00:00:00Z")
        new = memory.query(subject="ticket:TCK-1", as_of="2026-03-04T00:00:00Z")
        assert [fact["object"] for fact in old] == ["team:billing"]
        assert [fact["object"] for fact in new] == ["team:payments"]

        timeline = memory.timeline("ticket:TCK-1")
        assert [fact["id"] for fact in timeline] == [first["id"], second["id"]]
        assert timeline[0]["valid_to"] == "2026-03-03T11:30:00+00:00"
        assert timeline[0]["superseded_by"] == second["id"]
        assert timeline[1]["current"] is True
        assert timeline[0]["current"] is False


def test_identical_overlapping_fact_is_idempotent():
    with store() as memory:
        first = memory.remember("customer:acme", "plan", "enterprise", valid_from="2025-11-01")
        second = memory.remember("customer:acme", "plan", "enterprise", valid_from="2026-01-01")
        assert second["created"] is False
        assert second["id"] == first["id"]
        assert len(memory.query(subject="customer:acme")) == 1


def test_retroactive_overlap_is_rejected():
    with store() as memory:
        memory.remember("ticket:TCK-1", "status", "open", valid_from="2026-03-02T09:00:00Z")
        with pytest.raises(StoreError, match="retroactive"):
            memory.remember("ticket:TCK-1", "status", "pending", valid_from="2026-03-01T09:00:00Z")


def test_splitting_an_open_interval_is_rejected():
    with store() as memory:
        memory.remember("ticket:TCK-1", "status", "open", valid_from="2026-03-02T09:00:00Z")
        with pytest.raises(StoreError, match="split"):
            memory.remember(
                "ticket:TCK-1",
                "status",
                "pending",
                valid_from="2026-03-03T09:00:00Z",
                valid_to="2026-03-04T09:00:00Z",
            )


def test_validation_errors():
    with store() as memory:
        with pytest.raises(StoreError, match="valid_to must be after"):
            memory.remember("a", "p", "b", valid_from="2026-03-03", valid_to="2026-03-02")
        with pytest.raises(StoreError, match="predicate"):
            memory.remember("a", "Not Valid", "b")
        with pytest.raises(StoreError, match="must not be empty"):
            memory.remember(" ", "p", "b")
        with pytest.raises(StoreError, match="control characters"):
            memory.remember("bad\nsubject", "p", "b")
        with pytest.raises(StoreError, match="limit"):
            memory.query(limit=0)
        with pytest.raises(StoreError, match="at least one token"):
            memory.search("   ")
        with pytest.raises(StoreError, match="at most 10 tokens"):
            memory.search(" ".join(f"t{i}" for i in range(11)))


def test_search_and_escaping():
    with store() as memory:
        memory.remember("product:shoe", "discount", "100%", valid_from="2026-01-01")
        memory.remember("product:shirt", "price", "20", valid_from="2026-01-01")
        assert [f["object"] for f in memory.search("shoe")] == ["100%"]
        assert [f["object"] for f in memory.search("100%")] == ["100%"]
        assert [f["object"] for f in memory.search("%")] == ["100%"]
        assert memory.search("_") == []  # underscore is escaped, not a LIKE wildcard


def test_stats_and_export():
    with store() as memory:
        memory.remember("ticket:TCK-1", "status", "open", valid_from="2026-03-02")
        memory.remember("ticket:TCK-1", "assigned_to", "team:billing", valid_from="2026-03-02")
        stats = memory.stats()
        assert stats["facts"] == 2
        assert stats["open_facts"] == 2
        assert stats["predicates"] == {"assigned_to": 1, "status": 1}
        payload = memory.export()
        assert payload["format"] == "graphmem-export/1"
        assert len(payload["facts"]) == 2
        assert {entity["name"] for entity in payload["entities"]} >= {
            "ticket:TCK-1", "team:billing", "open",
        }


def test_cap_is_enforced(tmp_path, monkeypatch):
    import graphmem.store as store_module

    monkeypatch.setattr(store_module, "MAX_FACTS", 1)
    with MemoryStore(tmp_path / "cap.sqlite3", clock=lambda: CLOCK) as memory:
        memory.remember("a", "p", "b", valid_from="2026-01-01")
        with pytest.raises(StoreError, match="full"):
            memory.remember("c", "p", "d", valid_from="2026-01-01")
    assert MAX_FACTS == 100_000


def test_verify_integrity_finds_overlaps(tmp_path):
    path = tmp_path / "corrupt.sqlite3"
    with MemoryStore(path, clock=lambda: CLOCK) as memory:
        memory.remember("ticket:1", "status", "open", valid_from="2026-03-02T09:00:00Z")
        assert memory.verify_integrity()["ok"] is True
    import sqlite3

    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO facts(subject, predicate, object, valid_from, recorded_at, source) "
            "VALUES('ticket:1', 'status', 'pending', '2026-03-02T12:00:00+00:00', "
            "'2026-03-02T12:00:00+00:00', 'manual-sql')"
        )
    with MemoryStore(path, clock=lambda: CLOCK) as memory:
        report = memory.verify_integrity()
    assert report["ok"] is False
    assert {issue["kind"] for issue in report["issues"]} == {"overlap"}


def test_link_supersession_requires_a_matching_boundary():
    with store() as memory:
        first = memory.remember("ticket:1", "status", "open", valid_from="2026-03-02")
        second = memory.remember("ticket:1", "status", "closed", valid_from="2026-03-03")
        memory.link_supersession(first["id"], second["id"])
        with pytest.raises(StoreError, match="boundary"):
            memory.link_supersession(second["id"], first["id"])
        with pytest.raises(StoreError, match="missing row"):
            memory.link_supersession(999, second["id"])


def test_file_database_persists(tmp_path):
    path = tmp_path / "memory.sqlite3"
    with MemoryStore(path, clock=lambda: CLOCK) as memory:
        memory.remember("customer:acme", "plan", "enterprise", valid_from="2025-11-01")
    with MemoryStore(path, clock=lambda: CLOCK) as memory:
        assert memory.query(subject="customer:acme")[0]["object"] == "enterprise"
