"""exp-12: one session's usage, read the same way for both providers.

The two runtimes report differently:
- Claude's ``input_tokens`` exclude cache reads and writes, its thinking
  tokens are ``output_tokens_details.thinking_tokens`` (inside
  ``output_tokens``), and its cost is the CLI's estimate (``total_cost_usd``).
- OpenAI's ``input_tokens`` include the cached and the cache-written ones
  (each billed at its own rate, not on top of input: the default 30-minute
  write is 1.25x input), ``output_tokens`` include the reasoning tokens,
  and no cost is reported. Cost is computed
  here from the usage at the list prices in ``prices.json``, read on the
  day of the run.

The two costs are different measurements and carry their source.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

PRICES = Path(__file__).with_name("prices.json")
#: The Claude CLI's own background model: in every Claude session's usage.
CLAUDE_BACKGROUND = "claude-haiku-5-5"
_FIELDS = ("input", "cached_input", "cache_write", "output")


def load_prices(path: Path = PRICES) -> Dict[str, Any]:
    prices = json.loads(Path(path).read_text(encoding="utf-8"))
    missing = [] if prices.get("read_on") else ["read_on"]
    for model, entry in sorted((prices.get("models") or {}).items()):
        missing += [f"{model}.{f}" for f in _FIELDS if entry.get(f) is None]
    if missing:
        raise ValueError(f"{path}: fill these from the provider's price page first: "
                         + ", ".join(missing))
    return prices


def matches_pin(model: str, pin: str) -> bool:
    return model == pin or model.startswith(pin + "-")


def price_key(model: str, prices: Mapping[str, Any]) -> Optional[str]:
    keys = [k for k in prices["models"] if matches_pin(model, k)]
    return max(keys, key=len) if keys else None


def openai_cost_usd(model_usage: Mapping[str, Mapping[str, int]],
                    prices: Mapping[str, Any]) -> float:
    total = 0.0
    for model, counts in model_usage.items():
        key = price_key(model, prices)
        if key is None:
            raise ValueError(f"no price for {model!r} in the price table")
        price = prices["models"][key]
        cached = counts.get("cache_read_input_tokens", 0) or 0
        written = counts.get("cache_creation_input_tokens", 0) or 0
        fresh = (counts.get("input_tokens", 0) or 0) - cached - written
        output = counts.get("output_tokens", 0) or 0
        total += (fresh * price["input"] + cached * price["cached_input"]
                  + written * price["cache_write"] + output * price["output"]) / 1_000_000
    return total


def foreign_models(pin: str, provider: str, answering: Sequence[str]) -> List[str]:
    """Answering models other than the pin (a snapshot of the pin counts as
    the pin; the Claude CLI's background model is expected)."""
    expected = {CLAUDE_BACKGROUND} if provider == "claude-sdk" else set()
    return sorted(m for m in answering if not matches_pin(m, pin) and m not in expected)


def session_usage(audit: Mapping[str, Any],
                  prices: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    request = audit.get("request") or {}
    provider = request.get("provider")
    spent = audit.get("usage") or {}
    tokens = spent.get("usage") or {}
    per_model = spent.get("model_usage") or {}
    if provider == "openai":
        input_tokens = tokens.get("input_tokens") or 0
        cost = openai_cost_usd(per_model, prices) if per_model and prices else None
        source = f"API usage x list price ({prices['read_on']})" if prices else "no price table"
        reasoning = tokens.get("reasoning_tokens") or 0
    else:
        input_tokens = sum(tokens.get(k) or 0 for k in
                           ("input_tokens", "cache_creation_input_tokens",
                            "cache_read_input_tokens"))
        cost = spent.get("total_cost_usd")
        source = "CLI estimate"
        # Thinking tokens, inside output_tokens; absent from older CLIs.
        reasoning = (tokens.get("output_tokens_details") or {}).get("thinking_tokens")
    duration = spent.get("duration_ms")
    return {
        "provider": provider,
        "requested_model": request.get("model"),
        "answering_models": sorted(per_model),
        "cost": cost,
        "cost_source": source,
        "input_tokens": input_tokens,
        "cached_input_tokens": tokens.get("cache_read_input_tokens") or 0,
        "output_tokens": tokens.get("output_tokens") or 0,
        "reasoning_tokens": reasoning,
        "turns": spent.get("num_turns"),
        "seconds": duration / 1000 if duration is not None else None,
    }
