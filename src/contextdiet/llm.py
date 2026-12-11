"""Optional bring-your-own-key LLM layer: ``--explain``.

contextdiet is free and complete without this module ever running. The
audit, findings, savings plan, probe, and CI gate are pure standard
library, offline, and need no account anywhere. ``--explain`` exists for
the one job a heuristic genuinely cannot do: turning the measured audit
into a prioritised trim plan in plain language, and rewriting bloated
MCP tool descriptions shorter without changing what they mean.

It only runs when *you* ask for it (``--explain``) and *you* supply the
endpoint, via environment variables:

- ``CONTEXTDIET_LLM_API_KEY``  (falls back to ``OPENAI_API_KEY``)
- ``CONTEXTDIET_LLM_BASE_URL`` (default ``https://api.openai.com/v1``;
  any OpenAI-compatible ``/chat/completions`` endpoint works)
- ``CONTEXTDIET_LLM_MODEL``    (default ``gpt-4o-mini``)

No key is bundled, nothing is proxied through the author, and there is
no telemetry. Local models need no key at all: ``--ollama`` points at
``http://localhost:11434/v1`` (model ``llama3.1`` unless
``CONTEXTDIET_LLM_MODEL`` says otherwise), and an explicitly set
``CONTEXTDIET_LLM_BASE_URL`` with no key is treated the same way
(self-hosted / local servers). If nothing is configured, ``--explain``
prints one skip line and the full audit still stands -- never an error.

What is sent, exactly: the totals, the item table (kind, name, token
estimates), the findings, the savings plan, and -- for up to five
oversized MCP tools -- the tool name and description text, so it can be
rewritten shorter. What is never sent: config env values or key names,
file paths, rules/skill bodies, tool schemas, or anything else from
your configs. With ``--ollama`` even that stays on your machine.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .models import Item

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
OLLAMA_BASE_URL = "http://localhost:11434/v1"
OLLAMA_MODEL = "llama3.1"

MAX_REWRITES = 5
MAX_DESCRIPTION_CHARS = 6000

SKIP_NOTE = (
    "contextdiet: --explain skipped — no LLM configured "
    "(set CONTEXTDIET_LLM_API_KEY, or run a local model with --ollama); "
    "the audit is complete without it."
)

# A transport takes (url, headers, payload, timeout) and returns the
# decoded JSON body. Injectable so tests never touch the network.
Transport = Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]]


class LLMError(RuntimeError):
    pass


@dataclass
class LLMConfig:
    base_url: str
    model: str
    api_key: str | None = None  # None for local/self-hosted endpoints


def resolve_config(
    env: Mapping[str, str] | None = None, *, ollama: bool = False
) -> LLMConfig | None:
    """The user's own endpoint, or None if they have configured nothing.

    None is a normal state, not a failure: the caller prints SKIP_NOTE
    and carries on with the complete offline audit.
    """
    env = os.environ if env is None else env
    key = env.get("CONTEXTDIET_LLM_API_KEY") or env.get("OPENAI_API_KEY") or None
    base_url = (env.get("CONTEXTDIET_LLM_BASE_URL") or "").rstrip("/") or None
    model = env.get("CONTEXTDIET_LLM_MODEL") or None
    if ollama:
        return LLMConfig(
            base_url=base_url or OLLAMA_BASE_URL,
            model=model or OLLAMA_MODEL,
            api_key=key,
        )
    if key is None and base_url is None:
        return None
    # A base URL with no key means a local/self-hosted server; a key with
    # no base URL means the default OpenAI-compatible endpoint.
    return LLMConfig(
        base_url=base_url or DEFAULT_BASE_URL,
        model=model or DEFAULT_MODEL,
        api_key=key,
    )


def _urllib_transport(
    url: str, headers: dict[str, str], payload: dict[str, Any], timeout: float
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Status only: an error body can echo request details, and the
        # status plus the endpoint is what the user needs to fix it.
        raise LLMError(f"{url} returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise LLMError(f"could not reach {url}: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LLMError(f"{url} did not return JSON") from exc


def chat(
    config: LLMConfig,
    messages: list[dict[str, str]],
    *,
    transport: Transport | None = None,
    timeout: float = 60.0,
) -> str:
    headers = {}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    body = (transport or _urllib_transport)(
        f"{config.base_url}/chat/completions",
        headers,
        {"model": config.model, "messages": messages},
        timeout,
    )
    try:
        content = body["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(
            f"{config.base_url} returned no choices[0].message.content "
            "(is it an OpenAI-compatible /chat/completions endpoint?)"
        ) from exc
    if not isinstance(content, str) or not content.strip():
        raise LLMError(f"{config.base_url} returned an empty completion")
    return content.strip()


_SYSTEM = (
    "You are helping a developer trim the token budget of their coding "
    "agent (MCP tool descriptions, Agent Skills, rules files). You are "
    "given a measured audit: token counts are heuristic estimates "
    "(+/-15-25%), not billing counts, and overlapping savings do not "
    "stack. Use only the numbers given -- never invent measurements, "
    "benchmarks, or items that are not in the audit. Reply in Markdown "
    "with two sections:\n"
    "1. 'Prioritised trim plan' -- the cuts worth making first, in "
    "order, each with its estimated saving from the audit and one "
    "sentence on the trade-off (what capability or guidance is lost, "
    "if any). Say plainly if something flagged is probably worth "
    "keeping.\n"
    "2. 'Shorter tool descriptions' -- only if bloated tool "
    "descriptions are provided: for each, a rewritten description at "
    "least 40% shorter that preserves what the tool does, when to use "
    "it, and any constraints a model needs to call it correctly. Do "
    "not invent parameters or behaviour. If none are provided, omit "
    "this section.\n"
    "Be concise and concrete; no preamble, no generic advice about "
    "prompt engineering."
)


def _bloated_tools(items: list[Item], analysis: dict[str, Any]) -> list[Item]:
    oversized = {
        f["name"]
        for f in analysis["findings"]
        if f["type"] == "oversized" and f["kind"] == "mcp_tool"
    }
    tools = [i for i in items if i.kind == "mcp_tool" and i.name in oversized and i.text.strip()]
    return sorted(tools, key=lambda i: -i.tokens)[:MAX_REWRITES]


def build_messages(items: list[Item], analysis: dict[str, Any]) -> list[dict[str, str]]:
    """The audit, and only the audit -- see the module docstring for the
    exact boundary. Item.detail (env key names, commands, URLs) and
    Item.source (file paths) are deliberately left out."""
    audit = {
        "totals": analysis["totals"],
        "by_kind": analysis["by_kind"],
        "items": [
            {
                "kind": i.kind,
                "name": i.name,
                "tokens": i.tokens if i.kind != "mcp_server" else "unmeasured",
                "always_on_tokens": i.always_on_tokens,
                "on_demand_tokens": i.on_demand_tokens,
            }
            for i in sorted(items, key=lambda i: -i.tokens)
        ],
        "findings": [f["message"] for f in analysis["findings"]],
        "savings_plan": analysis["savings_plan"],
        "note": analysis["note"],
    }
    user = "Here is the contextdiet audit:\n\n```json\n" + json.dumps(audit, indent=2) + "\n```"
    bloated = _bloated_tools(items, analysis)
    if bloated:
        user += "\n\nBloated MCP tool descriptions to rewrite shorter:\n"
        for item in bloated:
            description = item.text[:MAX_DESCRIPTION_CHARS]
            user += f"\n### {item.name} (~{item.tokens} tokens for the full definition)\n{description}\n"
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user},
    ]


def explain_audit(
    items: list[Item],
    analysis: dict[str, Any],
    config: LLMConfig,
    *,
    transport: Transport | None = None,
    timeout: float = 60.0,
) -> str:
    return chat(config, build_messages(items, analysis), transport=transport, timeout=timeout)
