"""Build do-ref-checklist gold from VerifiCite's answer keys.

    python -m soda_mmqc.scripts.build_ref_gold ~/PycharmProjects/VerifiCite msb-02

Reads ``benchmark/answer_keys/<id>.json``, keeps each entry's printed text in
order, normalises it, and writes
``<EXAMPLES_DIR>/<DOI with / as _>/checks/do-ref-checklist/expected_output.json``
with ``provenance.json`` beside it.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import subprocess
import unicodedata
from pathlib import Path

from soda_mmqc.config import EXAMPLES_DIR, GOLD_DIR_ENV

CHECK = "do-ref-checklist"

# Port of VerifiCite's src/references.py normalize() at f55698d.
# ponytail: lives here until M2 moves it to mmqc_utils as normalize_reference().
_TRANSLATE = str.maketrans(
    {
        **dict.fromkeys("‐‑‒–—―−﹘﹣－", "-"),
        **dict.fromkeys("’‘‚‛´`ʼʹ′＇", "'"),
        **dict.fromkeys("“”„‟«»″", '"'),
        "­": None,  # soft hyphen
    }
)


def normalize_reference(text: str) -> str:
    """One spelling for dashes, quotes, ligatures and whitespace."""
    # Entities first, and quotes before NFKC (which turns ´ into space + accent).
    text = html.unescape(text or "").translate(_TRANSLATE)
    return " ".join(unicodedata.normalize("NFKC", text).split())


def build_gold(answer_key: dict) -> dict:
    """``{"outputs": [{"reference": ...}]}`` from one answer key, in printed order."""
    refs = answer_key["references"]
    not_printed = [r["key"] for r in refs if r["source"] != "printed" or not r["text"]]
    if not_printed:
        raise ValueError(f"{answer_key['id']}: entries without printed text: {not_printed}")
    if len(refs) != answer_key["manual_count"]:
        raise ValueError(
            f"{answer_key['id']}: {len(refs)} entries, hand count {answer_key['manual_count']}"
        )
    return {"outputs": [{"reference": normalize_reference(r["text"])} for r in refs]}


def write_gold(verificite: Path, paper_id: str, examples_dir: Path = EXAMPLES_DIR) -> Path:
    if os.environ.get(GOLD_DIR_ENV):
        raise RuntimeError(f"The gold is pinned ({GOLD_DIR_ENV}); unset it to build gold.")
    key_path = verificite / "benchmark" / "answer_keys" / f"{paper_id}.json"
    key_bytes = key_path.read_bytes()
    key = json.loads(key_bytes)
    commit = subprocess.run(
        ["git", "-C", str(verificite), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True, timeout=30,
    ).stdout.strip()
    out_dir = examples_dir / key["doi"].replace("/", "_") / "checks" / CHECK
    out_dir.mkdir(parents=True, exist_ok=True)
    gold_path = out_dir / "expected_output.json"
    gold_path.write_text(json.dumps(build_gold(key), indent=2, ensure_ascii=False) + "\n")
    provenance = {
        "source": "VerifiCite benchmark/answer_keys",
        "verificite_id": paper_id,
        "verificite_commit": commit,
        "answer_key_sha256": hashlib.sha256(key_bytes).hexdigest(),
        "doi": key["doi"],
        "deposit_url": key["source"],
        "deposit_fetched": key["fetched"],
        "entries": key["manual_count"],
    }
    (out_dir / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    return gold_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("verificite", type=Path, help="VerifiCite checkout")
    parser.add_argument("ids", nargs="+", help="VerifiCite paper ids, e.g. msb-02")
    args = parser.parse_args()
    for paper_id in args.ids:
        print(write_gold(args.verificite.expanduser(), paper_id))


if __name__ == "__main__":
    main()
