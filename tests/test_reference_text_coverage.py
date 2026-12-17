"""Every gold reference of do-ref-checklist must be in the text the agent reads.

The agent can only copy what `document_to_html` gives it, so a change to PDF extraction
(pypdf, the PDFium fallback, anything upstream) that loses references must fail here, not
show up later as a lower recall that looks like the model's fault.

Whitespace is removed before comparing (the text layer's spacing is known noise), and each
entry is checked in 15-character chunks. An entry fails if fewer than half its chunks are in
the text: a lost entry has almost none, while line numbers, page furniture or column order
only break the chunks they cross. 17.12.2026, 38 papers: no entry under half. (Requiring 98%
of entries complete, with 30-character chunks, failed 19 line-numbered or two-column papers
whose references are all there.)
"""

from __future__ import annotations

import html
import json
import re

import pytest
from mmqc_utils import document_to_html, normalize_reference

from soda_mmqc.config import CHECKLIST_DIR, EXAMPLES_DIR

BENCHMARK = CHECKLIST_DIR / "doc-checklist" / "do-ref-checklist" / "benchmark.json"
CHUNK = 15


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
    pdf = next((folder / "content").glob("*.pdf"), None)
    if pdf is None:  # bioRxiv no-reuse preprints: scored locally, PDF never committed (.gitignore)
        pytest.skip("PDF not redistributable; scored locally only")
    gold = [
        row["reference"]
        for row in json.loads((folder / "checks" / "do-ref-checklist" / "expected_output.json").read_text())[
            "outputs"
        ]
    ]
    text = _squash(html.unescape(re.sub(r"<[^>]+>", " ", document_to_html(pdf))))

    shares = [_found(entry, text) for entry in gold]
    lost = [entry[:80] for entry, share in zip(gold, shares) if share < 0.5]

    assert not lost, f"references missing from the PDF text: {lost}"
