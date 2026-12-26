#!/usr/bin/env python3
"""eval_model: a model command for `evals.py ci` that calls the Anthropic Messages API (docs/evals.md).

Reads the prompt on stdin and prints one JSON object, as `claude -p --output-format json` does:
`result` (the reply text), `usage` (input and output tokens) and `total_cost_usd`, priced from
BRAINRC_EVAL_USD_PER_MTOK ("<input>,<output>" dollars per million tokens).

Environment (all required, none has a default):
  ANTHROPIC_API_KEY            the API key
  BRAINRC_EVAL_MODEL           the model id
  BRAINRC_EVAL_USD_PER_MTOK    prices, for example "3,15"
Optional: BRAINRC_EVAL_MAX_OUTPUT_TOKENS (default 256), which `evals.py ci` sets.

Stdlib only. It lives under .github/ because it is CI-only: nothing brainrc ships opens a network
connection (tests/test_project_files.py).
"""

from __future__ import annotations

import json
import math
import os
import sys
import urllib.error
import urllib.request

API = "https://api.anthropic.com/v1/messages"
VERSION = "2023-06-01"
TIMEOUT = 300


def prices(text: str) -> tuple[float, float]:
    """`"3,15"` -> (3.0, 15.0) dollars per million input and output tokens, both finite and above
    zero (a zero price would report every call as free)."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 2:
        raise ValueError(f"BRAINRC_EVAL_USD_PER_MTOK must be '<input>,<output>', got {text!r}")
    usd_in, usd_out = float(parts[0]), float(parts[1])
    if not all(math.isfinite(v) and v > 0 for v in (usd_in, usd_out)):
        raise ValueError("BRAINRC_EVAL_USD_PER_MTOK prices must be finite and above zero")
    return usd_in, usd_out


def cost(usage: dict, price: tuple[float, float]) -> float:
    tokens_in = sum(
        usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    return (tokens_in * price[0] + (usage.get("output_tokens") or 0) * price[1]) / 1_000_000


def request(prompt: str, model: str, key: str, max_tokens: int) -> urllib.request.Request:
    body = json.dumps(
        {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]}
    ).encode()
    return urllib.request.Request(
        API,
        data=body,
        method="POST",
        headers={"x-api-key": key, "anthropic-version": VERSION, "content-type": "application/json"},
    )


def main() -> int:
    env = os.environ
    missing = [
        k
        for k in ("ANTHROPIC_API_KEY", "BRAINRC_EVAL_MODEL", "BRAINRC_EVAL_USD_PER_MTOK")
        if not env.get(k, "").strip()
    ]
    if missing:
        print(f"eval_model: set {', '.join(missing)}", file=sys.stderr)
        return 2
    try:
        price = prices(env["BRAINRC_EVAL_USD_PER_MTOK"])
        max_tokens = int(env.get("BRAINRC_EVAL_MAX_OUTPUT_TOKENS") or 256)
    except ValueError as e:
        print(f"eval_model: {e}", file=sys.stderr)
        return 2
    req = request(sys.stdin.read(), env["BRAINRC_EVAL_MODEL"].strip(), env["ANTHROPIC_API_KEY"].strip(), max_tokens)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        print(f"eval_model: HTTP {e.code}: {e.read().decode(errors='replace')[:500]}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        print(f"eval_model: {e}", file=sys.stderr)
        return 1
    text = "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")
    usage = data.get("usage") or {}
    print(json.dumps({"result": text, "usage": usage, "total_cost_usd": round(cost(usage, price), 6)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
