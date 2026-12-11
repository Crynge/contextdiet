"""Deliberately simple, documented token estimation.

No tokenizer ships in the Python standard library, and every model family
tokenizes differently, so contextdiet does not pretend to count exact
billing tokens. It estimates:

    tokens ~= ceil(weighted_characters / 4)

where ASCII characters weigh 1 and non-ASCII characters weigh 2 (most
BPE tokenizers spend more tokens per character outside plain English
ASCII). Four characters per token is the long-standing rule of thumb for
English prose and JSON-ish text.

Error bars, honestly: expect roughly +/-15-25% on English prose and
JSON schemas, worse on dense code, base64, minified text, or scripts
that tokenize very differently. That is fine for this tool's job --
ranking what is big, finding duplicates, and gating growth in CI --
because the same ruler is applied to everything and over time.
It is not fine for billing. If you need exact counts for one model,
run that vendor's tokenizer on the same files.
"""
from __future__ import annotations

import math


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    weighted = sum(1 if ord(ch) < 128 else 2 for ch in text)
    return max(1, math.ceil(weighted / 4))
