"""The GROBID arm of do-ref-checklist, on msb-02, with a recorded TEI and no server."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from mmqc_utils import tei_raw_references

from soda_mmqc.core.scoring import score_check
from soda_mmqc.scripts import grobid_arm

EXAMPLE = "10.1038_s44320-026-00243-4"
TEI = (
    Path(__file__).parents[1] / "mmqc_utils" / "tests" / "fixtures" / "msb-02.listbibl.tei.xml"
).read_bytes()


def _fake_grobid(version):
    def fake(pdf, *, url=None):
        return TEI, {"grobid": {"version": version}, "source_sha256": "x"}
    return fake


def test_grobid_arm_writes_a_scorable_leaf(tmp_path, monkeypatch):
    monkeypatch.setattr(grobid_arm, "grobid_process_pdf", _fake_grobid("0.8.2"))

    path = grobid_arm.run_example(EXAMPLE, tmp_path)

    leaf = tmp_path / "grobid-0.8.2" / "rep-00"
    assert path == leaf / EXAMPLE / "prediction.json"
    rows = json.loads(path.read_text())["outputs"]
    assert [r["reference"] for r in rows] == tei_raw_references(TEI)
    assert (path.parent / "intermediates" / "grobid.tei.xml").read_bytes() == TEI
    assert json.loads((path.parent / "intermediates" / "grobid.json").read_text())[
        "grobid"]["version"] == "0.8.2"

    scored = score_check("doc-checklist", "do-ref-checklist", leaf, save=False)
    assert [r["metadata"]["doc_id"] for r in scored["flat"]] == [EXAMPLE]


def test_other_grobid_version_warns_and_gets_its_own_leaf(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(grobid_arm, "grobid_process_pdf", _fake_grobid("0.9.0"))

    with caplog.at_level(logging.WARNING, logger=grobid_arm.__name__):
        path = grobid_arm.run_example(EXAMPLE, tmp_path)

    assert path == tmp_path / "grobid-0.9.0" / "rep-00" / EXAMPLE / "prediction.json"
    assert "not the pinned 0.8.2" in caplog.text


@pytest.mark.parametrize("version", ["0.8.2/../../x", "0.8.2+merge"])
def test_unsafe_grobid_version_is_refused(tmp_path, monkeypatch, version):
    monkeypatch.setattr(grobid_arm, "grobid_process_pdf", _fake_grobid(version))
    with pytest.raises(RuntimeError, match="plain version"):
        grobid_arm.run_example(EXAMPLE, tmp_path / "root")
    assert not any(tmp_path.rglob("prediction.json"))


def test_merge_fragments_gets_its_own_arm(tmp_path, monkeypatch):
    monkeypatch.setattr(grobid_arm, "grobid_process_pdf", _fake_grobid("0.8.2"))

    path = grobid_arm.run_example(EXAMPLE, tmp_path, merge_fragments=True)

    assert path == tmp_path / "grobid-0.8.2+merge" / "rep-00" / EXAMPLE / "prediction.json"
    rows = json.loads(path.read_text())["outputs"]
    assert len(rows) == len(tei_raw_references(TEI)) - 1
