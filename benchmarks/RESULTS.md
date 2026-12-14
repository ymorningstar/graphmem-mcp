# Measured benchmarks

Produced by `scripts/benchmark.py` on the machine below. No estimates.

| Component | |
|---|---|
| CPU | Intel(R) Core(TM) 5 210H |
| RAM | 16 GB |
| OS | Windows 11 (10.0.26300) |
| Python | 3.14.10 (CPython) |
| graphmem | 0.1.0, in-memory SQLite |

Each row is the median of three repetitions (inserts: one pass), one process,
normal desktop load. The seeded graph is 2,000 `ticket -> assigned_to -> team`
facts with distinct subjects; the export payload for that graph is 649,268 bytes.

| Work | Volume | Time | Throughput |
|---|---:|---:|---:|
| `remember` insert | 2,000 facts | 379.9 ms | 5,264 facts/s |
| as-of query by subject | 5,000 queries | 297.2 ms | 16,823 queries/s |
| lexical search | 500 queries | 961.4 ms | 520 queries/s |
| integrity verify | 2,000 facts | 703.5 ms | 2,843 facts/s |
| export | 2,000 facts | 29.9 ms | 66,847 facts/s |
| MCP `tools/call` roundtrip | 5,000 calls | 472.9 ms | 10,573 calls/s |

## Reading the numbers

- **Insert** pays for validation, an overlap lookup, supersession bookkeeping,
  and an entity upsert, all inside one transaction per fact.
- **As-of queries** are indexed lookups; they are the operation an agent does
  most often and stay cheap even with history retained.
- **Lexical search** is a `LIKE` scan by design (no FTS index), so it is the slow
  row. At 520 queries/s it is fine for interactive tool calls, not for bulk
  retrieval; the README says so explicitly.
- **Integrity verify** runs a self-join to prove no different-object intervals
  overlap; useful as a scheduled health check, not a hot path.
- **MCP roundtrip** includes JSON-RPC parsing, dispatch, SQLite query, and JSON
  serialization of the tool result — the realistic per-tool-call cost.

## Reproduce

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe scripts\benchmark.py
```

`--quick` shrinks every size for CI smoke runs. macOS/Linux use `.venv/bin/python`.

## Limits

- Single-writer, single-process SQLite; no claim about concurrent throughput.
- In-memory database for the benchmark; a file database adds fsync on commit
  (WAL enabled), which is visible in the insert row on a spinning disk.
- Laptop CPU under desktop load; expect ±30% between runs.
