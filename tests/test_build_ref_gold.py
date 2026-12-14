"""Tests for the do-ref-checklist gold builder."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import jsonschema
import pytest

from soda_mmqc.config import CHECKLIST_DIR, GOLD_DIR_ENV
from soda_mmqc.scripts.build_ref_gold import build_gold, normalize_reference, write_gold

SCHEMA = json.loads(
    (CHECKLIST_DIR / "ref-checklist" / "do-ref-checklist" / "schema.json").read_text()
)["format"]["schema"]


def _key(texts, manual_count=None, source="printed"):
    return {
        "id": "fake-01",
        "doi": "10.1234/fake.01",
        "fetched": "2026-11-17T08:47:49+00:00",
        "source": "https://api.crossref.org/works/10.1234/fake.01",
        "manual_count": len(texts) if manual_count is None else manual_count,
        "references": [
            {"key": f"CR{i}", "source": source, "text": t} for i, t in enumerate(texts, 1)
        ],
    }


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("pp 481–509", "pp 481-509"),
        ("“Title” O’Rourke", '"Title" O\'Rourke'),
        ("lit­erature", "literature"),
        ("Smith &amp; Jones", "Smith & Jones"),
        ("ﬁbroblast", "fibroblast"),
        ("  Akira S,\n Maeda   K  ", "Akira S, Maeda K"),
    ],
)
def test_normalize_reference(raw, expected):
    assert normalize_reference(raw) == expected


def test_build_gold_keeps_order_and_matches_schema():
    gold = build_gold(_key(["B ref – 2", "A ref"]))
    assert gold == {"outputs": [{"reference": "B ref - 2"}, {"reference": "A ref"}]}
    jsonschema.validate(gold, SCHEMA)


def test_build_gold_refuses_count_mismatch():
    with pytest.raises(ValueError, match="hand count"):
        build_gold(_key(["A ref"], manual_count=2))


def test_build_gold_refuses_entries_not_printed():
    with pytest.raises(ValueError, match="without printed text"):
        build_gold(_key(["A ref"], source="fields"))


def test_write_gold(tmp_path, monkeypatch):
    monkeypatch.delenv(GOLD_DIR_ENV, raising=False)
    verificite = tmp_path / "VerifiCite"
    keys = verificite / "benchmark" / "answer_keys"
    keys.mkdir(parents=True)
    (keys / "fake-01.json").write_text(json.dumps(_key(["A ref"])))
    subprocess.run(["git", "init", "-q", str(verificite)], check=True)
    subprocess.run(
        ["git", "-C", str(verificite), "-c", "user.name=t", "-c", "user.email=t@t",
         "commit", "-q", "--allow-empty", "-m", "init"],
        check=True,
    )

    gold_path = write_gold(verificite, "fake-01", examples_dir=tmp_path / "examples")

    assert gold_path == (
        tmp_path / "examples" / "10.1234_fake.01" / "checks" / "do-ref-checklist"
        / "expected_output.json"
    )
    assert json.loads(gold_path.read_text()) == {"outputs": [{"reference": "A ref"}]}
    provenance = json.loads((gold_path.parent / "provenance.json").read_text())
    assert provenance["entries"] == 1
    assert len(provenance["verificite_commit"]) == 40
    assert len(provenance["answer_key_sha256"]) == 64
