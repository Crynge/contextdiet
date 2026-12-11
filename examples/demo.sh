#!/usr/bin/env bash
# Run from the repo root:  bash examples/demo.sh
set -euo pipefail
export PYTHONPATH=src
echo "== scan the bundled sample (config + tools dump + skills + rules) =="
python3 -m contextdiet.cli scan \
  --mcp-config examples/sample/mcp.json \
  --tools-dump examples/sample/tools-dump.json \
  --skills-dir examples/sample/skills \
  --rules examples/sample/rules/CLAUDE.md
echo
echo "== probe the fake MCP server for its real tools/list =="
python3 -m contextdiet.cli probe fake --mcp-config examples/sample/mcp.json
echo
echo "== budget gate (expected to fail with exit 2) =="
python3 -m contextdiet.cli scan --tools-dump examples/sample/tools-dump.json \
  --max-tokens 500 || echo "gate exit code: $?"
