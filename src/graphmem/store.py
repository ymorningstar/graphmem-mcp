"""SQLite-backed bi-temporal fact store."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from graphmem.temporal import TemporalError, normalize_timestamp, utc_now

MAX_FACTS = 100_000
MAX_SUBJECT = 200
MAX_OBJECT = 200
MAX_SOURCE = 100
MAX_LIMIT = 500
PREDICATE_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
    name TEXT PRIMARY KEY,
    kind TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object TEXT NOT NULL,
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    recorded_at TEXT NOT NULL,
    source TEXT NOT NULL,
    superseded_by INTEGER
);
CREATE INDEX IF NOT EXISTS facts_sp ON facts(subject, predicate, valid_from);
CREATE INDEX IF NOT EXISTS facts_predicate ON facts(predicate);
CREATE INDEX IF NOT EXISTS facts_open ON facts(valid_to);
"""


class StoreError(ValueError):
    """Invalid input or an impossible temporal operation."""


@dataclass(frozen=True)
class Fact:
    id: int
    subject: str
    predicate: str
    object: str
    valid_from: str
    valid_to: str | None
    recorded_at: str
    source: str
    superseded_by: int | None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "subject": self.subject,
            "predicate": self.predicate,
            "object": self.object,
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "recorded_at": self.recorded_at,
            "source": self.source,
            "superseded_by": self.superseded_by,
        }


def _clean(value, name: str, maximum: int) -> str:
    if not isinstance(value, str):
        raise StoreError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise StoreError(f"{name} must not be empty")
    if len(cleaned) > maximum:
        raise StoreError(f"{name} exceeds the {maximum}-character limit")
    if any(ord(ch) < 32 for ch in cleaned):
        raise StoreError(f"{name} must not contain control characters")
    return cleaned


def normalize_predicate(value) -> str:
    if not isinstance(value, str):
        raise StoreError("predicate must be a string")
    cleaned = value.strip().lower()
    if not PREDICATE_RE.match(cleaned):
        raise StoreError(
            "predicate must match ^[a-z][a-z0-9_.-]{0,63}$ (lowercase, dot/underscore/dash)"
        )
    return cleaned


def _row_to_fact(row: sqlite3.Row) -> Fact:
    return Fact(
        id=row["id"],
        subject=row["subject"],
        predicate=row["predicate"],
        object=row["object"],
        valid_from=row["valid_from"],
        valid_to=row["valid_to"],
        recorded_at=row["recorded_at"],
        source=row["source"],
        superseded_by=row["superseded_by"],
    )


class MemoryStore:
    def __init__(self, path: str | Path = ":memory:", *, clock=utc_now) -> None:
        self.path = str(path)
        self._clock = clock
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> MemoryStore:  # noqa: PYI034 - Self needs typing_extensions on 3.10
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _now(self) -> str:
        return normalize_timestamp(self._clock())

    def _touch_entity(self, name: str, kind: str | None, now: str) -> None:
        self._db.execute(
            "INSERT INTO entities(name, kind, created_at) VALUES(?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET kind=COALESCE(excluded.kind, entities.kind)",
            (name, kind, now),
        )

    def remember(
        self,
        subject: str,
        predicate: str,
        obj: str,
        *,
        valid_from: str | None = None,
        valid_to: str | None = None,
        source: str = "manual",
        subject_kind: str | None = None,
        object_kind: str | None = None,
    ) -> dict:
        subject = _clean(subject, "subject", MAX_SUBJECT)
        obj = _clean(obj, "object", MAX_OBJECT)
        source = _clean(source, "source", MAX_SOURCE)
        predicate = normalize_predicate(predicate)
        now = self._now()
        start = normalize_timestamp(valid_from) if valid_from is not None else now
        end = normalize_timestamp(valid_to) if valid_to is not None else None
        if end is not None and end <= start:
            raise StoreError("valid_to must be after valid_from")

        count = self._db.execute("SELECT COUNT(*) AS n FROM facts").fetchone()["n"]
        if count >= MAX_FACTS:
            raise StoreError(f"store is full ({MAX_FACTS} facts)")

        overlap_sql = (
            "SELECT * FROM facts WHERE subject=? AND predicate=? "
            "AND (valid_to IS NULL OR valid_to > ?) "
            "AND (? IS NULL OR valid_from < ?) ORDER BY valid_from"
        )
        overlapping = [
            _row_to_fact(row)
            for row in self._db.execute(overlap_sql, (subject, predicate, start, end, end))
        ]
        for fact in overlapping:
            if fact.object == obj:
                return {"id": fact.id, "created": False, "fact": fact.to_dict()}

        with self._db:
            for fact in overlapping:
                if fact.valid_from >= start:
                    raise StoreError(
                        f"fact {fact.id} already holds {fact.predicate!r} from "
                        f"{fact.valid_from}; a retroactive overlap is not allowed"
                    )
                if end is not None and (fact.valid_to is None or fact.valid_to > end):
                    raise StoreError(
                        f"new interval would split fact {fact.id}; assert the continuation "
                        f"first or leave valid_to open"
                    )
            cursor = self._db.execute(
                "INSERT INTO facts(subject, predicate, object, valid_from, valid_to, recorded_at, source) "
                "VALUES(?, ?, ?, ?, ?, ?, ?)",
                (subject, predicate, obj, start, end, now, source),
            )
            new_id = int(cursor.lastrowid or 0)
            for fact in overlapping:
                self._db.execute(
                    "UPDATE facts SET valid_to=?, superseded_by=? WHERE id=?",
                    (start, new_id, fact.id),
                )
            self._touch_entity(subject, subject_kind, now)
            self._touch_entity(obj, object_kind, now)
            row = self._db.execute("SELECT * FROM facts WHERE id=?", (new_id,)).fetchone()
        return {"id": new_id, "created": True, "fact": _row_to_fact(row).to_dict()}

    def query(
        self,
        *,
        subject: str | None = None,
        predicate: str | None = None,
        obj: str | None = None,
        as_of: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
            raise StoreError(f"limit must be between 1 and {MAX_LIMIT}")
        clauses: list[str] = []
        params: list[Any] = []
        if subject is not None:
            clauses.append("subject=?")
            params.append(_clean(subject, "subject", MAX_SUBJECT))
        if predicate is not None:
            clauses.append("predicate=?")
            params.append(normalize_predicate(predicate))
        if obj is not None:
            clauses.append("object=?")
            params.append(_clean(obj, "object", MAX_OBJECT))
        if as_of is not None:
            instant = normalize_timestamp(as_of)
            clauses.append("valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)")
            params.extend([instant, instant])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self._db.execute(
            f"SELECT * FROM facts {where} ORDER BY subject, predicate, valid_from LIMIT ?",
            params,
        )
        return [_row_to_fact(row).to_dict() for row in rows]

    def timeline(self, subject: str, predicate: str | None = None) -> list[dict]:
        subject = _clean(subject, "subject", MAX_SUBJECT)
        now = self._now()
        clauses = ["subject=?"]
        params: list[Any] = [subject]
        if predicate is not None:
            clauses.append("predicate=?")
            params.append(normalize_predicate(predicate))
        rows = self._db.execute(
            f"SELECT * FROM facts WHERE {' AND '.join(clauses)} "
            "ORDER BY predicate, valid_from, id",
            params,
        )
        timeline = []
        for row in rows:
            fact = _row_to_fact(row).to_dict()
            fact["current"] = fact["valid_to"] is None or fact["valid_to"] > now
            timeline.append(fact)
        return timeline

    def search(self, text: str, *, limit: int = 50) -> list[dict]:
        if not isinstance(text, str):
            raise StoreError("search text must be a string")
        tokens = [token for token in text.lower().split() if token]
        if not tokens:
            raise StoreError("search text must contain at least one token")
        if len(tokens) > 10:
            raise StoreError("search accepts at most 10 tokens")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
            raise StoreError(f"limit must be between 1 and {MAX_LIMIT}")
        clauses = []
        params: list[Any] = []
        for token in tokens:
            escaped = token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append(
                "(subject LIKE ? ESCAPE '\\' OR predicate LIKE ? ESCAPE '\\' "
                "OR object LIKE ? ESCAPE '\\')"
            )
            params.extend([f"%{escaped}%"] * 3)
        params.append(limit)
        rows = self._db.execute(
            f"SELECT * FROM facts WHERE {' AND '.join(clauses)} "
            "ORDER BY subject, predicate, valid_from LIMIT ?",
            params,
        )
        return [_row_to_fact(row).to_dict() for row in rows]

    def verify_integrity(self) -> dict:
        """Check invariants SQLite cannot express as simple constraints."""
        issues: list[dict] = []
        overlapping = self._db.execute(
            "SELECT a.id AS left_id, b.id AS right_id, a.subject, a.predicate, "
            "a.object AS left_object, b.object AS right_object "
            "FROM facts a JOIN facts b ON a.subject=b.subject AND a.predicate=b.predicate "
            "AND a.id < b.id AND b.object <> a.object "
            "AND (a.valid_to IS NULL OR b.valid_from < a.valid_to) "
            "AND (b.valid_to IS NULL OR a.valid_from < b.valid_to)"
        ).fetchall()
        for row in overlapping:
            issues.append({
                "kind": "overlap",
                "detail": (
                    f"{row['subject']} {row['predicate']!r}: facts {row['left_id']} "
                    f"({row['left_object']}) and {row['right_id']} ({row['right_object']}) overlap"
                ),
            })
        dangling = self._db.execute(
            "SELECT f.id, f.superseded_by FROM facts f LEFT JOIN facts s ON s.id=f.superseded_by "
            "WHERE f.superseded_by IS NOT NULL AND s.id IS NULL"
        ).fetchall()
        for row in dangling:
            issues.append({
                "kind": "dangling_supersession",
                "detail": f"fact {row['id']} points at missing successor {row['superseded_by']}",
            })
        mismatched = self._db.execute(
            "SELECT f.id, f.valid_to, s.id AS successor, s.valid_from FROM facts f "
            "JOIN facts s ON s.id=f.superseded_by "
            "WHERE f.valid_to IS NULL OR f.valid_to <> s.valid_from"
        ).fetchall()
        for row in mismatched:
            issues.append({
                "kind": "supersession_gap",
                "detail": (
                    f"fact {row['id']} ends at {row['valid_to']} but successor "
                    f"{row['successor']} starts at {row['valid_from']}"
                ),
            })
        backwards = self._db.execute(
            "SELECT id FROM facts WHERE valid_to IS NOT NULL AND valid_to <= valid_from"
        ).fetchall()
        for row in backwards:
            issues.append({"kind": "backwards_interval", "detail": f"fact {row['id']} ends before it starts"})
        return {"ok": not issues, "facts": self.stats()["facts"], "issues": issues}

    def link_supersession(self, fact_id: int, successor_id: int) -> None:
        """Restore a supersession link when importing an export into a new file."""
        fact = self._db.execute("SELECT * FROM facts WHERE id=?", (fact_id,)).fetchone()
        successor = self._db.execute("SELECT * FROM facts WHERE id=?", (successor_id,)).fetchone()
        if fact is None or successor is None:
            raise StoreError(f"cannot link facts {fact_id} -> {successor_id}: missing row")
        if fact["subject"] != successor["subject"] or fact["predicate"] != successor["predicate"]:
            raise StoreError("supersession link must join the same subject and predicate")
        if fact["valid_to"] != successor["valid_from"]:
            raise StoreError("supersession link must match the interval boundary")
        with self._db:
            self._db.execute(
                "UPDATE facts SET superseded_by=? WHERE id=?", (successor_id, fact_id)
            )

    def export(self) -> dict:
        facts = self._db.execute("SELECT * FROM facts ORDER BY id").fetchall()
        entities = self._db.execute("SELECT name, kind, created_at FROM entities ORDER BY name").fetchall()
        return {
            "format": "graphmem-export/1",
            "facts": [_row_to_fact(row).to_dict() for row in facts],
            "entities": [dict(row) for row in entities],
        }

    def stats(self) -> dict:
        facts = self._db.execute("SELECT COUNT(*) AS n FROM facts").fetchone()["n"]
        entities = self._db.execute("SELECT COUNT(*) AS n FROM entities").fetchone()["n"]
        open_facts = self._db.execute(
            "SELECT COUNT(*) AS n FROM facts WHERE valid_to IS NULL"
        ).fetchone()["n"]
        predicates = self._db.execute(
            "SELECT predicate, COUNT(*) AS n FROM facts GROUP BY predicate ORDER BY predicate"
        ).fetchall()
        return {
            "facts": facts,
            "entities": entities,
            "open_facts": open_facts,
            "predicates": {row["predicate"]: row["n"] for row in predicates},
        }


__all__ = [
    "MAX_FACTS",
    "MAX_LIMIT",
    "Fact",
    "MemoryStore",
    "StoreError",
    "TemporalError",
]
