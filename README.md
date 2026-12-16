# graphmem-mcp

**Memory that remembers what it used to believe.**

[![License: MIT](https://img.shields.io/badge/License-MIT-success)](LICENSE)
[![CI](https://github.com/ymorningstar/graphmem-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/ymorningstar/graphmem-mcp/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![MCP](https://img.shields.io/badge/MCP-stdio%20server-success)
![Local-First](https://img.shields.io/badge/Storage-local%20SQLite-success)
![Bi-temporal](https://img.shields.io/badge/History-bi--temporal-success)

![Live Demo](docs/demo.gif)

*Recorded from a real run: The same ticket assignment queried as of two real instants.*

**Windows download:** the one-file `graphmem.exe` on [Releases](https://github.com/ymorningstar/graphmem-mcp/releases/latest) needs no Python install and runs the `remember`, `query`, `timeline`, and `verify` CLI plus the MCP stdio server.

Agent memory is usually a dictionary with a save button. The newest value wins, and the previous value is gone. That is a problem the first time someone asks *"why did the agent tell me this ticket belonged to billing yesterday?"* — the answer exists nowhere, because the write that reassigned it erased the evidence.

graphmem-mcp is a local MCP server built on the opposite premise: **facts are never overwritten.** A new value for an existing predicate closes the old fact's validity interval and links the successor. You can query the graph as it was at any instant, replay a supersession chain, and verify the whole store's temporal invariants offline.

## The ticket that changed teams

```text
$ graphmem demo
timeline ticket:TCK-1042 assigned_to:
  [5] ticket:TCK-1042 assigned_to -> team:billing (2026-03-02T09:30:00+00:00 .. 2026-03-03T11:30:00+00:00) closed
  [6] ticket:TCK-1042 assigned_to -> team:payments (2026-03-03T11:30:00+00:00 .. open) current
as of 2026-03-03T00:00:00+00:00:
  [5] ticket:TCK-1042 assigned_to -> team:billing (2026-03-02T09:30:00+00:00 .. 2026-03-03T11:30:00+00:00)
  [4] ticket:TCK-1042 status -> open (2026-03-02T09:00:00+00:00 .. 2026-03-04T16:10:00+00:00)
as of 2026-03-04T18:00:00+00:00:
  [6] ticket:TCK-1042 assigned_to -> team:payments (2026-03-03T11:30:00+00:00 .. open)
  [7] ticket:TCK-1042 status -> pending_customer (2026-03-04T16:10:00+00:00 .. open)
stats: facts 7 | entities 10 | open 5 | predicates 5
```

Both assignments exist. Both statuses exist. The "as of" view answers with the state an agent would have seen at that moment — which is the only honest way to debug an agent that acted yesterday.

## Two clocks in one row

Every fact carries:

- **valid time** — `valid_from` / `valid_to`: when the statement was true in the world (half-open, `to` is exclusive);
- **recorded time** — `recorded_at`: when this server learned it;
- **provenance** — `source` (who asserted it) and `superseded_by` (the fact that replaced it).

```mermaid
flowchart LR
    A[Agent / MCP client] -->|JSON-RPC stdio| B[graphmem mcp]
    B --> C[tools: remember · query · timeline · search · stats]
    C --> D[(SQLite: entities + facts)]
    D --> E[valid_from .. valid_to]
    D --> F[recorded_at + source]
    E --> G[as-of query]
    F --> H[supersession chain]
    G --> A
    H --> A
```

Predicates are **functional**: for one `(subject, predicate)` there is at most one object at any instant. `remember` enforces that by closing overlapping facts at the new start instead of deleting them. A retroactive overlap (a new fact starting before the fact it would replace) is rejected, and so is an interval that would silently split an existing one — both are data-loss bugs disguised as writes.

## Install

From a fresh clone; Python 3.10+. The package has zero runtime dependencies beyond the standard library (`sqlite3`).

**Windows (PowerShell)**

```powershell
git clone https://github.com/ymorningstar/graphmem-mcp.git
cd graphmem-mcp
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
graphmem demo
```

**macOS / Linux**

```bash
git clone https://github.com/ymorningstar/graphmem-mcp.git
cd graphmem-mcp
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
graphmem demo
```

## Connect it to an MCP client

The server speaks JSON-RPC 2.0 over stdio. Point any MCP client at the installed executable:

```json
{
  "mcpServers": {
    "graphmem": {
      "command": "graphmem",
      "args": ["--db", "/absolute/path/to/memory.sqlite3", "mcp"]
    }
  }
}
```

A real session, fed through `graphmem --db demo.sqlite3 mcp` with `initialize`, `notifications/initialized`, `tools/list`, and one `tools/call` (responses pretty-printed for readability; the server itself writes one JSON object per line):

```text
id1: {
  "protocolVersion": "2025-06-18",
  "capabilities": {
    "tools": {
      "listChanged": false
    }
  },
  "serverInfo": {
    "name": "graphmem",
    "version": "0.2.1"
  },
  "instructions": "Bi-temporal memory. Use memory_query with as_of to inspect history; facts are never overwritten, they are superseded."
}
id2 tools: ['memory_remember', 'memory_query', 'memory_timeline', 'memory_search', 'memory_stats']
id3: {"facts": [{"id": 5, "subject": "ticket:TCK-1042", "predicate": "assigned_to", "object": "team:billing", "valid_from": "2026-03-02T09:30:00+00:00", "valid_to": "2026-03-03T11:30:00+00:00", "recorded_at": "2026-12-14T20:54:17+00:00", "source": "triage-bot", "superseded_by": 6}, {"id": 4, "subject": "ticket:TCK-1042", "predicate": "status", "object": "open", "valid_from": "2026-03-02T09:00:00+00:00", "valid_to": "2026-03-04T16:10:00+00:00", "recorded_at": "2026-12-14T20:54:17+00:00", "source": "triage-bot", "superseded_by": 7}]}
```

`recorded_at` reflects when that seed file was imported; it changes with every import, by definition.

### MCP tools

| Tool | Arguments | Returns |
|---|---|---|
| `memory_remember` | `subject`, `predicate`, `object`, optional `valid_from`, `valid_to`, `source` | `{id, created, fact}` |
| `memory_query` | optional `subject`, `predicate`, `object`, `as_of`, `limit` | `{facts: [...]}` |
| `memory_timeline` | `subject`, optional `predicate` | `{timeline: [...]}` with `current` flags |
| `memory_search` | `text`, optional `limit` | `{facts: [...]}` |
| `memory_stats` | — | `{facts, entities, open_facts, predicates}` |

Domain errors (bad predicate, retroactive overlap, oversized value) come back as `isError: true` with a message in the text block. The server never dies on a bad tool call.

## CLI manual

Every command accepts `--db PATH` (default `graphmem.sqlite3`), and most accept `--json`.

### `remember`

```text
$ graphmem --db demo.sqlite3 remember ticket:TCK-7 status open --from 2026-03-02T09:00:00Z --source triage-bot
fact 1 created: [1] ticket:TCK-7 status -> open (2026-03-02T09:00:00+00:00 .. open)
$ graphmem --db demo.sqlite3 remember ticket:TCK-7 status closed --from 2026-03-03T10:00:00Z --source agent:zeina
fact 2 created: [2] ticket:TCK-7 status -> closed (2026-03-03T10:00:00+00:00 .. open)
```

### `query --as-of`

```text
$ graphmem --db demo.sqlite3 query --subject ticket:TCK-7 --as-of 2026-03-02T12:00:00Z
[1] ticket:TCK-7 status -> open (2026-03-02T09:00:00+00:00 .. 2026-03-03T10:00:00+00:00)
```

Omitting `--as-of` returns the full history, including closed rows; add filters for `--subject`, `--predicate`, `--object`, `--limit`.

### `timeline`

```text
$ graphmem --db demo.sqlite3 timeline ticket:TCK-1042 --predicate assigned_to
[5] ticket:TCK-1042 assigned_to -> team:billing (2026-03-02T09:30:00+00:00 .. 2026-03-03T11:30:00+00:00) closed
[6] ticket:TCK-1042 assigned_to -> team:payments (2026-03-03T11:30:00+00:00 .. open) current
```

### `verify`

Checks what SQLite cannot express as a column constraint: overlapping different-object intervals, dangling or boundary-mismatched `superseded_by` links, and backwards intervals. Exit code `1` when the store is corrupt, so it can run as a scheduled CI job.

```text
$ graphmem --db demo.sqlite3 verify
verified: True | 7 facts | 0 issues
```

### `import` / `export`

`export` writes `graphmem-export/1` JSON (facts + entities). `import` accepts that object or plain JSONL of fact records; it reports created, already-known, and failed records, and exits `1` if any record failed validation.

```text
$ graphmem --db demo.sqlite3 import examples/seed.jsonl
imported: 7 created | 0 already known | 0 errors
$ graphmem --db demo.sqlite3 stats
facts 7 | entities 10 | open 5 | predicates: assigned_to=2, days=1, owns_queue=1, plan=1, status=2
```

## Three places this earns its keep

**1. Agent memory with an audit trail.** An agent asserts ticket state through `memory_remember`. When a customer disputes a decision, `memory_query --as-of` reconstructs exactly which facts the agent had at the decision time, and `source` names which subsystem wrote each one.

**2. Reassignment forensics.** `timeline <subject> <predicate>` is the supersession chain: who held the value, when it changed, and which fact replaced it. No log grep, no guessing from "last updated" timestamps.

**3. Verified backups between machines.** `export` on one machine, `import` on another, then `verify` — the import is idempotent, so re-running it does not duplicate facts, and the integrity check proves the interval structure survived the round trip.

## Performance

Intel Core 5 210H / Windows 11 / Python 3.14.10, in-memory SQLite — full method in [benchmarks/RESULTS.md](benchmarks/RESULTS.md):

| Work | Throughput |
|---|---:|
| `remember` inserts | ~5,300 facts/s |
| as-of queries by subject | ~16,800 queries/s |
| MCP `tools/call` roundtrip | ~10,500 calls/s |
| lexical search | ~520 queries/s |
| integrity verify | ~2,800 facts/s |

## Where it deliberately stops

- **Lexical search, not semantic.** `memory_search` is a `LIKE` scan (`%token%`) over subject/predicate/object. No embeddings, no FTS index. It is the slow row in the benchmark on purpose; use it for tool-time lookups, not bulk retrieval.
- **Functional predicates only.** Multi-valued relations need a different model; this server rejects two objects valid at the same instant for one `(subject, predicate)`.
- **Single writer.** SQLite serializes writes; there is no distributed consensus and no cross-file merge.
- **No auth.** The server is designed for a local stdio client that already owns the database file.
- **Caps.** 100,000 facts, 1 MiB MCP lines, 200-character subjects/objects, years 1970–2100.

## Troubleshooting

**`error: fact N already holds ...; a retroactive overlap is not allowed`** — you tried to assert a fact starting before the fact it would replace. Insert the historical fact first, or use a later `valid_from`.

**`error: new interval would split fact N`** — a closed interval would leave a tail of the old value alive with no row. Either leave `valid_to` open, or assert the continuation first.

**MCP client shows no tools.** Confirm the client launches `graphmem` with the subcommand `mcp` and an absolute `--db` path; the server speaks JSON-RPC on stdin/stdout and writes nothing else to stdout.

**`verify` reports an overlap.** Something bypassed `remember` (manual SQL, an old import). The JSON report names both fact ids; the repair is to close the older fact at the newer fact's `valid_from`.

## Model-assisted memory, with your own credentials

The store is deterministic and local; the model is optional.
`graphmem byok` is a self-contained gateway over 74 providers — cloud free tiers
(OpenRouter, Groq, Cerebras, Gemini, Pollinations), flagship APIs (OpenAI,
Anthropic, Azure, xAI, DeepSeek, Mistral), global inference hosts, local Ollama /
LM Studio / LLaMA.cpp, and custom OpenAI or Anthropic base URLs. It keeps keys
in an AES-256-GCM vault at `~/.graphmem/vault.json`, discovers live model lists
with curated/manual fallback, routes ordered `provider:model` chains with
429/5xx backoff, a half-open circuit breaker, and multi-key rotation, and writes
a `~/.graphmem/usage.jsonl` ledger without secrets.

```bash
graphmem byok providers --free
graphmem byok keys add ollama-cloud
graphmem byok models ollama-cloud
graphmem byok ask "Extract facts from: ticket TCK-7 moved to payments" \
  --chain "ollama-cloud:gpt-oss:120b,anthropic:claude-haiku-4-5"
```

A configured key performs real inference; no key yields an explicit
`mode: offline` placeholder rather than fabricated text. Master key sources:
`GRAPHMEM_VAULT_KEY`, `GRAPHMEM_VAULT_PASSPHRASE` (scrypt), or a user-only file.

## License

MIT © Youssif Abdelfattah — see [LICENSE](LICENSE).
