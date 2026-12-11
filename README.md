# contextdiet

**Audit the token budget of your coding agent — MCP tool descriptions,
Agent Skills, rules/`CLAUDE.md` — and find the bloat before it eats your quota.**

Every MCP server you add ships its full tool descriptions and schemas on
*every* request. Skills and rules pile on top. Nobody shows you the bill
until your context window is half gone before you have typed anything.
`contextdiet` measures it, ranks it, and tells you what to cut.

Python 3.11+, standard library only, MIT. **Free, and the whole audit needs
no API key, no account, and no network** — no proxying your traffic anywhere,
no telemetry. The one optional AI extra runs on a key *you* bring (or a local
model); see [Free, and bring your own key](#free-and-bring-your-own-key).

## Quick start

```bash
pip install .          # or just run it in place: PYTHONPATH=src python3 -m contextdiet.cli
contextdiet defaults   # which config/skill/rules locations it would look at
contextdiet scan       # scan the default locations that exist
```

Point it at exactly what you want (every path is a flag, all repeatable):

```bash
contextdiet scan \
  --mcp-config .mcp.json \
  --tools-dump tools.json \
  --skills-dir .claude/skills \
  --rules CLAUDE.md
```

## What it looks like

Real output from the bundled sample data (`bash examples/demo.sh`) — a fake
MCP server with one bloated tool and two near-duplicates, two copy-pasted
skills, and a rules file:

```text
contextdiet — estimated token budget (heuristic, not billing)
  always-on : ~1,368 tokens on every request
  on-demand : ~112 tokens when loaded
  total     : ~1,480 tokens across 6 measured item(s), 1 unmeasured MCP server(s)

  tokens    always    on-dem  kind        name
   1,154     1,154         0  mcp_tool    fake/search_codebase
      84        28        56  skill       pdf-helper
      84        28        56  skill       pdf-tools
      58        58         0  rule        CLAUDE.md
      51        51         0  mcp_tool    fake/read_file_contents
      49        49         0  mcp_tool    fake/read_file
       ?         0         0  mcp_server  remote-docs

Findings:
  - mcp_tool fake/search_codebase is ~1154 tokens (threshold 500)
  - mcp_tool fake/read_file and fake/read_file_contents are 96% similar
  - skill pdf-helper and pdf-tools are 96% similar
  - MCP server remote-docs is configured but unmeasured (probe it or import a tools-list dump)

Savings plan (estimates; overlapping actions do not stack):
  - save ~654: Trim mcp_tool fake/search_codebase to ~500 tokens
  - save ~84: Drop or merge one of pdf-helper / pdf-tools
  - save ~49: Drop or merge one of fake/read_file / fake/read_file_contents

Token counts are heuristic estimates (+/-15-25% typical), not billing counts. Savings overlap: trimming and de-duplicating the same item do not stack.
```

Note the `?`: a config file does not contain tool descriptions, so a server
that has not been measured is reported as **unmeasured**, not given an
invented number.

## Measuring MCP tools for real

Three ways, in increasing order of effort:

1. **Config-only inventory** — `scan` lists every configured server so you
   at least know what is plugged in.
2. **Probe it** (stdio servers): `contextdiet` launches the command from
   your own config, sends `initialize` + `tools/list`, measures the real
   schemas, and shuts it down. It never calls a tool.

   ```bash
   contextdiet probe github --mcp-config .mcp.json --dump-out github-tools.json
   contextdiet scan --mcp-config .mcp.json --probe all
   ```

3. **Import a tools-list dump** — best for remote servers and for CI, where
   you do not want to launch anything. Capture one with
   `probe --dump-out`, with your client's MCP inspector, or by saving a raw
   `tools/list` JSON-RPC response. Accepted shapes: `{"tools": [...]}`, a raw
   JSON-RPC response, a bare list, `{"server": "x", "tools": [...]}`, or a
   mapping of server name to tools.

## Keep it on the diet (CI gate)

```bash
contextdiet scan --mcp-config .mcp.json --tools-dump tools.json \
  --rules CLAUDE.md --max-tokens 8000
# exit 0 within budget, exit 2 over it, exit 1 on a real error
```

The budget applies to **always-on** tokens by default (what you pay per
request); `--budget-scope total` gates everything. Also: `--json` for
machines, `--markdown report.md` for pull requests.

## What it finds

- **Oversized** tool descriptions, skills, and rules files (thresholds are
  flags: `--tool-threshold`, `--doc-threshold`).
- **Near-duplicates** — two tools or two skills saying the same thing
  (word-sequence similarity, `--similarity`).
- **Always-on vs on-demand** — tool definitions, rules, and skill
  frontmatter are paid every request; skill bodies only when loaded.
- **A savings plan** — each action with its estimated saving and the basis
  for that number. Overlapping actions do not stack, and the report says so.

There is also a bundled Agent Skill in [`skills/contextdiet/`](skills/contextdiet/)
so your agent can audit itself.

## Free, and bring your own key

contextdiet is free of cost, MIT licensed, and complete offline: scanning,
probing, findings, the savings plan, the CI budget gate, JSON and Markdown
reports are all standard-library Python with **no API key, no paid service,
no account, no telemetry, and no network calls**. Nothing is bundled and
nothing phones home. (`probe` launches an MCP server from your own config on
your own machine, only when you ask it to.)

The single job a heuristic cannot do is judgement in plain language — *which
cut first, what do I lose, and how should this 1,100-token tool description
actually read?* That is `--explain`, and it is strictly optional and
bring-your-own-key:

```bash
export CONTEXTDIET_LLM_API_KEY=...        # your key; OPENAI_API_KEY also works
# optional: any OpenAI-compatible endpoint and model
export CONTEXTDIET_LLM_BASE_URL=https://api.openai.com/v1   # the default
export CONTEXTDIET_LLM_MODEL=gpt-4o-mini                    # the default
contextdiet scan --mcp-config .mcp.json --tools-dump tools.json --explain
```

It appends a prioritised trim plan (ordered cuts, estimated saving, the
trade-off of each) and shorter rewrites of your bloated MCP tool descriptions
that keep what the tool does, when to use it, and the constraints a model
needs. It works in text, `--markdown`, and `--json` (an `explanation` field),
on `scan` and `probe`.

**Prefer free and local?** Point it at [Ollama](https://ollama.com) — no key,
no cost, nothing leaves your machine:

```bash
ollama pull llama3.1
contextdiet scan --tools-dump tools.json --explain --ollama
# CONTEXTDIET_LLM_MODEL=qwen3 to use a different local model
```

`--ollama` is just shorthand for `http://localhost:11434/v1`; any local or
self-hosted OpenAI-compatible server works by setting
`CONTEXTDIET_LLM_BASE_URL` (and usually `CONTEXTDIET_LLM_MODEL`) with no key
at all.

**No key configured?** `--explain` prints one line saying it was skipped and
the full audit stands — same output, same exit code, budget gate included.
Never an error, never a nag, and without `--explain` a configured key is
never touched. A dead endpoint is a one-line note too, not a crash.

**What is sent, exactly** (only when you pass `--explain`): the totals, the
item table (kind, name, token estimates), the findings, the savings plan,
and — for up to five oversized MCP tools — the tool name and description
text, so it can be rewritten. Never sent: config env values or key names,
file paths, rules or skill bodies, tool schemas, commands, or URLs. That
boundary is covered by tests, and with `--ollama` even the audit stays local.
You pay your own provider for that one call, if you use a paid one;
contextdiet itself never charges anything.

---

## Advanced

### How token estimation works (and its error bars)

No tokenizer ships in the Python standard library, and every model family
tokenizes differently, so contextdiet uses a documented heuristic instead of
pretending:

```text
tokens ~= ceil(weighted_characters / 4)   # ASCII weighs 1, non-ASCII weighs 2
```

Four characters per token is the long-standing rule of thumb for English
prose and JSON. Expect roughly **+/-15-25%** on prose and schemas, worse on
dense code, base64, or minified text. That is fine for ranking what is big,
spotting duplicates, and gating growth over time — the same ruler is applied
to everything. It is **not** a billing count, and contextdiet will never
present it as one. Need exact numbers for one model? Run that vendor's
tokenizer on the same files.

What gets measured, precisely: an MCP tool is its full serialized definition
(name + description + input schema), because that is what the model receives;
a skill is frontmatter (always-on) plus body (on-demand); a rules file is the
whole file, always-on.

### Config shapes

Defaults are conveniences, not gospel — clients move files between versions,
so run `contextdiet defaults` and override anything with flags. Understood
shapes:

| Shape | Typical location |
|---|---|
| JSON `mcpServers` | `.mcp.json`, `~/.cursor/mcp.json`, `.cursor/mcp.json` |
| JSON `mcpServers` + nested `projects.*.mcpServers` | `~/.claude.json` |
| JSON `servers` | some other clients |
| TOML `[mcp_servers.<name>]` (best-effort) | `~/.codex/config.toml` |
| Skills: directories containing `SKILL.md` | `~/.claude/skills`, `.claude/skills`, `skills` |
| Rules: a file, or a directory of `.md`/`.mdc`/`.txt` | `CLAUDE.md`, `AGENTS.md`, `.cursor/rules` |

Unknown keys are ignored. Skill frontmatter is read with a small flat
`key: value` reader, not a YAML parser — enough for `name`/`description`.

### Secrets

Config files contain API keys, so: env **values** are held in memory only so
`probe` can launch a server the way your client would, and are never printed,
serialized, or written to a report — only env key names appear. URL
credentials and query strings are stripped at parse time. Tests cover all of
this, including JSON and Markdown output. Still, read a report before you
paste it into a public issue: server and project names are in there.

### The probe, precisely

`probe` runs a command from *your own config file*, with that config's env,
speaks newline-delimited JSON-RPC (the MCP stdio transport), sends
`initialize`, `notifications/initialized`, and `tools/list`, then closes
stdin and waits, killing the process if it lingers. `--timeout` bounds each
response; a server that exits, errors, or never answers produces a clear
error, not a hang. Non-JSON stdout lines (servers that log) are skipped.
Remote HTTP/SSE servers are not probed — capture a dump instead. Servers
that paginate `tools/list` are measured on their first page; if yours does,
please open an issue with a (redacted) dump.

### FAQ

**Why is my server unmeasured?** Because a config only says how to launch it.
Probe it or import a dump — see above. Guessing from the server's name would
be fiction.

**Are rules really always-on?** In most clients, yes. If yours loads some
rules conditionally (globs, manual attach), scan those separately and read
the number accordingly; contextdiet does not parse client-specific rule
metadata yet.

**The duplicate detector flagged two tools I need.** Similarity is textual,
not semantic — `read_file` and `read_file_at_ref` may legitimately sound
alike. Raise `--similarity`, or keep both with eyes open. It is a prompt to
look, not a verdict.

**Does it proxy or log my LLM traffic?** No. Non-goals, permanently:
proxying traffic, exact billing claims, telemetry, and phoning home. It reads
files you point it at and, only when you ask, launches a server you
configured. The one network call in the codebase is the optional
`--explain`, to an endpoint you configured with your own key (or your local
Ollama) — see [Free, and bring your own key](#free-and-bring-your-own-key)
for exactly what it sends.

**Can I use it for non-coding agents?** Yes — anything with MCP configs,
`SKILL.md` directories, or Markdown instructions measures the same way.

## Development

```bash
python3 -m unittest discover -s tests -v   # 29 tests, temp fixtures + a fake MCP server; LLM tests mock the transport, no network or keys
bash examples/demo.sh
```

MIT licensed. Built by Sameer Alam.
