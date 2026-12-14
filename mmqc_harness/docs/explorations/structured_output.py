#!/usr/bin/env python3
"""Exploration (pan-provider plan, Milestone 2, step 3, gate 2A): the answer
constrained to the entry point's schema on `openai-sdk` and `google-sdk`.

Not part of the package and not tested: a record of how the findings in
`structured-output.md` were obtained, kept runnable so they can be checked
again on a later SDK version.

One session through `run_session`, so the outcome, the skill trace and the
audit are recorded as in a real run. On `google-sdk`, `--mode` picked how the
answer was constrained (`google_sdk._ANSWER_MODE`): `native` (Gemini's
`response_json_schema` beside the skill tools), `adk` (`LlmAgent.output_schema`,
which on AI Studio becomes ADK's `set_model_response` tool) or `none`. Gate 2A
kept `native` and removed the switch: run the script at commit 7e8546469 to
compare the modes again; on later commits `--mode` has no effect.

Run from the mmQC repository (spends a few cents on public material):

    MAGICK_HOME=/opt/homebrew uv run --env-file .env --project mmqc_harness --all-extras \\
        python mmqc_harness/docs/explorations/structured_output.py \\
        --provider google-sdk --mode native --entry plot-axis-units --out /tmp/so-google-native
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import tempfile
import time
from pathlib import Path

from mmqc_harness import (
    AnswerFailure, ExampleContent, effective_session_options, figure_parts,
    load_model_defaults, run_session, runtime_session, validate_skills,
)

REPO = Path(__file__).resolve().parents[3]
CHECKLIST = REPO / "soda_mmqc/data/checklist/fig-checklist"
FIGURE = REPO / "soda_mmqc/data/examples/10.1038_s44318-026-00715-1/content/1/content"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", required=True)
    parser.add_argument("--entry", default="do-fig-checklist-pm")
    parser.add_argument("--mode", choices=("native", "adk", "none"), default="native")
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.provider == "google-sdk":
        import mmqc_harness.hosts.google_sdk as google_sdk

        google_sdk._ANSWER_MODE = args.mode

    skills = validate_skills(CHECKLIST)
    defaults = load_model_defaults(CHECKLIST)
    caption = (FIGURE / "caption.txt").read_text(encoding="utf-8")
    args.out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    outcome = {"outcome": "answer"}
    with tempfile.TemporaryDirectory() as staged, tempfile.TemporaryDirectory() as parent:
        content = ExampleContent(source_root=Path(staged), files={}, label="smoke-figure",
                                 parts=figure_parts(FIGURE / "44318_2026_715_Fig1_HTML.webp", caption))
        with runtime_session(CHECKLIST, args.entry, content, parent=Path(parent),
                             provider=args.provider) as layout:
            options = effective_session_options(layout, skills, defaults=defaults.session)
            options["model"] = args.model or defaults.model_for(args.provider)
            try:
                asyncio.run(run_session(layout, options=options, provider=args.provider))
            except AnswerFailure as exc:
                outcome = exc.record()
            for name in ("skill_trace.json", "tool_audit.json", "prediction.json"):
                found = layout.artifacts_root / "intermediates" / name
                found = found if found.exists() else layout.artifacts_root / name
                if found.exists():
                    shutil.copy2(found, args.out / name)

    audit = json.loads((args.out / "tool_audit.json").read_text())
    trace = json.loads((args.out / "skill_trace.json").read_text())
    summary = {
        "provider": args.provider, "mode": args.mode if args.provider == "google-sdk" else None,
        "entry": args.entry, "model": options["model"],
        "answered_by": sorted({t.get("model") for t in audit["turns"] if t.get("model")}),
        "seconds": round(time.monotonic() - started, 1),
        "outcome": audit.get("outcome") or outcome,
        "tools": audit["session"].get("tools"),
        "skills_loaded": [e["skill"] for e in trace],
        "other_tool_calls": [c["tool"] for c in audit["calls"] if c["tool"] not in ("Skill", "load_skill")],
        "turns": [{"stop": t.get("stop_reason"), "calls": [c.get("name") for c in t.get("content") or []]}
                  for t in audit["turns"]],
        "usage": audit["usage"].get("usage"), "terminal_reason": audit["usage"].get("terminal_reason"),
        "events": audit["events"],
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
