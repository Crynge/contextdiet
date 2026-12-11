from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Item:
    """One measured thing: an MCP tool, a skill, a rules file, a server."""

    kind: str  # mcp_tool | mcp_server | skill | rule
    name: str
    source: str
    tokens: int
    always_on_tokens: int
    on_demand_tokens: int = 0
    detail: dict[str, Any] = field(default_factory=dict)
    text: str = field(default="", repr=False)  # for similarity; never serialized

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "source": self.source,
            "tokens": self.tokens,
            "always_on_tokens": self.always_on_tokens,
            "on_demand_tokens": self.on_demand_tokens,
            "detail": self.detail,
        }


@dataclass
class ServerConfig:
    name: str
    source: str
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env_keys: list[str] = field(default_factory=list)  # keys only, never values
    env: dict[str, str] = field(default_factory=dict, repr=False)  # probe-only, never serialized
    transport: str = "stdio"
    url: str | None = None  # credentials/query stripped at parse time

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "source": self.source,
            "command": self.command,
            "args": self.args,
            "env_keys": self.env_keys,
            "transport": self.transport,
            "url": self.url,
        }
