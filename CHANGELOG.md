# Changelog

## 0.2.0 — 2026-12-11

- Free / bring-your-own-key, stated and enforced: the audit was already
  standard-library-only, offline, keyless, and telemetry-free, and stays
  that way — the README now says so plainly, and tests booby-trap the
  network transport to prove the core never calls it.
- Optional `--explain` (on `scan` and `probe`): your own LLM turns the
  measured audit into a prioritised trim plan and rewrites bloated MCP tool
  descriptions shorter. Configured only by you, via
  `CONTEXTDIET_LLM_API_KEY` (fallback `OPENAI_API_KEY`),
  `CONTEXTDIET_LLM_BASE_URL`, and `CONTEXTDIET_LLM_MODEL` — any
  OpenAI-compatible endpoint, stdlib `urllib`, no bundled keys. `--ollama`
  uses a local model with no key and nothing leaving the machine. No key
  configured means one skip line and the complete audit, same exit code;
  a dead endpoint is a note, not a crash.
- The `--explain` payload boundary is test-covered: totals, item table,
  findings, savings plan, and up to five oversized tool descriptions —
  never config env values or key names, paths, rules/skill bodies, schemas,
  commands, or URLs.
- Tests 15 → 29, all offline with a mocked transport.

## 0.1.0 — 2026-12-11

First release.

- `scan`: MCP configs (JSON `mcpServers`/`servers`, Claude Code per-project
  nesting, TOML `mcp_servers` best-effort), tools-list JSON dumps in the
  shapes people actually have, Agent Skills (frontmatter always-on, body
  on-demand), rules files and directories.
- `probe`: launch a configured stdio MCP server, `initialize` + `tools/list`
  over newline-delimited JSON-RPC, measure the real tool schemas, with a
  timeout and clear failures. `--dump-out` saves the list for later scans.
- Findings: oversized tools/skills/rules, near-duplicates by word-sequence
  similarity, unmeasured servers, and a savings plan with an estimated
  saving and its basis per action.
- `--max-tokens` CI budget gate (exit 2), `--json`, `--markdown`.
- Secret values from configs are never printed or serialized (env keys only;
  URL credentials and query strings stripped), covered by tests.
- Bundled Agent Skill, sample data, and a fake MCP server for demos/tests.
