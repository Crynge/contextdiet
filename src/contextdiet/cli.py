from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, defaults, llm
from .findings import analyse
from .models import Item
from .probe import ProbeError, probe_server
from .report import render_markdown, render_text
from .scan import (
    ScanError, load_mcp_config, load_tools_dump, scan_rules, scan_skills,
    server_item, tool_item,
)

EXIT_BUDGET = 2


def _paths(values: list[str] | None) -> list[Path]:
    return [Path(v).expanduser() for v in values or []]


def _collect(args: argparse.Namespace) -> list[Item]:
    explicit = bool(args.mcp_config or args.skills_dir or args.rules or args.tools_dump)
    if explicit and not args.include_defaults:
        configs, skills, rules = _paths(args.mcp_config), _paths(args.skills_dir), _paths(args.rules)
    else:
        configs = _paths(args.mcp_config) + defaults.existing(defaults.MCP_CONFIGS)
        skills = _paths(args.skills_dir) + defaults.existing(defaults.SKILLS_DIRS)
        rules = _paths(args.rules) + defaults.existing(defaults.RULES)

    items: list[Item] = []
    measured_servers: set[str] = set()
    dump_items: list[Item] = []
    for path in _paths(args.tools_dump):
        dump_items += load_tools_dump(path)
    measured_servers = {str(i.detail.get("server")) for i in dump_items if i.detail.get("server")}

    servers = []
    for path in configs:
        servers += load_mcp_config(path)

    if args.probe:
        wanted = set(args.probe)
        for server in servers:
            if "all" in wanted or server.name in wanted:
                tools = probe_server(server, timeout=args.timeout)
                items += [tool_item(t, server.name, f"probe:{server.source}") for t in tools]
                measured_servers.add(server.name)

    items += dump_items
    # A server we measured is represented by its tools; the rest stay as
    # honest "unmeasured" inventory rather than an invented number.
    items += [server_item(s) for s in servers if s.name not in measured_servers]
    for path in skills:
        items += scan_skills(path)
    for path in rules:
        items += scan_rules(path)
    return items


def _explanation(args, items: list[Item], analysis: dict) -> str | None:
    """The optional BYOK layer. Never raises and never changes the exit
    code: no key (or a dead endpoint) is one stderr line, and the full
    offline audit -- budget gate included -- stands either way."""
    if not getattr(args, "explain", False):
        return None
    config = llm.resolve_config(ollama=args.ollama)
    if config is None:
        print(llm.SKIP_NOTE, file=sys.stderr)
        return None
    try:
        return llm.explain_audit(items, analysis, config)
    except llm.LLMError as exc:
        print(f"contextdiet: --explain failed ({exc}); the audit itself is unaffected.",
              file=sys.stderr)
        return None


def _emit(args, items: list[Item], analysis: dict) -> None:
    explanation = _explanation(args, items, analysis)
    if args.markdown:
        text = render_markdown(items, analysis, explanation)
        if args.markdown == "-":
            print(text, end="")
        else:
            Path(args.markdown).expanduser().write_text(text, encoding="utf-8")
            print(f"wrote {args.markdown}", file=sys.stderr)
    if args.json:
        payload = {
            "items": [i.to_dict() for i in sorted(items, key=lambda i: -i.tokens)],
            **analysis,
        }
        if getattr(args, "explain", False):
            payload["explanation"] = explanation  # null when skipped/failed
        print(json.dumps(payload, indent=2))
    elif args.markdown != "-":
        print(render_text(items, analysis, explanation), end="")


def cmd_scan(args: argparse.Namespace) -> int:
    items = _collect(args)
    thresholds = {}
    if args.tool_threshold is not None:
        thresholds["mcp_tool"] = args.tool_threshold
    if args.doc_threshold is not None:
        thresholds["skill"] = thresholds["rule"] = args.doc_threshold
    analysis = analyse(items, thresholds=thresholds, similarity_threshold=args.similarity)
    _emit(args, items, analysis)
    if args.max_tokens is not None:
        key = "always_on_tokens" if args.budget_scope == "always-on" else "tokens"
        actual = analysis["totals"][key]
        if actual > args.max_tokens:
            print(
                f"contextdiet: BUDGET EXCEEDED — {args.budget_scope} ~{actual:,} "
                f"tokens > --max-tokens {args.max_tokens:,}",
                file=sys.stderr,
            )
            return EXIT_BUDGET
    return 0


def cmd_probe(args: argparse.Namespace) -> int:
    servers = []
    for path in _paths(args.mcp_config) or defaults.existing(defaults.MCP_CONFIGS):
        servers += load_mcp_config(path)
    matches = [s for s in servers if s.name == args.server]
    if not matches:
        known = ", ".join(sorted({s.name for s in servers})) or "none found"
        raise ScanError(f"no MCP server named {args.server!r} (known: {known})")
    server = matches[0]
    tools = probe_server(server, timeout=args.timeout)
    if args.dump_out:
        Path(args.dump_out).expanduser().write_text(
            json.dumps({"server": server.name, "tools": tools}, indent=2) + "\n", encoding="utf-8"
        )
        print(f"wrote {args.dump_out}", file=sys.stderr)
    items = [tool_item(t, server.name, f"probe:{server.source}") for t in tools]
    analysis = analyse(items)
    _emit(args, items, analysis)
    return 0


def cmd_defaults(args: argparse.Namespace) -> int:
    for label, candidates in (("MCP configs", defaults.MCP_CONFIGS),
                              ("Skills dirs", defaults.SKILLS_DIRS),
                              ("Rules", defaults.RULES)):
        print(f"{label} (defaults, all overridable by flags):")
        for raw in candidates:
            print(f"  {'[found]' if Path(raw).expanduser().exists() else '[     ]'} {raw}")
    return 0


def _add_explain_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--explain", action="store_true",
        help="optional: ask YOUR OWN LLM (CONTEXTDIET_LLM_API_KEY / _BASE_URL / "
             "_MODEL) for a prioritised trim plan and shorter tool descriptions; "
             "skipped with one line when nothing is configured",
    )
    parser.add_argument(
        "--ollama", action="store_true",
        help="with --explain: use a local Ollama (http://localhost:11434/v1, "
             "no key, nothing leaves your machine)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contextdiet",
        description="Audit the token budget of your coding agent: MCP tool "
                    "descriptions, Agent Skills, and rules files.",
    )
    parser.add_argument("--version", action="version", version=f"contextdiet {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="measure configs, dumps, skills, and rules")
    scan.add_argument("--mcp-config", action="append", metavar="PATH", help="MCP config JSON/TOML (repeatable)")
    scan.add_argument("--tools-dump", action="append", metavar="PATH", help="tools-list JSON dump (repeatable)")
    scan.add_argument("--skills-dir", action="append", metavar="PATH", help="directory of skills (repeatable)")
    scan.add_argument("--rules", action="append", metavar="PATH", help="rules file or directory (repeatable)")
    scan.add_argument("--probe", action="append", metavar="SERVER|all",
                      help="also launch this configured stdio server and measure its real tools/list")
    scan.add_argument("--timeout", type=float, default=10.0, help="probe timeout in seconds (default 10)")
    scan.add_argument("--include-defaults", action="store_true",
                      help="scan default locations too, even when explicit paths are given")
    scan.add_argument("--max-tokens", type=int, metavar="N", help="exit 2 if the budget is exceeded (CI gate)")
    scan.add_argument("--budget-scope", choices=("always-on", "total"), default="always-on")
    scan.add_argument("--tool-threshold", type=int, help="oversized threshold for one MCP tool (default 500)")
    scan.add_argument("--doc-threshold", type=int, help="oversized threshold for a skill/rules file (default 2000)")
    scan.add_argument("--similarity", type=float, default=0.80, help="near-duplicate threshold 0-1 (default 0.80)")
    scan.add_argument("--json", action="store_true", help="JSON output")
    scan.add_argument("--markdown", metavar="PATH|-", help="also write a Markdown report")
    _add_explain_flags(scan)
    scan.set_defaults(func=cmd_scan)

    probe = sub.add_parser("probe", help="launch one configured stdio MCP server and measure its tools")
    probe.add_argument("server")
    probe.add_argument("--mcp-config", action="append", metavar="PATH")
    probe.add_argument("--timeout", type=float, default=10.0)
    probe.add_argument("--dump-out", metavar="PATH", help="save the raw tools list for later --tools-dump scans")
    probe.add_argument("--json", action="store_true")
    probe.add_argument("--markdown", metavar="PATH|-")
    _add_explain_flags(probe)
    probe.set_defaults(func=cmd_probe)

    show = sub.add_parser("defaults", help="print the default locations and which exist")
    show.set_defaults(func=cmd_defaults)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ScanError, ProbeError) as exc:
        print(f"contextdiet: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
