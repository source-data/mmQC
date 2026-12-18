"""Build resolve-reference gold (M8, set A) from the extraction gold and the frozen Crossref records.

    python -m soda_mmqc.scripts.build_resolve_reference_gold ~/PycharmProjects/VerifiCite

For each benchmark paper, row i of the do-ref-checklist gold is entry i of the publisher's deposit
(both builders keep the deposit's order). A row whose deposit gives a DOI gets the frozen record's
fields (``checks/resolve-reference/crossref_records.json``); a row without a DOI keeps only its
``reference`` and ``publication_status``, the other fields null (unscored: ``skip_when_gold_null``).

``publication_status`` is not in any deposit: it is labelled by rule (a preprint record, else
``published``; entries without a DOI by keywords in the printed text) and every row a keyword rule
labelled is listed in ``publication_status_review.csv`` beside the gold, for a person to check.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

from soda_mmqc.config import CHECKLIST_DIR, EXAMPLES_DIR

CHECK = "resolve-reference"
BENCHMARK = CHECKLIST_DIR / "doc-checklist" / CHECK / "benchmark.json"
# First match wins. Applied to the printed text of entries without a DOI.
STATUS_RULES = (
    ("in_press", re.compile(r"\bin press\b", re.I)),
    ("submitted", re.compile(r"\bsubmitted\b", re.I)),
    ("in_preparation", re.compile(r"\bin prep(aration)?\b", re.I)),
    ("personal_communication", re.compile(r"\bpers(onal|\.)\s*comm", re.I)),
    ("unpublished", re.compile(r"\bunpublished\b", re.I)),
    ("preprint", re.compile(r"\b(biorxiv|medrxiv|arxiv|research square|preprint)\b", re.I)),
)


def _first(value):
    return value[0] if isinstance(value, list) and value else (value or None)


def gold_row(reference: str, doi: str | None, frozen: dict | None) -> tuple[dict, str | None]:
    """The gold row, and the keyword rule that set publication_status (None if not a keyword)."""
    row = {
        "reference": reference,
        "publication_status": "published",
        "present_in_crossref": None,
        "registration_agency": None,
        "DOI": None,
        "title": None,
        "author": None,
        "container-title": None,
        "issued": None,
        "volume": None,
        "issue": None,
        "page": None,
        "type": None,
    }
    if doi and frozen is not None:
        record = frozen.get("record")
        row["present_in_crossref"] = record is not None
        row["registration_agency"] = frozen.get("registration_agency")
        row["DOI"] = doi
        if record:
            parts = (record.get("issued") or {}).get("date-parts") or [[None]]
            row.update(
                {
                    "title": _first(record.get("title")),
                    "author": [
                        {"family": a.get("family") or a.get("name"), "given": a.get("given")}
                        for a in record.get("author") or []
                    ]
                    or None,
                    "container-title": _first(record.get("container-title")),
                    "issued": parts[0][0],
                    "volume": record.get("volume"),
                    "issue": record.get("issue"),
                    "page": record.get("page"),
                    "type": record.get("type"),
                }
            )
            if record.get("type") == "posted-content":
                row["publication_status"] = "preprint"
        return row, None
    for status, pattern in STATUS_RULES:
        if pattern.search(reference):
            row["publication_status"] = status
            return row, status
    return row, None


def build(verificite: Path, example: str, paper_id: str, examples_dir: Path = EXAMPLES_DIR) -> str:
    folder = examples_dir / example / "checks"
    references = [r["reference"] for r in json.loads((folder / "do-ref-checklist" / "expected_output.json").read_text())["outputs"]]
    deposit = json.loads((verificite / "benchmark" / "answer_keys" / f"{paper_id}.json").read_text())["references"]
    if len(references) != len(deposit):
        raise ValueError(f"{paper_id}: {len(references)} gold entries, {len(deposit)} deposited")
    frozen = json.loads((folder / CHECK / "crossref_records.json").read_text())["records"]
    rows, review = [], []
    for i, (reference, entry) in enumerate(zip(references, deposit)):
        doi = (entry.get("doi") or "").strip().lower() or None
        row, rule = gold_row(reference, doi, frozen.get(doi) if doi else None)
        rows.append(row)
        if rule:
            review.append({"row": i, "publication_status": rule, "reference": reference})
    (folder / CHECK / "expected_output.json").write_text(json.dumps({"outputs": rows}, indent=1, ensure_ascii=False) + "\n")
    review_path = folder / CHECK / "publication_status_review.csv"
    if review:
        with review_path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["row", "publication_status", "reference"])
            writer.writeheader()
            writer.writerows(review)
    elif review_path.exists():
        review_path.unlink()
    with_doi = sum(r["DOI"] is not None for r in rows)
    return f"{paper_id}: {len(rows)} rows, {with_doi} with a DOI, {len(review)} publication_status by keyword"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("verificite", type=Path, help="VerifiCite checkout")
    args = parser.parse_args()
    verificite = args.verificite.expanduser()
    with (verificite / "benchmark" / "manifest.csv").open(newline="") as fh:
        ids = {row["doi"].replace("/", "_"): row["id"] for row in csv.DictReader(fh)}
    for example in json.loads(BENCHMARK.read_text())["examples"]:
        print(build(verificite, example, ids[example]), flush=True)


if __name__ == "__main__":
    main()
