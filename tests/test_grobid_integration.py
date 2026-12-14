"""msb-02 through a real GROBID: the production path, PDF to normalised reference strings.

Opt-in (pytest -m integration); skipped unless a GROBID answers at $GROBID_URL
(default http://localhost:8070). Start one with `docker compose up -d grobid`.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request

import pytest
from mmqc_utils import GROBID_PARAMS, grobid_process_pdf, tei_raw_references
from mmqc_utils.references import _grobid_url
from rapidfuzz import fuzz

from soda_mmqc.config import EXAMPLES_DIR

EXAMPLE = EXAMPLES_DIR / "10.1038_s44320-026-00243-4"


@pytest.fixture
def grobid_url() -> str:
    """The GROBID to use; skips the test unless it answers. Runs only when selected."""
    try:
        url = _grobid_url(os.environ.get("GROBID_URL"))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{url}/api/version", timeout=2):
            return url
    except (ValueError, OSError) as exc:
        pytest.skip(f"no usable GROBID: {exc}")


@pytest.mark.integration
def test_msb02_through_grobid(grobid_url):
    pdf = (EXAMPLE / "content" / "s44320-026-00243-4.pdf").read_bytes()
    gold = [
        row["reference"]
        for row in json.loads(
            (EXAMPLE / "checks" / "do-ref-checklist" / "expected_output.json").read_text()
        )["outputs"]
    ]

    tei, record = grobid_process_pdf(pdf, url=grobid_url)
    refs = tei_raw_references(tei)

    assert record["grobid"]["version"] == "0.8.2"
    assert record["parameters"] == GROBID_PARAMS
    assert record["source_sha256"] == hashlib.sha256(pdf).hexdigest()
    matched = sum(
        max(fuzz.ratio(g.lower(), r.lower()) for r in refs) >= 95 for g in gold
    )
    print(f"GROBID: {len(refs)} entries; {matched}/{len(gold)} gold entries matched at >= 0.95")
    assert matched >= 50
