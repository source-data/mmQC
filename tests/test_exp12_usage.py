"""exp-12: one session's usage, read the same way for both providers."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "experiments" / "exp-12-providers" / "usage.py"
_spec = importlib.util.spec_from_file_location("exp12_usage", _PATH)
usage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(usage)

PRICES = {"read_on": "2026-12-04", "unit": "USD per 1M tokens", "models": {
    "gpt-6.1-sol": {"input": 10.0, "cached_input": 1.0, "cache_write": 12.5, "output": 40.0},
    "gpt-6-luna": {"input": 1.0, "cached_input": 0.1, "cache_write": 1.25, "output": 4.0},
}}


def test_a_snapshot_matches_its_pin_and_a_sibling_does_not():
    assert usage.matches_pin("gpt-6.1-sol-2026-11-20", "gpt-6.1-sol")
    assert usage.matches_pin("gpt-6.1-sol", "gpt-6.1-sol")
    assert not usage.matches_pin("gpt-6.1-sol", "gpt-6")
    assert not usage.matches_pin("gpt-6.1-solar", "gpt-6.1-sol")


def test_openai_cost_counts_cached_input_once_and_reasoning_inside_output():
    model_usage = {"gpt-6.1-sol-2026-11-20": {
        "input_tokens": 1_000_000, "cache_read_input_tokens": 400_000,
        "output_tokens": 100_000, "reasoning_tokens": 60_000}}
    # 600k fresh x $10 + 400k cached x $1 + 100k output x $40
    assert usage.openai_cost_usd(model_usage, PRICES) == pytest.approx(6.0 + 0.4 + 4.0)


def test_openai_cache_writes_are_billed_at_the_write_rate_instead_of_input():
    model_usage = {"gpt-6.1-sol": {
        "input_tokens": 1_000_000, "cache_read_input_tokens": 400_000,
        "cache_creation_input_tokens": 100_000, "output_tokens": 0}}
    # 500k fresh x $10 + 400k cached x $1 + 100k written x $12.5
    assert usage.openai_cost_usd(model_usage, PRICES) == pytest.approx(5.0 + 0.4 + 1.25)


def test_a_model_with_no_price_is_an_error():
    with pytest.raises(ValueError, match="gpt-6.1-terra"):
        usage.openai_cost_usd({"gpt-6.1-terra-2026": {"input_tokens": 1}}, PRICES)


def test_an_unfilled_price_table_is_refused(tmp_path):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"read_on": None, "models": {
        "gpt-6.1-sol": {"input": None, "cached_input": 1.0, "cache_write": 12.5,
                        "output": 40.0}}}))
    with pytest.raises(ValueError, match=r"read_on.*gpt-6.1-sol\.input"):
        usage.load_prices(path)


def test_input_tokens_are_totalled_by_each_provider_s_own_convention():
    claude = {"request": {"provider": "claude-sdk", "model": "claude-sonnet-5-5"},
              "usage": {"total_cost_usd": 0.5, "num_turns": 20, "duration_ms": 90_000,
                        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 200,
                                  "cache_read_input_tokens": 3000, "output_tokens": 50},
                        "model_usage": {"claude-sonnet-5-5": {}, "claude-haiku-5-5": {}}}}
    openai = {"request": {"provider": "openai", "model": "gpt-6-luna"},
              "usage": {"num_turns": 18, "duration_ms": 60_000,
                        "usage": {"input_tokens": 3000, "cache_read_input_tokens": 2000,
                                  "cache_creation_input_tokens": 0, "output_tokens": 500,
                                  "reasoning_tokens": 300},
                        "model_usage": {"gpt-6-luna-2026": {"input_tokens": 3000,
                                        "cache_read_input_tokens": 2000, "output_tokens": 500}}}}
    c = usage.session_usage(claude)
    o = usage.session_usage(openai, PRICES)
    assert c["input_tokens"] == 3210 and c["cost"] == 0.5 and c["cost_source"] == "CLI estimate"
    assert c["reasoning_tokens"] is None, "no output_tokens_details, no thinking count"
    assert o["input_tokens"] == 3000, "OpenAI's input_tokens already include cached ones"
    assert o["cached_input_tokens"] == 2000 and o["reasoning_tokens"] == 300
    assert o["cost"] == pytest.approx((1000 * 1.0 + 2000 * 0.1 + 500 * 4.0) / 1e6)
    assert o["cost_source"] == "API usage x list price (2026-12-04)"
    assert (o["turns"], o["seconds"]) == (18, 60.0)


def test_claude_thinking_tokens_are_read_when_the_cli_reports_them():
    claude = {"request": {"provider": "claude-sdk", "model": "claude-opus-5-5"},
              "usage": {"usage": {"output_tokens": 9468,
                                  "output_tokens_details": {"thinking_tokens": 412}}}}
    assert usage.session_usage(claude)["reasoning_tokens"] == 412


def test_foreign_models_ignore_snapshots_and_the_claude_background_model():
    assert usage.foreign_models("gpt-6-luna", "openai", ["gpt-6-luna-2026"]) == []
    assert usage.foreign_models("claude-opus-5-5", "claude-sdk",
                                ["claude-opus-5-5", "claude-haiku-5-5"]) == []
    assert usage.foreign_models("claude-opus-5-5", "claude-sdk",
                                ["claude-opus-5-5", "claude-sonnet-5-5"]) == ["claude-sonnet-5-5"]
    assert usage.foreign_models("gpt-6.1-sol", "openai", ["gpt-6.1-terra-2026"]) == ["gpt-6.1-terra-2026"]


def test_openai_effort_is_what_the_api_reported_applying():
    audit = {"request": {"provider": "openai", "model": "gpt-6.1-sol", "reasoning_effort": None},
             "usage": {"reasoning_effort": ["medium"]}}
    assert usage.session_effort(audit) == {
        "requested_effort": None, "effort": "medium", "effort_source": "reported by the API"}
    audit["usage"]["reasoning_effort"] = []
    assert usage.session_effort(audit)["effort"] is None


def test_claude_effort_is_the_documented_default_only_when_nothing_overrides_it():
    request = {"provider": "claude-sdk", "model": "claude-opus-5-5", "reasoning_effort": None,
               "effort_overrides": {}}
    assert usage.session_effort({"request": request}) == {
        "requested_effort": None, "effort": "medium",
        "effort_source": "model default, documented (2026-12-08)"}

    request["effort_overrides"] = {"env:CLAUDE_CODE_EFFORT_LEVEL": "low"}
    found = usage.session_effort({"request": request})
    assert found["effort"] is None and found["effort_source"].startswith("overridden")

    request.update(reasoning_effort="high", effort_overrides={"option:effort": "high"})
    assert usage.session_effort({"request": request})["effort"] == "high"


def test_an_audit_from_before_effort_was_recorded_says_so():
    found = usage.session_effort({"request": {"provider": "openai", "model": "gpt-6-luna"}})
    assert found == {"requested_effort": None, "effort": None, "effort_source": "not recorded"}
