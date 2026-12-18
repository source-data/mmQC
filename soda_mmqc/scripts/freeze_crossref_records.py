"""Freeze the Crossref records of the works cited by each benchmark paper (M8, gold set A).

    python -m soda_mmqc.scripts.freeze_crossref_records ~/PycharmProjects/VerifiCite

For each do-ref-checklist benchmark paper, take the DOIs of the cited works from the publisher's
Crossref deposit (VerifiCite's answer key: never from model output), fetch each record once from
``api.crossref.org/works/{doi}`` and write them to
``<example>/checks/resolve-reference/crossref_records.json``: per DOI the HTTP status, the URL, the
fetch time, the sha256 of the raw answer, the record trimmed to the fields M8 uses, and the DOI's
registration agency from doi.org (Crossref, DataCite, ... or None if registered nowhere). DOIs are
case-insensitive and kept in lower case. Crossref records change; the gold must not, so a DOI
already frozen is not fetched again.

Only DOIs are sent; no contact details. Paper ids come from VerifiCite's manifest.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from soda_mmqc.config import CHECKLIST_DIR, EXAMPLES_DIR

CHECK = "resolve-reference"
BENCHMARK = CHECKLIST_DIR / "doc-checklist" / "do-ref-checklist" / "benchmark.json"
DOI = re.compile(r"^10\.\d{4,9}/\S+$")
HOST = "https://api.crossref.org/works/"
RA_HOST = "https://doi.org/ra/"
RA_BATCH = 50
MAX_BYTES = 5_000_000
PAUSE = 0.25  # seconds between requests: gentle on the public pool
# What M8 uses: the schema's fields, plus relations for preprint-has-publication.
KEEP = ("DOI", "title", "author", "container-title", "issued", "volume", "issue", "page", "type", "relation")


# Only the relations M8 uses: others carry dataset links, some with reviewer access tokens.
RELATIONS = ("is-preprint-of", "has-preprint")
# A DOI with a comma or a dot segment is not sent to doi.org's batch lookup.
UNSAFE_FOR_BATCH = re.compile(r",|(^|/)\.\.?(/|$)")


def trim(message: dict) -> dict:
    record = {k: message[k] for k in KEEP if k in message}
    if "relation" in record:
        record["relation"] = {k: v for k, v in record["relation"].items() if k in RELATIONS}
    if "author" in record:
        record["author"] = [{k: a[k] for k in ("family", "given", "name") if k in a} for a in record["author"]]
    return record


def fetch(doi: str, attempts: int = 4) -> dict:
    """One record: status, URL, time, sha256 of the raw answer and the trimmed record (None if not found)."""
    url = HOST + urllib.parse.quote(doi, safe="")
    request = urllib.request.Request(url, headers={"User-Agent": "mmqc-gold-builder"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise RuntimeError(f"{doi}: answer over {MAX_BYTES} bytes")
            return {
                "status": 200,
                "url": url,
                "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "record": trim(json.loads(raw)["message"]),
            }
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {"status": 404, "url": url, "fetched": datetime.now(UTC).isoformat(timespec="seconds"), "record": None}
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                try:
                    wait = float(exc.headers.get("Retry-After", ""))
                except ValueError:  # absent, or an HTTP date
                    wait = 2 ** (attempt + 1)
                time.sleep(min(max(wait, 0), 60))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt + 1 < attempts:
                time.sleep(2 ** (attempt + 1))
                continue
            raise
    raise RuntimeError(f"{doi}: no answer after {attempts} attempts")


def registration_agencies(dois: list[str]) -> dict[str, str | None]:
    """Registration agency per DOI, from doi.org (several DOIs per request)."""
    agencies: dict[str, str | None] = {}
    skipped = [d for d in dois if UNSAFE_FOR_BATCH.search(d)]
    if skipped:
        print(f"not sent to doi.org (comma or dot segment): {skipped}")
    dois = [d for d in dois if d not in skipped]
    for i in range(0, len(dois), RA_BATCH):
        batch = dois[i : i + RA_BATCH]
        url = RA_HOST + ",".join(urllib.parse.quote(d, safe="/") for d in batch)
        request = urllib.request.Request(url, headers={"User-Agent": "mmqc-gold-builder"})
        with urllib.request.urlopen(request, timeout=60) as response:
            answer = json.loads(response.read(MAX_BYTES))
        wanted = set(batch)
        for item in answer:
            doi = str(item.get("DOI", "")).lower()
            if doi in wanted:
                agencies[doi] = item.get("RA") if item.get("RA") not in (None, "", "DOI does not exist") else None
        time.sleep(PAUSE)
    return agencies


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, suffix=".tmp") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    os.replace(fh.name, path)


def freeze(verificite: Path, example: str, paper_id: str, examples_dir: Path = EXAMPLES_DIR) -> str:
    key = json.loads((verificite / "benchmark" / "answer_keys" / f"{paper_id}.json").read_text())
    dois = []
    for ref in key["references"]:
        doi = (ref.get("doi") or "").strip().lower()
        if doi and DOI.match(doi) and doi not in dois:
            dois.append(doi)
    path = examples_dir / example / "checks" / CHECK / "crossref_records.json"
    frozen = json.loads(path.read_text()) if path.is_file() else {"source": "Crossref REST API, DOIs from the publisher's deposit", "records": {}}
    # Older files kept the deposit's letter case: merge on lower case, keep the first record.
    merged: dict = {}
    for doi, entry in frozen["records"].items():
        merged.setdefault(doi.lower(), entry)
    frozen["records"] = merged
    new = 0
    for doi in dois:
        if doi in frozen["records"]:
            continue
        frozen["records"][doi] = fetch(doi)
        new += 1
        if new % 25 == 0:
            _write_atomic(path, frozen)  # progress survives an interruption
        time.sleep(PAUSE)
    _write_atomic(path, frozen)  # the records fetched so far are kept even if the next step fails
    missing = [d for d in dois if "registration_agency" not in frozen["records"][d]]
    for doi, agency in registration_agencies(missing).items():
        if doi in frozen["records"]:
            frozen["records"][doi]["registration_agency"] = agency
    _write_atomic(path, frozen)
    found = sum(r["status"] == 200 for r in frozen["records"].values())
    return f"{paper_id}: {len(dois)} DOIs, {new} fetched now, {found} found, {len(dois) - found} not found"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("verificite", type=Path, help="VerifiCite checkout")
    args = parser.parse_args()
    verificite = args.verificite.expanduser()
    with (verificite / "benchmark" / "manifest.csv").open(newline="") as fh:
        ids = {row["doi"].replace("/", "_"): row["id"] for row in csv.DictReader(fh)}
    for example in json.loads(BENCHMARK.read_text())["examples"]:
        print(freeze(verificite, example, ids[example]), flush=True)


if __name__ == "__main__":
    main()
