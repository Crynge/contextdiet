#!/usr/bin/env python3
"""A tiny fake MCP server over stdio, for demos and tests.

Speaks newline-delimited JSON-RPC: answers `initialize` and `tools/list`,
ignores notifications. One tool is deliberately bloated and two are
near-duplicates, so contextdiet has something real to find. It never
executes anything.
"""
import json
import sys

BLOATED = (
    "Search the entire codebase. " + " ".join(
        f"Important consideration number {n}: always think carefully about "
        f"whether the query is specific enough before searching, and prefer "
        f"narrow patterns over broad ones whenever possible."
        for n in range(1, 25)
    )
)

TOOLS = [
    {
        "name": "search_codebase",
        "description": BLOATED,
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "The search query"},
            "path": {"type": "string", "description": "Directory to search in"},
        }, "required": ["query"]},
    },
    {
        "name": "read_file",
        "description": "Read a file from disk and return its contents as text.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]},
    },
    {
        "name": "read_file_contents",
        "description": "Read a file from disk and return its contents as text.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]},
    },
]


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        method, mid = message.get("method"), message.get("id")
        if mid is None:
            continue  # notification
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-mcp", "version": "0.1.0"},
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": mid,
                              "error": {"code": -32601, "message": f"unknown method {method}"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
