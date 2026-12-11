---
name: contextdiet
description: Audit how many tokens an agent setup costs before the first prompt — MCP tool descriptions, Agent Skills, CLAUDE.md/AGENTS.md/rules — and find oversized or duplicate items. Use when context or quota feels bloated, before adding another MCP server, or to gate context growth in CI.
---

# contextdiet

Measure first; do not guess which server or skill is expensive.

## Run it

```bash
contextdiet defaults            # what would be scanned, and what exists
contextdiet scan                # default locations that exist
contextdiet scan --mcp-config .mcp.json --skills-dir .claude/skills --rules CLAUDE.md
contextdiet probe <server> --mcp-config .mcp.json --dump-out tools.json
contextdiet scan --tools-dump tools.json --json
```

Config files alone do not contain tool descriptions, so an unprobed server
is reported as **unmeasured**, never as a made-up number. To measure it,
either `probe` it (stdio only; it launches the configured command and asks
for `tools/list` — get the user's go-ahead first, since it runs their
command) or import a tools-list dump.

## Read the output

- **Always-on** is paid on every request: tool definitions, rules, skill
  frontmatter. This is the number that eats quota.
- **On-demand** is skill bodies, paid only when loaded.
- Findings flag oversized items and near-duplicates; the savings plan gives
  an estimated saving per action. Overlapping actions do not stack.

## Rules for reporting

- Counts are heuristic estimates (roughly +/-15-25%), not billing counts.
  Say "about", and never present them as exact or as money saved.
- Recommend cuts in order of saving, but check with the user before removing
  a server, skill, or rule — cheap is not the same as useless.
- Never copy secret values out of configs. contextdiet prints env keys only;
  keep it that way in anything you write.

## CI gate

```bash
contextdiet scan --mcp-config .mcp.json --tools-dump tools.json \
  --rules CLAUDE.md --max-tokens 8000   # exit 2 when always-on grows past it
```
