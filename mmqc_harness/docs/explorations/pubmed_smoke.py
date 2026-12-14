#!/usr/bin/env python3
"""Pan-provider Milestone 5, step 5: the PubMed fixture checklist on each host.

One session per host on one public citation (the `pubmed-lookup` fixture's
AlphaFold case), our PubMed server granted with `web=("pubmed",)` and one
server for the three sessions.

`--orientation exploration` (Milestone 5's runs) gives the sessions this
script's own orientation, which does not name the built-in skill, so the
skill trace shows whether each model loads `builtin-pubmed-search`
unprompted. `--orientation default` (Milestone 6's matrix, the default) uses
the harness's PubMed default orientation, which loads it first.

From mmqc_harness/, with the providers' keys and NCBI's in the environment:

    uv run --all-extras --env-file ../.env python docs/explorations/pubmed_smoke.py \\
        --out docs/explorations/pubmed-smoke --keep-dir /tmp/pubmed-smoke \\
        --orientation exploration

Spends money: three sessions.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from mmqc_harness import ExampleContent, run_session, runtime_session, session_options
from mmqc_harness.mcp_servers.pubmed import pubmed_server
from mmqc_harness.session import AnswerFailure

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent.parent / "tests" / "fixtures" / "pubmed-lookup"
MODELS = {"claude-sdk": "claude-sonnet-5-5", "openai-sdk": "gpt-6.1-sol", "google-sdk": "gemini-3.8-flash"}
DATE_LIMIT = "2026/12/13"  # the day the fixture's answer was checked

ORIENTATION = {
    "Skill": """# mmQC check run

You are running one check on one example. The example's content is in the
message you were sent.

You have the `Skill` tool, to load the skills you are offered, and PubMed's
tools, to search the literature. You cannot read files, run commands or
browse the web.

1. Follow the skill you were dispatched with. Whenever a skill mentions
   another skill, invoke that skill with the `Skill` tool.
2. Answer with the structured output you were given a schema for. Report what
   you observe; do not guess to fill a field.
""",
    "load_skill": """# mmQC check run

You are running one check on one example. The example's content is in the
message you were sent.

You have `load_skill` and `load_skill_resource`, to load the skills you are
offered, and PubMed's tools, to search the literature. You cannot read files,
run commands or browse the web.

1. Follow the skill you were dispatched with. Whenever a skill mentions
   another skill, load it with `load_skill`.
2. Answer with the JSON your answer schema asks for. Report what you observe;
   do not guess to fill a field.
""",
}


async def one(provider: str, pubmed, work: Path, out: Path, keep: Path | None, own_orientation: bool) -> dict:
    case = json.loads((FIXTURE / "cases.json").read_text())["cases"][0]
    orientation = None  # the harness's PubMed default orientation
    if own_orientation:
        orientation = work / f"orientation-{provider}.md"
        orientation.write_text(ORIENTATION["load_skill" if provider == "google-sdk" else "Skill"], encoding="utf-8")
    source = work / f"content-{provider}"
    source.mkdir()
    content = ExampleContent(source_root=source, parts=({"kind": "text", "text": case["citation"]},),
                             files={}, label=case["id"])
    summary: dict = {"provider": provider, "model": MODELS[provider], "case": case["id"],
                     "expected": case["expected"], "date_limit": DATE_LIMIT}
    with runtime_session(FIXTURE, "do-citation-lookup", content, parent=work, orientation=orientation,
                         web=("pubmed",), date_limit=DATE_LIMIT, provider=provider,
                         keep=keep is not None) as layout:
        options = {**session_options(layout), "model": MODELS[provider], "max_turns": 20}
        summary["orientation"] = layout.orientation_source
        started = time.monotonic()
        intermediates = layout.artifacts_root / "intermediates"
        try:
            answer, trace, audit = await run_session(layout, options=options, provider=provider, pubmed=pubmed)
            summary["answer"] = answer
            summary["outcome"] = "answer"
        except AnswerFailure as exc:
            summary["outcome"], summary["detail"] = exc.outcome, str(exc)
        summary["wall_s"] = round(time.monotonic() - started, 1)
        audit_record = json.loads((intermediates / "tool_audit.json").read_text())
        trace_record = json.loads((intermediates / "skill_trace.json").read_text())
        invoked = [e["skill"] for e in trace_record if e.get("skill")]
        summary["skills_invoked"] = invoked
        summary["builtin_skill_loaded"] = "builtin-pubmed-search" in invoked
        summary["tool_calls"] = [{"tool": c.get("tool"), "input": c.get("input")} for c in audit_record.get("calls", [])]
        summary["grant"] = audit_record.get("grant")
        summary["usage"] = audit_record.get("usage")
        record = intermediates / "pubmed.jsonl"
        summary["pubmed_calls"] = [
            {"tool": e["tool"], "input": e["input"], "date_limit": e["date_limit"], "error": e.get("error")}
            for e in map(json.loads, record.read_text().splitlines())
        ] if record.is_file() else []
        out.mkdir(parents=True, exist_ok=True)
        for name in ("tool_audit.json", "skill_trace.json", "pubmed.jsonl"):
            if (intermediates / name).is_file():
                shutil.copyfile(intermediates / name, out / f"{provider}.{name}")
        if keep is not None:
            summary["runtime"] = str(layout.root)
    return summary


async def main_async(args) -> int:
    work = Path(tempfile.mkdtemp(prefix="pubmed-smoke-", dir=args.keep_dir))
    results = []
    with pubmed_server() as pubmed:
        for provider in args.providers:
            print(f"--- {provider} ({MODELS[provider]})", file=sys.stderr)
            try:
                results.append(await one(provider, pubmed, work, args.out, args.keep_dir,
                                         args.orientation == "exploration"))
            except Exception as exc:  # one host failing does not stop the others
                results.append({"provider": provider, "outcome": "error", "detail": f"{type(exc).__name__}: {exc}"})
            print(json.dumps(results[-1], indent=1, ensure_ascii=False)[:3000], file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=HERE / "pubmed-smoke")
    parser.add_argument("--keep-dir", type=Path, help="keep the runtimes here, to read the transcripts")
    parser.add_argument("--providers", nargs="+", default=list(MODELS))
    parser.add_argument("--orientation", choices=("default", "exploration"), default="default",
                        help="the harness's PubMed default, or this script's own (Milestone 5)")
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
