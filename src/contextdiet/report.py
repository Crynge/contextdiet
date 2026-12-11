from __future__ import annotations

from typing import Any

from .models import Item


def _sorted(items: list[Item]) -> list[Item]:
    return sorted(items, key=lambda i: (-i.tokens, i.kind, i.name))


def render_text(
    items: list[Item], analysis: dict[str, Any], explanation: str | None = None
) -> str:
    totals = analysis["totals"]
    lines = [
        "contextdiet — estimated token budget (heuristic, not billing)",
        f"  always-on : ~{totals['always_on_tokens']:,} tokens on every request",
        f"  on-demand : ~{totals['on_demand_tokens']:,} tokens when loaded",
        f"  total     : ~{totals['tokens']:,} tokens across {totals['items']} measured item(s)"
        + (f", {totals['unmeasured_servers']} unmeasured MCP server(s)" if totals["unmeasured_servers"] else ""),
        "",
        f"{'tokens':>8}  {'always':>8}  {'on-dem':>8}  {'kind':<11} name",
    ]
    for item in _sorted(items):
        tokens = f"{item.tokens:,}" if item.kind != "mcp_server" else "?"
        lines.append(
            f"{tokens:>8}  {item.always_on_tokens:>8,}  {item.on_demand_tokens:>8,}  "
            f"{item.kind:<11} {item.name}"
        )
    if analysis["findings"]:
        lines += ["", "Findings:"]
        lines += [f"  - {f['message']}" for f in analysis["findings"]]
    if analysis["savings_plan"]:
        lines += ["", "Savings plan (estimates; overlapping actions do not stack):"]
        lines += [
            f"  - save ~{p['estimated_saving_tokens']:,}: {p['action']}"
            for p in analysis["savings_plan"]
        ]
    lines += ["", analysis["note"]]
    if explanation:
        lines += ["", "—" * 3, "LLM trim plan (your own endpoint, --explain):", "", explanation]
    return "\n".join(lines) + "\n"


def render_markdown(
    items: list[Item], analysis: dict[str, Any], explanation: str | None = None
) -> str:
    totals = analysis["totals"]
    lines = [
        "# contextdiet report",
        "",
        f"- **Always-on:** ~{totals['always_on_tokens']:,} tokens on every request",
        f"- **On-demand:** ~{totals['on_demand_tokens']:,} tokens when loaded",
        f"- **Total measured:** ~{totals['tokens']:,} tokens across {totals['items']} item(s)",
        f"- **Unmeasured MCP servers:** {totals['unmeasured_servers']}",
        "",
        "| Tokens | Always-on | On-demand | Kind | Name | Source |",
        "|---:|---:|---:|---|---|---|",
    ]
    for item in _sorted(items):
        tokens = f"{item.tokens:,}" if item.kind != "mcp_server" else "unmeasured"
        lines.append(
            f"| {tokens} | {item.always_on_tokens:,} | {item.on_demand_tokens:,} | "
            f"{item.kind} | {item.name} | `{item.source}` |"
        )
    lines += ["", "## Findings", ""]
    lines += [f"- {f['message']}" for f in analysis["findings"]] or ["- None at the stated thresholds."]
    lines += ["", "## Savings plan", ""]
    lines += [
        f"- Save ~{p['estimated_saving_tokens']:,} tokens: {p['action']} ({p['basis']})"
        for p in analysis["savings_plan"]
    ] or ["- Nothing to trim at the stated thresholds."]
    lines += ["", f"_{analysis['note']}_"]
    if explanation:
        lines += ["", "## LLM trim plan (your own endpoint, `--explain`)", "", explanation]
    lines += [""]
    return "\n".join(lines)
