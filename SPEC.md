# SPEC — graphmem-mcp

**A local MCP memory server where facts carry two clocks: when they were true in
the world, and when the agent learned them. Asking "what did we know about this
ticket on March 3rd?" returns the answer the agent would have given then — not
the answer it knows now.**

## The problem with "memory" as a key-value store

Most agent memory is `put(key, value)` with the newest write winning. That is
fine until an agent must explain why it assigned a ticket to one team and later
moved it to another, or answer an audit question about the state of a customer
record at a past date. Overwriting destroys the evidence. A bi-temporal graph
keeps both timelines:

- **valid time** — the interval in the world where `(subject, predicate, object)` held;
- **recorded time** — when the fact entered this memory (one row per assertion).

Predicates are functional: one object per `(subject, predicate)` interval. A new
fact that overlaps an old interval with a different object supersedes the old row
by closing its validity at the new start, preserving history.

## Storage schema (SQLite, WAL)

```text
entities(name TEXT PRIMARY KEY, kind TEXT, created_at TEXT NOT NULL)
facts(id INTEGER PRIMARY KEY, subject TEXT NOT NULL, predicate TEXT NOT NULL,
      object TEXT NOT NULL, valid_from TEXT NOT NULL, valid_to TEXT NULL,
      recorded_at TEXT NOT NULL, source TEXT NOT NULL, superseded_by INTEGER NULL)
indexes: (subject, predicate, valid_from), (predicate), (valid_to)
```

Timestamps are UTC ISO-8601, normalized to `YYYY-MM-DDTHH:MM:SS+00:00` so string
comparison equals time comparison. `valid_to` is half-open: a fact is valid for
`valid_from <= t < valid_to`.

## Operations

- `remember(subject, predicate, object, valid_from=None, valid_to=None, source=...)`
  — validate, normalize, then:
  - identical overlapping fact → idempotent, returns the existing id;
  - overlapping fact with a different object → close the old fact at the new
    start and link `superseded_by`; a new fact starting before an existing one
    is rejected as a retroactive conflict;
  - otherwise insert.
- `query(subject?, predicate?, object?, as_of?)` — rows valid at `as_of`, or all
  rows when no time is given (history included).
- `timeline(subject, predicate?)` — the full supersession chain ordered by
  `valid_from`, each row flagged current or closed.
- `search(text)` — token match over subject/predicate/object.
- `stats()` — entity, fact, open-fact, and predicate counts.

## MCP surface (stdio, JSON-RPC 2.0)

Methods: `initialize`, `notifications/initialized`, `ping`, `tools/list`,
`tools/call`. Tools: `memory_remember`, `memory_query`, `memory_timeline`,
`memory_search`, `memory_stats`. Every tool returns one `text` content block
containing JSON; domain errors come back as `isError: true` with a message, never
as a crashed server.

## Caps and validation

Facts 100,000 per database; subject/object 200 characters; predicate matches
`^[a-z][a-z0-9_.-]{0,63}$`; source 100 characters; timestamps between 1970 and
2100; MCP request lines 1 MiB. Invalid input is rejected with a typed error, not
silently coerced.

## Non-goals

- Not a vector store and not an embedding index: search is lexical on purpose.
- Single writer per database file; SQLite handles the locking, but there is no
  distributed consensus.
- No authentication: the server is intended for a local stdio client that already
  owns the file.
