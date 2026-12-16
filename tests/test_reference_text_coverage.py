"""Every gold reference of do-ref-checklist must be in the text the agent reads.

The agent can only copy what `document_to_html` gives it, so a change to PDF extraction
(pypdf, the PDFium fallback, anything upstream) that loses references must fail here, not
show up later as a lower recall that looks like the model's fault.

Whitespace is removed before comparing (the text layer's spacing is known noise), and each
entry is checked in 30-character chunks. 15.12.2026, 10 papers: 898 of 900 entries complete,
2 with one chunk different (column order at a page break), none lost.
"""

from __future__ import annotations

import html
import json
import re

import pytest
from mmqc_utils import document_to_html, normalize_reference

from soda_mmqc.config import CHECKLIST_DIR, EXAMPLES_DIR

BENCHMARK = CHECKLIST_DIR / "doc-checklist" / "do-ref-checklist" / "benchmark.json"
CHUNK = 30


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", normalize_reference(text)).lower()


def _found(entry: str, text: str) -> float:
    """Share of the entry's chunks present in the text."""
    s = _squash(entry)
    chunks = [s[i : i + CHUNK] for i in range(0, max(1, len(s) - CHUNK + 1), CHUNK)]
    return sum(c in text for c in chunks) / len(chunks)


@pytest.mark.parametrize("example", json.loads(BENCHMARK.read_text())["examples"])
def test_every_gold_reference_is_in_the_pdf_text(example):
    folder = EXAMPLES_DIR / example
    pdf = next((folder / "content").glob("*.pdf"))
    gold = [
        row["reference"]
        for row in json.loads((folder / "checks" / "do-ref-checklist" / "expected_output.json").read_text())[
            "outputs"
        ]
    ]
    text = _squash(html.unescape(re.sub(r"<[^>]+>", " ", document_to_html(pdf))))

    shares = [_found(entry, text) for entry in gold]
    lost = [entry[:80] for entry, share in zip(gold, shares) if share < 0.5]
    complete = sum(share == 1 for share in shares)

    assert not lost, f"references missing from the PDF text: {lost}"
    assert complete >= 0.98 * len(gold), f"only {complete} of {len(gold)} references complete"
