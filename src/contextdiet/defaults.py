"""Default locations, documented -- not gospel.

Clients move files between versions and platforms. These are the common
locations at the time of writing; every one of them is overridable with
--mcp-config / --skills-dir / --rules, and `contextdiet defaults` prints
exactly what would be looked at. Missing defaults are skipped silently;
missing paths you named explicitly are an error.
"""
from __future__ import annotations

from pathlib import Path

MCP_CONFIGS = [
    "~/.claude.json",        # Claude Code (user + per-project servers)
    ".mcp.json",             # Claude Code (project)
    "~/.cursor/mcp.json",    # Cursor (user)
    ".cursor/mcp.json",      # Cursor (project)
    "~/.codex/config.toml",  # Codex-style TOML, best-effort
]
SKILLS_DIRS = ["~/.claude/skills", ".claude/skills", "skills"]
RULES = ["CLAUDE.md", "AGENTS.md", ".cursor/rules", "~/.claude/CLAUDE.md"]


def existing(candidates: list[str]) -> list[Path]:
    seen: list[Path] = []
    for raw in candidates:
        path = Path(raw).expanduser()
        if path.exists() and path.resolve() not in [p.resolve() for p in seen]:
            seen.append(path)
    return seen
