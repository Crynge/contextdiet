"""Reading MCP configs, tools-list dumps, skills, and rules files.

Config shapes handled (all paths are flag-driven; see defaults.py):
- JSON with a top-level "mcpServers" object (Claude Code .mcp.json,
  Cursor ~/.cursor/mcp.json), or "servers" (some other clients).
- Claude Code ~/.claude.json style: top-level "mcpServers" plus nested
  "projects": {"/path": {"mcpServers": {...}}}.
- TOML (via tomllib, best-effort): [mcp_servers.<name>] tables, as used
  by Codex-style config.toml files.

Secret handling: env *values* are kept in memory only so `probe` can
launch a server the way your client would. They are never put on an
Item, never serialized, and never printed. URLs have credentials and
query strings stripped at parse time.
"""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .models import Item, ServerConfig
from .tokens import estimate_tokens


class ScanError(ValueError):
    pass


def _safe_url(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _server(name: str, raw: Any, source: str) -> ServerConfig:
    if not isinstance(raw, dict):
        raise ScanError(f"{source}: server {name!r} is not an object")
    env_raw = raw.get("env") or {}
    env = {str(k): str(v) for k, v in env_raw.items()} if isinstance(env_raw, dict) else {}
    url = raw.get("url") or raw.get("httpUrl")
    args = raw.get("args") or []
    return ServerConfig(
        name=str(name),
        source=source,
        command=str(raw["command"]) if raw.get("command") else None,
        args=[str(a) for a in args] if isinstance(args, list) else [],
        env_keys=sorted(env),
        env=env,
        transport=str(raw.get("type") or raw.get("transport") or ("http" if url else "stdio")),
        url=_safe_url(str(url)) if url else None,
    )


def _servers_from_mapping(mapping: Any, source: str) -> list[ServerConfig]:
    if not isinstance(mapping, dict):
        return []
    return [_server(name, raw, source) for name, raw in mapping.items()]


def load_mcp_config(path: Path) -> list[ServerConfig]:
    """Parse one MCP config file. Unknown/extra keys are ignored."""
    if not path.is_file():
        raise ScanError(f"MCP config not found: {path}")
    if path.suffix == ".toml":
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ScanError(f"{path}: invalid TOML: {exc}") from exc
        servers = _servers_from_mapping(data.get("mcp_servers"), str(path))
        servers += _servers_from_mapping(data.get("mcpServers"), str(path))
        return servers
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScanError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ScanError(f"{path}: expected a JSON object at the top level")
    servers: list[ServerConfig] = []
    for key in ("mcpServers", "servers"):
        servers += _servers_from_mapping(data.get(key), str(path))
    projects = data.get("projects")
    if isinstance(projects, dict):
        for project, body in projects.items():
            if isinstance(body, dict):
                servers += _servers_from_mapping(
                    body.get("mcpServers"), f"{path} [project {project}]"
                )
    return servers


def server_item(server: ServerConfig) -> Item:
    """Config-only inventory entry. Token cost is 0 *measured* -- a config
    file does not contain tool descriptions, and inventing a number for a
    server we have not probed or imported would be fabrication."""
    return Item(
        kind="mcp_server",
        name=server.name,
        source=server.source,
        tokens=0,
        always_on_tokens=0,
        detail={
            "transport": server.transport,
            "command": server.command,
            "env_keys": server.env_keys,
            "url": server.url,
            "measured": False,
            "note": "config only; probe it or import a tools-list dump to measure tool schemas",
        },
    )


def tool_item(tool: dict[str, Any], server: str, source: str) -> Item:
    name = str(tool.get("name") or "<unnamed>")
    # What the model actually pays for is the serialized tool definition:
    # name + description + input schema, on every request.
    serialized = json.dumps(tool, sort_keys=True, ensure_ascii=False)
    tokens = estimate_tokens(serialized)
    return Item(
        kind="mcp_tool",
        name=f"{server}/{name}" if server else name,
        source=source,
        tokens=tokens,
        always_on_tokens=tokens,
        detail={
            "server": server or None,
            "description_tokens": estimate_tokens(str(tool.get("description") or "")),
            "schema_tokens": estimate_tokens(
                json.dumps(tool.get("inputSchema") or tool.get("input_schema") or {}, sort_keys=True)
            ),
        },
        text=f"{name} {tool.get('description') or ''}",
    )


def tools_from_dump(data: Any, source: str) -> list[Item]:
    """Accept the shapes people actually end up with:
    {"tools": [...]}, a raw JSON-RPC response {"result": {"tools": [...]}},
    a bare list, {"server": "x", "tools": [...]}, or a mapping of
    server name -> tools list / {"tools": [...]}.
    """
    items: list[Item] = []
    if isinstance(data, list):
        return [tool_item(t, "", source) for t in data if isinstance(t, dict)]
    if not isinstance(data, dict):
        raise ScanError(f"{source}: unrecognised tools dump shape")
    if isinstance(data.get("result"), dict):
        data = data["result"]
    if isinstance(data.get("tools"), list):
        server = str(data.get("server") or "")
        return [tool_item(t, server, source) for t in data["tools"] if isinstance(t, dict)]
    for server, body in data.items():
        tools = body.get("tools") if isinstance(body, dict) else body
        if isinstance(tools, list):
            items += [tool_item(t, str(server), source) for t in tools if isinstance(t, dict)]
    if not items:
        raise ScanError(f"{source}: no tools found in dump")
    return items


def load_tools_dump(path: Path) -> list[Item]:
    if not path.is_file():
        raise ScanError(f"tools dump not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScanError(f"{path}: invalid JSON: {exc}") from exc
    return tools_from_dump(data, str(path))


_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.DOTALL)


def split_frontmatter(text: str) -> tuple[dict[str, str], str, str]:
    """Return (flat frontmatter fields, raw frontmatter, body).

    A tiny flat key: value reader, not a YAML parser -- enough for the
    name/description fields skills use, and honest about it.
    """
    match = _FRONTMATTER.match(text)
    if not match:
        return {}, "", text
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip().strip("\"'")
    return fields, match.group(0), text[match.end():]


def scan_skills(root: Path) -> list[Item]:
    """Skills are directories containing SKILL.md. The frontmatter
    (name + description) is what clients keep always-on; the body is
    loaded on demand, so the two are counted separately."""
    if not root.exists():
        raise ScanError(f"skills directory not found: {root}")
    skill_files = [root / "SKILL.md"] if (root / "SKILL.md").is_file() else sorted(root.rglob("SKILL.md"))
    items = []
    for path in skill_files:
        text = path.read_text(encoding="utf-8", errors="replace")
        fields, frontmatter, body = split_frontmatter(text)
        always = estimate_tokens(frontmatter) if frontmatter else estimate_tokens(fields.get("description", ""))
        on_demand = estimate_tokens(body)
        items.append(
            Item(
                kind="skill",
                name=fields.get("name") or path.parent.name,
                source=str(path),
                tokens=always + on_demand,
                always_on_tokens=always,
                on_demand_tokens=on_demand,
                detail={"description": fields.get("description", "")[:200]},
                text=f"{fields.get('name','')} {fields.get('description','')} {body}",
            )
        )
    return items


_RULE_SUFFIXES = {".md", ".mdc", ".txt", ""}


def scan_rules(path: Path) -> list[Item]:
    """A rules file (CLAUDE.md, AGENTS.md, ...) or a directory of them
    (.cursor/rules). Rules are treated as always-on; if your client
    loads some conditionally, scan them separately and say so."""
    if not path.exists():
        raise ScanError(f"rules path not found: {path}")
    files = [path] if path.is_file() else sorted(
        p for p in path.rglob("*") if p.is_file() and p.suffix in _RULE_SUFFIXES
    )
    items = []
    for file in files:
        text = file.read_text(encoding="utf-8", errors="replace")
        tokens = estimate_tokens(text)
        items.append(
            Item(kind="rule", name=file.name, source=str(file), tokens=tokens,
                 always_on_tokens=tokens, text=text)
        )
    return items
