import io
import json
import subprocess
import sys

from graphmem.mcp import TOOLS, MCPServer
from graphmem.store import MemoryStore

CLOCK = "2026-03-05T09:00:00Z"


def server() -> MCPServer:
    return MCPServer(MemoryStore(":memory:", clock=lambda: CLOCK))


def test_initialize_echoes_protocol_and_names_the_server():
    response = server().handle({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}},
    })
    result = response["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "graphmem"
    assert "tools" in result["capabilities"]


def test_tools_list_exposes_the_documented_tools():
    response = server().handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [tool["name"] for tool in response["result"]["tools"]]
    assert names == [
        "memory_remember", "memory_query", "memory_timeline", "memory_search", "memory_stats",
    ]
    assert {tool["name"] for tool in TOOLS} == set(names)


def test_tool_call_remember_then_query():
    mcp = server()
    created = mcp.handle({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "memory_remember", "arguments": {
            "subject": "ticket:TCK-1", "predicate": "assigned_to",
            "object": "team:billing", "valid_from": "2026-03-02T09:30:00Z",
        }},
    })
    payload = json.loads(created["result"]["content"][0]["text"])
    assert payload["created"] is True
    assert created["result"]["isError"] is False

    queried = mcp.handle({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "memory_query", "arguments": {
            "subject": "ticket:TCK-1", "as_of": "2026-03-03T00:00:00Z",
        }},
    })
    facts = json.loads(queried["result"]["content"][0]["text"])["facts"]
    assert [fact["object"] for fact in facts] == ["team:billing"]


def test_domain_errors_come_back_as_tool_errors_not_crashes():
    response = server().handle({
        "jsonrpc": "2.0", "id": 5, "method": "tools/call",
        "params": {"name": "memory_remember", "arguments": {
            "subject": "ticket:1", "predicate": "Bad Predicate", "object": "x",
        }},
    })
    assert response["result"]["isError"] is True
    assert "predicate" in json.loads(response["result"]["content"][0]["text"])["error"]

    missing = server().handle({
        "jsonrpc": "2.0", "id": 6, "method": "tools/call",
        "params": {"name": "memory_remember", "arguments": {"subject": "a"}},
    })
    assert missing["result"]["isError"] is True


def test_protocol_errors():
    mcp = server()
    assert mcp.handle({"jsonrpc": "2.0", "id": 7, "method": "nope"})["error"]["code"] == -32601
    assert mcp.handle({
        "jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "nope"},
    })["error"]["code"] == -32602
    assert mcp.handle({"id": 9, "method": "ping"})["error"]["code"] == -32600
    assert mcp.handle({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {}})[
        "error"
    ]["code"] == -32602


def test_notifications_get_no_response():
    mcp = server()
    assert mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mcp.handle({"jsonrpc": "2.0", "method": "initialize"}) is None


def test_serve_recovers_from_parse_errors_and_blank_lines():
    mcp = server()
    source = io.StringIO("{not json}\n\n{\"jsonrpc\": \"2.0\", \"id\": 11, \"method\": \"ping\"}\n")
    sink = io.StringIO()
    mcp.serve(source, sink)
    rows = [json.loads(line) for line in sink.getvalue().splitlines()]
    assert rows[0]["error"]["code"] == -32700
    assert rows[1]["result"] == {}


def test_serve_handles_oversized_lines_without_desync(monkeypatch):
    import graphmem.mcp as mcp_module

    monkeypatch.setattr(mcp_module, "MAX_LINE_BYTES", 64)
    mcp = server()
    source = io.StringIO("x" * 80 + "\n{\"jsonrpc\": \"2.0\", \"id\": 12, \"method\": \"ping\"}\n")
    sink = io.StringIO()
    mcp.serve(source, sink)
    rows = [json.loads(line) for line in sink.getvalue().splitlines()]
    assert rows[0]["error"]["code"] == -32700
    assert rows[1]["result"] == {}


def test_mcp_stdio_end_to_end(tmp_path):
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "memory_remember", "arguments": {
                "subject": "ticket:TCK-9", "predicate": "status",
                "object": "open", "valid_from": "2026-03-02T09:00:00Z",
            },
        }},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "memory_stats", "arguments": {},
        }},
    ]
    payload = "\n".join(json.dumps(line) for line in lines) + "\n"
    completed = subprocess.run(
        [sys.executable, "-m", "graphmem", "--db", str(tmp_path / "e2e.sqlite3"), "mcp"],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0
    responses = [json.loads(line) for line in completed.stdout.splitlines()]
    assert len(responses) == 4
    assert responses[0]["result"]["serverInfo"]["name"] == "graphmem"
    assert len(responses[1]["result"]["tools"]) == 5
    assert json.loads(responses[2]["result"]["content"][0]["text"])["created"] is True
    assert json.loads(responses[3]["result"]["content"][0]["text"])["facts"] == 1
