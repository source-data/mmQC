"""Record real Messages API responses for the grounding server's tests.

Asks each question in `QUESTIONS` through `AnthropicBackend` (the default
model, Haiku 5.5) and writes the responses, stripped of what only Anthropic
can read, to `recorded/<name>.json`. Public questions only. Not to run
before gate 1A (Thomas reviews the inner model's prompt first). About $0.05.
From mmqc_harness/:

    uv run --all-extras --env-file ../.env python tests/fixtures/grounding/record_fixtures.py
"""

import asyncio
import json
from pathlib import Path

from mmqc_harness.mcp_servers.grounding import AnthropicBackend

HERE = Path(__file__).parent
QUESTIONS = {
    "hct15": "Do the colorectal cancer cell lines HCT-15 and DLD-1 come from the same patient?",
    "ribosome": "In what state are the ribosomes in spores of the microsporidian Spraguea lophii?",
    "iptm": "What ipTM thresholds does AlphaFold 3 give for a confident or a failed interface prediction?",
}


async def main() -> None:
    backend = AnthropicBackend()
    out = HERE / "recorded"
    out.mkdir(exist_ok=True)
    for name, question in QUESTIONS.items():
        answer = await backend.ask(question, [])
        (out / f"{name}.json").write_text(json.dumps(
            {"question": question, "settings": backend.settings(), "responses": answer.responses},
            indent=1, ensure_ascii=False), encoding="utf-8")
        print(name, len(answer.segments), "segments,", len(answer.sources), "sources")


if __name__ == "__main__":
    asyncio.run(main())
