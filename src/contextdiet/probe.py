"""Optional stdio probe: launch a configured MCP server, speak just enough
JSON-RPC (newline-delimited, per the MCP stdio transport) to get its real
tools/list, then shut it down.

Safety notes: this runs a command from *your own config file*, with the
env from that config, exactly as your client would. It sends initialize,
notifications/initialized, and tools/list -- nothing else. It never calls
a tool. A timeout kills the process. Remote (http/sse) servers are not
probed; capture a tools-list dump for those instead.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from typing import Any

from .models import ServerConfig

PROTOCOL_VERSION = "2024-11-05"


class ProbeError(RuntimeError):
    pass


def _reader(stream, out: "queue.Queue[str | None]") -> None:
    try:
        for line in stream:
            out.put(line)
    finally:
        out.put(None)


def probe_server(server: ServerConfig, timeout: float = 10.0) -> list[dict[str, Any]]:
    if not server.command:
        raise ProbeError(
            f"server {server.name!r} has no stdio command "
            f"(transport={server.transport}); import a tools-list dump instead"
        )
    env = {**os.environ, **server.env}
    try:
        proc = subprocess.Popen(
            [server.command, *server.args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=env,
        )
    except OSError as exc:
        raise ProbeError(f"could not launch {server.command!r}: {exc}") from exc

    lines: "queue.Queue[str | None]" = queue.Queue()
    threading.Thread(target=_reader, args=(proc.stdout, lines), daemon=True).start()

    def send(payload: dict[str, Any]) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(payload) + "\n")
        proc.stdin.flush()

    def await_id(wanted: int) -> dict[str, Any]:
        import time
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProbeError(f"server {server.name!r} did not answer request {wanted} within {timeout}s")
            try:
                line = lines.get(timeout=remaining)
            except queue.Empty:
                raise ProbeError(f"server {server.name!r} did not answer request {wanted} within {timeout}s") from None
            if line is None:
                stderr = (proc.stderr.read() if proc.stderr else "") or ""
                raise ProbeError(
                    f"server {server.name!r} exited (code {proc.poll()}) before answering"
                    + (f"; stderr: {stderr.strip()[:300]}" if stderr.strip() else "")
                )
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue  # servers sometimes log to stdout; skip non-JSON
            if isinstance(message, dict) and message.get("id") == wanted:
                if "error" in message:
                    raise ProbeError(f"server {server.name!r} returned an error: {message['error']}")
                return message

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "contextdiet", "version": "0.1.0"},
        }})
        await_id(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        response = await_id(2)
        tools = (response.get("result") or {}).get("tools")
        if not isinstance(tools, list):
            raise ProbeError(f"server {server.name!r} returned no tools list")
        return [t for t in tools if isinstance(t, dict)]
    finally:
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        for stream in (proc.stdout, proc.stderr):
            if stream:
                stream.close()
