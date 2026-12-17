"""Build do-ref-checklist gold for papers whose Crossref deposit has fields, not printed text.

    python -m soda_mmqc.scripts.build_ref_gold_fields ~/PycharmProjects/VerifiCite plos-01 jbiochem-03 ...

For each deposited record (first author, year, title, volume, first page), find the extracted
entry that is that record, among the agent's and GROBID's predictions for the paper. A match
gives the gold string, so the gold is printed text the scorer can compare. Records nothing
matches go to ``review.csv`` beside the gold, one row each, for a person to fill in with the
printed entry from the PDF; rerunning merges the filled rows. The gold is written only when
every record has a string and the count equals the hand count.

Whether an entry exists is decided by the deposit's fields, so layer S (found, missing,
spurious) is fair to both arms. The strings come from an arm, so exact-text scores on these
papers would flatter it: report exact text on the deposit-printed papers only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from mmqc_utils import normalize_reference
from rapidfuzz import fuzz

from soda_mmqc.config import CACHE_DIR, EVALUATION_DIR, EXAMPLES_DIR, GOLD_DIR_ENV
from soda_mmqc.scripts.build_ref_gold import CHECK

RUNS = EVALUATION_DIR / "doc-checklist" / CHECK
# Arms in order of preference: the agent keeps line-break hyphens and spaces right (M5).
ARMS = {
    "agent": RUNS / "claude-sonnet-5-5-lre-v2" / "pinned" / "rep-00",
    "grobid": RUNS / "grobid" / "grobid-0.8.2" / "rep-00",
}
TITLE_THRESHOLD = 85  # 16.12.2026: accepted matches scored >= 92; nothing changed between 80 and 90
NEAR_EXACT_TITLE = 95
CROSSREF_CACHE = CACHE_DIR / "crossref_works.json"  # DOI -> {title, first_author, year}
REVIEW_FIELDS = ["key", "first_author", "year", "title", "journal", "volume", "first_page", "doi", "note", "printed_entry"]


def fold(text: str) -> str:
    """Normalised, accents stripped, lower case: for matching only, never for the gold."""
    text = unicodedata.normalize("NFKD", normalize_reference(text))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


@dataclass
class Evidence:
    """What one extracted entry shows of one deposited record."""

    author: bool | None  # the first author's surname is near the start; None if the record has no author
    year: bool | None  # the year is there as a number; None if the record has no year
    title: float | None  # best partial match of the title, 0-100; None if the record has no title
    volume_page: bool | None  # both volume and first page appear; None if the record has neither


def evidence(record: dict, entry: str) -> Evidence:
    e = fold(entry)
    surname = fold(record["first_author"]).split(",")[0].strip()
    numbers = set(re.findall(r"\d+", e))
    vp = [x for x in (record["volume"], record["first_page"]) if x]
    return Evidence(
        author=(surname in e[:150]) if surname else None,
        year=(record["year"] in numbers or bool(re.search(rf"\b{record['year']}[a-z]?\b", e))) if record["year"] else None,
        title=fuzz.partial_ratio(fold(record["title"]), e) if record["title"] else None,
        volume_page=all(x in numbers for x in vp) if vp else None,
    )


def accepts(ev: Evidence) -> bool:
    """Whether the evidence is enough to say this entry is that record: author and title.

    The year is not required: 65 of 68 matches whose year is missing from the entry were one
    year off (online against print year), the same paper. Records without a title or an author
    are never accepted; they have no other fields either, and go to review.
    """
    if ev.title is None:
        return False
    # A near-identical title alone is enough: 21 entries had it but a surname spelled otherwise (Al Bkhetan).
    return ev.title >= NEAR_EXACT_TITLE or (bool(ev.author) and ev.title >= TITLE_THRESHOLD)


def strength(ev: Evidence) -> float:
    """Orders competing matches: the title counts most, then the other fields."""
    return (ev.title or 0) + 10 * sum(bool(x) for x in (ev.author, ev.year, ev.volume_page))


def match(records: list[dict], entries: list[str]) -> dict[str, str]:
    """Record key to entry, each entry used once, strongest matches first."""
    pairs = []
    for r in records:
        for i, entry in enumerate(entries):
            ev = evidence(r, entry)
            if accepts(ev):
                pairs.append((strength(ev), r["key"], i))
    taken, used, out = set(), set(), {}
    for _, key, i in sorted(pairs, reverse=True):
        if key not in taken and i not in used:
            taken.add(key)
            used.add(i)
            out[key] = entries[i]
    return out


def crossref_fields(doi: str) -> dict:
    """Title, first author and year of a DOI's Crossref record; cached; {} if not found.

    Public metadata, looked up for deposits that give only a DOI. Only the DOI is sent.
    """
    cache = json.loads(CROSSREF_CACHE.read_text()) if CROSSREF_CACHE.is_file() else {}
    if doi not in cache:
        url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/")
        request = urllib.request.Request(url, headers={"User-Agent": "mmqc-gold-builder"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                work = json.loads(response.read(2_000_000))["message"]
            author = (work.get("author") or [{}])[0]
            parts = (work.get("published") or work.get("issued") or {}).get("date-parts") or [[None]]
            cache[doi] = {
                "title": " ".join(work.get("title") or []),
                "first_author": author.get("family") or author.get("name") or "",
                "year": str(parts[0][0] or ""),
            }
        except Exception:  # not found, or not Crossref's: the record goes to review
            cache[doi] = {}
        CROSSREF_CACHE.parent.mkdir(parents=True, exist_ok=True)
        CROSSREF_CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
    return cache[doi]


def _with_looked_up_fields(record: dict) -> dict:
    """The record, with title and author from Crossref when the deposit gives only a DOI."""
    if record["title"] and record["first_author"] or not record["doi"]:
        return record
    looked_up = {k: v for k, v in crossref_fields(record["doi"]).items() if v and not record.get(k)}
    return {**record, **looked_up, "_looked_up": bool(looked_up)}


def _note(record: dict) -> str:
    if record.get("title") and record.get("first_author"):
        return "deposit title not found in the extracted entries (a different version of the work?)"
    if record["doi"]:
        return "DOI only; Crossref lookup gave no title or author"
    return "no fields deposited"


def _predictions(arm_leaf: Path, example: str) -> list[str]:
    path = arm_leaf / example / "prediction.json"
    return [row["reference"] for row in json.loads(path.read_text())["outputs"]] if path.is_file() else []


def build(answer_key: dict, example: str, review_path: Path) -> tuple[dict | None, dict, list[dict]]:
    """Gold (or None while records remain unmatched), provenance counts, and the rows to review."""
    reviewed = {}
    if review_path.is_file():
        with review_path.open(newline="") as fh:
            reviewed = {row["key"]: row["printed_entry"].strip() for row in csv.DictReader(fh) if row["printed_entry"].strip()}
    # A record deposited with its printed text needs no matching: that is the publisher's own string.
    found: dict[str, tuple[str, str]] = {
        r["key"]: (r["text"], "deposit") for r in answer_key["references"] if r["text"] and r["key"] not in reviewed
    }
    records = {r["key"]: _with_looked_up_fields(r) for r in answer_key["references"] if r["key"] not in found}
    for arm, leaf in ARMS.items():
        remaining = [r for k, r in records.items() if k not in found and k not in reviewed]
        for key, entry in match(remaining, _predictions(leaf, example)).items():
            found[key] = (entry, f"{arm}, fields from Crossref" if records[key].get("_looked_up") else arm)
    rows, outputs, provenance = [], [], {"hand": 0}
    for r in answer_key["references"]:
        if r["key"] in reviewed:
            outputs.append(normalize_reference(reviewed[r["key"]]))
            provenance["hand"] += 1
        elif r["key"] in found:
            entry, arm = found[r["key"]]
            outputs.append(normalize_reference(entry))
            label = "deposit-printed" if arm == "deposit" else f"fields-validated:{arm}"
            provenance[label] = provenance.get(label, 0) + 1
        else:
            record = records.get(r["key"], r)
            rows.append({**{f: record.get(f, "") for f in REVIEW_FIELDS}, "note": _note(record)})
    complete = not rows and len(outputs) == answer_key["manual_count"]
    return ({"outputs": [{"reference": o} for o in outputs]} if complete else None), provenance, rows


def run(verificite: Path, paper_id: str, examples_dir: Path = EXAMPLES_DIR) -> str:
    if os.environ.get(GOLD_DIR_ENV):
        raise RuntimeError(f"The gold is pinned ({GOLD_DIR_ENV}); unset it to build gold.")
    key_path = verificite / "benchmark" / "answer_keys" / f"{paper_id}.json"
    key_bytes = key_path.read_bytes()
    key = json.loads(key_bytes)
    example = key["doi"].replace("/", "_")
    out_dir = examples_dir / example / "checks" / CHECK
    out_dir.mkdir(parents=True, exist_ok=True)
    review_path = out_dir / "review.csv"
    gold, provenance, rows = build(key, example, review_path)
    if rows:
        existing = []
        if review_path.is_file():
            with review_path.open(newline="") as fh:
                existing = [row for row in csv.DictReader(fh) if row["printed_entry"].strip()]
        with review_path.open("w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=REVIEW_FIELDS)
            writer.writeheader()
            writer.writerows(existing + [dict(row, printed_entry="") for row in rows])
    if gold is None:
        return f"{paper_id}: {len(rows)} to review ({provenance})"
    (out_dir / "expected_output.json").write_text(json.dumps(gold, indent=2, ensure_ascii=False) + "\n")
    (out_dir / "provenance.json").write_text(
        json.dumps(
            {
                "source": "VerifiCite benchmark/answer_keys, matched by fields to extracted entries",
                "verificite_id": paper_id,
                "answer_key_sha256": hashlib.sha256(key_bytes).hexdigest(),
                "doi": key["doi"],
                "deposit_url": key["source"],
                "deposit_fetched": key["fetched"],
                "entries": key["manual_count"],
                "strings": provenance,
                "exact_text_comparable": False,
            },
            indent=2,
        )
        + "\n"
    )
    return f"{paper_id}: gold written ({provenance})"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("verificite", type=Path, help="VerifiCite checkout")
    parser.add_argument("ids", nargs="+", help="VerifiCite paper ids, e.g. plos-01")
    args = parser.parse_args()
    for paper_id in args.ids:
        print(run(args.verificite.expanduser(), paper_id))


if __name__ == "__main__":
    main()
