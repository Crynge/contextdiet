"""Findings and a savings plan. Every number here is derived from the
measured items and the stated thresholds -- no invented benchmarks."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from .models import Item

DEFAULT_THRESHOLDS = {"mcp_tool": 500, "skill": 2000, "rule": 2000}


def similarity(a: str, b: str) -> float:
    """Word-sequence similarity in [0, 1] (difflib over normalized words)."""
    words_a = re.sub(r"[^a-z0-9 ]+", " ", a.lower()).split()
    words_b = re.sub(r"[^a-z0-9 ]+", " ", b.lower()).split()
    if not words_a or not words_b:
        return 0.0
    return SequenceMatcher(None, words_a, words_b).ratio()


def analyse(
    items: list[Item],
    thresholds: dict[str, int] | None = None,
    similarity_threshold: float = 0.80,
) -> dict[str, Any]:
    limits = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    measured = [i for i in items if i.kind != "mcp_server"]
    findings: list[dict[str, Any]] = []
    plan: list[dict[str, Any]] = []

    for item in sorted(measured, key=lambda i: -i.tokens):
        limit = limits.get(item.kind)
        if limit and item.tokens > limit:
            findings.append({
                "type": "oversized", "kind": item.kind, "name": item.name,
                "tokens": item.tokens, "threshold": limit, "source": item.source,
                "message": f"{item.kind} {item.name} is ~{item.tokens} tokens (threshold {limit})",
            })
            plan.append({
                "action": f"Trim {item.kind} {item.name} to ~{limit} tokens",
                "estimated_saving_tokens": item.tokens - limit,
                "basis": "measured tokens minus the stated threshold; actual saving depends on what you cut",
            })

    # Near-duplicates, compared within a kind (tools vs tools, skills vs skills).
    for kind in ("mcp_tool", "skill", "rule"):
        group = [i for i in measured if i.kind == kind and i.text.strip()]
        for idx, a in enumerate(group):
            for b in group[idx + 1:]:
                ratio = similarity(a.text, b.text)
                if ratio >= similarity_threshold:
                    smaller = min(a, b, key=lambda i: i.tokens)
                    findings.append({
                        "type": "near_duplicate", "kind": kind,
                        "names": [a.name, b.name], "similarity": round(ratio, 3),
                        "message": f"{kind} {a.name} and {b.name} are {ratio:.0%} similar",
                    })
                    plan.append({
                        "action": f"Drop or merge one of {a.name} / {b.name}",
                        "estimated_saving_tokens": smaller.tokens,
                        "basis": "full measured cost of the smaller of the pair, if removed outright",
                    })

    for item in items:
        if item.kind == "mcp_server":
            findings.append({
                "type": "unmeasured_server", "kind": "mcp_server", "name": item.name,
                "source": item.source,
                "message": f"MCP server {item.name} is configured but unmeasured "
                           "(probe it or import a tools-list dump)",
            })

    plan.sort(key=lambda p: -p["estimated_saving_tokens"])
    by_kind: dict[str, dict[str, int]] = {}
    for item in measured:
        bucket = by_kind.setdefault(item.kind, {"count": 0, "tokens": 0, "always_on_tokens": 0, "on_demand_tokens": 0})
        bucket["count"] += 1
        bucket["tokens"] += item.tokens
        bucket["always_on_tokens"] += item.always_on_tokens
        bucket["on_demand_tokens"] += item.on_demand_tokens

    return {
        "totals": {
            "tokens": sum(i.tokens for i in measured),
            "always_on_tokens": sum(i.always_on_tokens for i in measured),
            "on_demand_tokens": sum(i.on_demand_tokens for i in measured),
            "items": len(measured),
            "unmeasured_servers": sum(1 for i in items if i.kind == "mcp_server"),
        },
        "by_kind": by_kind,
        "findings": findings,
        "savings_plan": plan,
        "note": "Token counts are heuristic estimates (+/-15-25% typical), not billing counts. "
                "Savings overlap: trimming and de-duplicating the same item do not stack.",
    }
