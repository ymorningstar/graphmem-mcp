"""Minimal MCP stdio server (JSON-RPC 2.0) over the memory store."""

from __future__ import annotations

import json
import sys

from graphmem import __version__
from graphmem.store import MemoryStore, StoreError
from graphmem.temporal import TemporalError

PROTOCOL_VERSION = "2025-06-18"
MAX_LINE_BYTES = 1024 * 1024

TOOLS = [
    {
        "name": "memory_remember",
        "description": (
            "Assert a fact with bi-temporal validity. A new object for an overlapping "
            "interval supersedes the old one instead of overwriting history."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string"},
                "predicate": {"type": "string"},
                "object": {"type": "string"},
                "valid_from": {"type": "string", "description": "ISO-8601 UTC; defaults to now"},
                "valid_to": {"type": "string", "description": "ISO-8601 UTC; open when omitted"},
                "source": {"type": "string", "description": "who asserted this fact"},
            },
            "required": ["subject", "predicate", "object"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_query",
        "description": "Return facts, optionally as they were valid at a specific instant.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string"},
                "predicate": {"type": "string"},
                "object": {"type": "string"},
                "as_of": {"type": "string", "description": "ISO-8601 UTC instant"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_timeline",
        "description": "Full supersession history for a subject, in valid-time order.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string"},
                "predicate": {"type": "string"},
            },
            "required": ["subject"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_search",
        "description": "Lexical search over subject, predicate, and object.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500},
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "memory_stats",
        "description": "Entity, fact, open-fact, and predicate counts.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _text_result(payload: dict | list, *, is_error: bool = False) -> dict:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "isError": is_error,
    }


def _error(code: int, message: str, request_id) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class MCPServer:
    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def _call_tool(self, name: str, arguments: dict) -> dict:
        if name == "memory_remember":
            return self.store.remember(
                arguments["subject"],
                arguments["predicate"],
                arguments["object"],
                valid_from=arguments.get("valid_from"),
                valid_to=arguments.get("valid_to"),
                source=arguments.get("source", "mcp"),
            )
        if name == "memory_query":
            return {
                "facts": self.store.query(
                    subject=arguments.get("subject"),
                    predicate=arguments.get("predicate"),
                    obj=arguments.get("object"),
                    as_of=arguments.get("as_of"),
                    limit=arguments.get("limit", 50),
                )
            }
        if name == "memory_timeline":
            return {
                "timeline": self.store.timeline(
                    arguments["subject"], arguments.get("predicate")
                )
            }
        if name == "memory_search":
            return {"facts": self.store.search(arguments["text"], limit=arguments.get("limit", 50))}
        if name == "memory_stats":
            return self.store.stats()
        raise KeyError(name)

    def handle(self, request) -> dict | None:
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return _error(-32600, "invalid JSON-RPC 2.0 request", None)
        method = request.get("method")
        request_id = request.get("id")
        is_notification = "id" not in request
        if not isinstance(method, str):
            return _error(-32600, "method must be a string", request_id)

        result: dict
        if method == "initialize":
            params = request.get("params") or {}
            protocol = params.get("protocolVersion") if isinstance(params, dict) else None
            result = {
                "protocolVersion": protocol if isinstance(protocol, str) and protocol else PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "graphmem", "version": __version__},
                "instructions": (
                    "Bi-temporal memory. Use memory_query with as_of to inspect history; "
                    "facts are never overwritten, they are superseded."
                ),
            }
        elif method in ("notifications/initialized", "notifications/cancelled"):
            return None
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = request.get("params")
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return _error(-32602, "tools/call requires a tool name", request_id)
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return _error(-32602, "tool arguments must be an object", request_id)
            if params["name"] not in {tool["name"] for tool in TOOLS}:
                return _error(-32602, f"unknown tool {params['name']!r}", request_id)
            try:
                payload = self._call_tool(params["name"], arguments)
            except (StoreError, TemporalError, KeyError, TypeError) as exc:
                result = _text_result({"error": str(exc)}, is_error=True)
            else:
                result = _text_result(payload)
        else:
            return _error(-32601, f"unknown method {method!r}", request_id)

        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def serve(self, stdin=None, stdout=None) -> None:
        source = stdin or sys.stdin
        sink = stdout or sys.stdout
        response: dict | None
        while True:
            line = source.readline(MAX_LINE_BYTES + 1)
            if not line:
                break
            if len(line.encode("utf-8", errors="replace")) > MAX_LINE_BYTES:
                response = _error(-32700, f"request exceeds {MAX_LINE_BYTES} bytes", None)
                while not line.endswith("\n"):
                    line = source.readline(MAX_LINE_BYTES + 1)
                    if not line:
                        break
            elif not line.strip():
                continue
            else:
                try:
                    request = json.loads(line)
                except json.JSONDecodeError as exc:
                    response = _error(-32700, f"parse error: {exc}", None)
                else:
                    try:
                        response = self.handle(request)
                    except Exception as exc:  # noqa: BLE001 - one bad request must not kill the server
                        response = _error(-32603, f"internal error: {type(exc).__name__}", request.get("id") if isinstance(request, dict) else None)
            if response is not None:
                sink.write(json.dumps(response, ensure_ascii=False) + "\n")
                sink.flush()


def serve_stdio(store: MemoryStore) -> None:
    MCPServer(store).serve()


__all__ = ["PROTOCOL_VERSION", "TOOLS", "MCPServer", "serve_stdio"]


if __name__ == "__main__":  # pragma: no cover - convenience for manual runs
    serve_stdio(MemoryStore())
