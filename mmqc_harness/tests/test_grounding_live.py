"""The grounding server against Anthropic's API. Opt-in: from mmqc_harness/,

    MMQC_GROUNDING_LIVE=1 uv run --group test --all-extras --env-file ../.env pytest -q tests/test_grounding_live.py

with `ANTHROPIC_API_KEY` in `.env` (or an `ant auth login` profile). One
question, one search, on the default model (Sonnet 5.5): about $0.07. It
checks what must hold, not the answer's wording.
"""

import asyncio
import os

import pytest

pytest.importorskip("mcp")
pytest.importorskip("anthropic")

if os.environ.get("MMQC_GROUNDING_LIVE") != "1":
    pytest.skip("live Anthropic test: set MMQC_GROUNDING_LIVE=1", allow_module_level=True)

from mmqc_harness.mcp_servers.grounding import DEFAULT_MODEL, AnthropicBackend, Grounding, Settings, headers_for  # noqa: E402

QUESTION = "Do the colorectal cancer cell lines HCT-15 and DLD-1 come from the same patient?"


def test_one_question_one_search_on_the_default_model(tmp_path):
    backend = AnthropicBackend(max_uses=1)
    grounding = Grounding(Settings(backend=backend, record_root=tmp_path))
    out = asyncio.run(grounding.ask(QUESTION, headers_for("live")))
    assert out["model"] == DEFAULT_MODEL and out["tool"] == "web_search_20250305"
    assert out["sources"] and out["queries"]
    cited = [s for s in out["segments"] if s["cited"]]
    assert cited, "the default model runs the web search and cites what it found"
    assert all(c["quote"] for s in cited for c in s["citations"])
