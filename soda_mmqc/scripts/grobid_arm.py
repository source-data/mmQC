"""GROBID arm of do-ref-checklist: each benchmark PDF to a prediction in the run layout.

    docker compose up -d grobid
    python -m soda_mmqc.scripts.grobid_arm
    mmqc score doc-checklist --check do-ref-checklist \\
        --predictions soda_mmqc/data/evaluation/doc-checklist/do-ref-checklist/grobid/grobid-0.8.2/rep-00

No model and no harness: GROBID's raw_reference notes, normalised by mmqc_utils, as
``{"outputs": [{"reference": ...}]}``. The TEI and the record of how it was made go to
the leaf's ``intermediates/``. Same GROBID version and parameters give the same answer,
so the arm runs once (rep-00).
"""
from __future__ import annotations

import argparse
import json
import logging
import re
from pathlib import Path

from mmqc_harness.session import INTERMEDIATES_DIRNAME, PREDICTION_FILENAME
from mmqc_utils import grobid_process_pdf, tei_raw_references

from soda_mmqc.agentic.runner import default_predictions_dir
from soda_mmqc.config import CHECKLIST_DIR, EXAMPLES_DIR
from soda_mmqc.core.examples import _single_content_file

CHECKLIST, CHECK = "doc-checklist", "do-ref-checklist"
GROBID_VERSION = "0.8.2"  # compose.yaml's image; VerifiCite's numbers were measured with it
logger = logging.getLogger(__name__)
_SAFE_NAME = re.compile(r"[0-9A-Za-z._+-]{1,64}")
_SAFE_VERSION = re.compile(r"[0-9A-Za-z.-]{1,64}")  # no "+": that marks our post-processing


def run_example(example: str, root: Path, *, url: str | None = None,
                examples_dir: Path = EXAMPLES_DIR, merge_fragments: bool = False) -> Path:
    """GROBID on one example's PDF; returns the prediction it wrote.

    The leaf is ``<root>/grobid-<version>/rep-00``, named by the version that answered,
    so a new GROBID lands beside the old results instead of over them. Post-processing
    is named in the arm too: ``merge_fragments`` writes to ``grobid-<version>+merge``.
    The stored TEI is the whole manuscript: keep ``root`` untracked and unshared.
    """
    if not _SAFE_NAME.fullmatch(example) or example in {".", ".."}:
        raise ValueError(f"not an example folder name: {example!r:.80}")
    pdf = _single_content_file(examples_dir / example, ".pdf").read_bytes()
    tei, record = grobid_process_pdf(pdf, url=url)
    version = record["grobid"].get("version")
    # Server-supplied and used as a folder name: one plain segment, or refuse.
    if not isinstance(version, str) or not _SAFE_VERSION.fullmatch(version):
        raise RuntimeError(f"GROBID's version is not a plain version string: {version!r:.80}")
    if version != GROBID_VERSION:
        # Not an error: a new version is what this arm benchmarks. Its leaf keeps it apart.
        logger.warning("GROBID %s answered, not the pinned %s; results go to grobid-%s",
                       version, GROBID_VERSION, version)
    arm = f"grobid-{version}" + ("+merge" if merge_fragments else "")
    out = root / arm / "rep-00" / example
    (out / INTERMEDIATES_DIRNAME).mkdir(parents=True, exist_ok=True)
    (out / INTERMEDIATES_DIRNAME / "grobid.tei.xml").write_bytes(tei)
    (out / INTERMEDIATES_DIRNAME / "grobid.json").write_text(json.dumps(record, indent=2) + "\n")
    prediction = {"outputs": [{"reference": r} for r in tei_raw_references(tei, merge_fragments=merge_fragments)]}
    # Written last: an example that failed midway leaves no prediction to score.
    path = out / PREDICTION_FILENAME
    path.write_text(json.dumps(prediction, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("examples", nargs="*", help="example folders; default: benchmark.json's")
    parser.add_argument("--output", type=Path, default=default_predictions_dir(CHECKLIST, CHECK, "grobid"),
                        help="run root; the leaf is <root>/grobid-<version>/rep-00. "
                             "Intermediates hold the full manuscript text: keep it untracked")
    parser.add_argument("--merge-fragments", action="store_true",
                        help="join an entry with no author and no date to the one before it")
    parser.add_argument("--grobid-url", help="default: $GROBID_URL, else http://localhost:8070")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    benchmark = json.loads((CHECKLIST_DIR / CHECKLIST / CHECK / "benchmark.json").read_text())
    for example in args.examples or benchmark["examples"]:
        path = run_example(example, args.output, url=args.grobid_url,
                           merge_fragments=args.merge_fragments)
        print(path)
    print(f"mmqc score {CHECKLIST} --check {CHECK} --predictions {path.parent.parent}")


if __name__ == "__main__":
    main()
