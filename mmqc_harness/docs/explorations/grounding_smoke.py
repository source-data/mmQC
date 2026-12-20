#!/usr/bin/env python3
"""Grounding plan, Milestone 4, step 4: the grounding fixture on each host.

One session per host on one public fact (the `grounding-fact` fixture: are
HCT-15 and DLD-1 independent cell lines?), `web=("grounding",)`, with the
harness's default orientation for the grant (gate 4A). Then one session with
`("pubmed", "grounding")` on `claude-sdk`, to see the two together. One
grounding server for the run, with its defaults (gate 2A), a cache and a
budget; one PubMed server for the last session.

From mmqc_harness/, with the providers' keys and NCBI's in the environment:

    uv run --all-extras --env-file ../.env python docs/explorations/grounding_smoke.py \\
        --out docs/explorations/grounding-smoke --keep-dir /tmp/grounding-smoke

Spends money: four sessions and their questions (about $2 at most; the
grounding server stops answering at `--budget-usd`).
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
from mmqc_harness.mcp_servers.grounding import grounding_server
from mmqc_harness.mcp_servers.pubmed import pubmed_server
from mmqc_harness.session import AnswerFailure

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent.parent / "tests" / "fixtures" / "grounding-fact"
MODELS = {"claude-sdk": "claude-sonnet-5-5", "openai-sdk": "gpt-6.1-sol", "google-sdk": "gemini-3.8-flash"}
#: (label, host, grant)
SESSIONS = [
    ("claude-sdk", "claude-sdk", ("grounding",)),
    ("openai-sdk", "openai-sdk", ("grounding",)),
    ("google-sdk", "google-sdk", ("grounding",)),
    ("claude-sdk-pubmed", "claude-sdk", ("pubmed", "grounding")),
]
RECORDS = ("tool_audit.json", "skill_trace.json", "grounding.jsonl", "pubmed.jsonl")


def _calls(path: Path, keep) -> list:
    return [keep(e) for e in map(json.loads, path.read_text().splitlines())] if path.is_file() else []


async def one(label: str, provider: str, web: tuple, servers: dict, work: Path, out: Path,
              keep: Path | None) -> dict:
    case = json.loads((FIXTURE / "cases.json").read_text())["cases"][0]
    source = work / f"content-{label}"
    source.mkdir()
    content = ExampleContent(source_root=source, parts=({"kind": "text", "text": case["passage"]},),
                             files={}, label=case["id"])
    summary: dict = {"session": label, "provider": provider, "model": MODELS[provider], "web": list(web),
                     "case": case["id"], "expected": case["expected"]}
    with runtime_session(FIXTURE, "do-cell-line-origin", content, parent=work, web=web, provider=provider,
                         keep=keep is not None) as layout:
        options = {**session_options(layout), "model": MODELS[provider], "max_turns": 20}
        summary["orientation"] = layout.orientation_source
        started = time.monotonic()
        intermediates = layout.artifacts_root / "intermediates"
        try:
            answer, _, _ = await run_session(layout, options=options, provider=provider,
                                             servers={name: servers[name] for name in web})
            summary["answer"], summary["outcome"] = answer, "answer"
        except AnswerFailure as exc:
            summary["outcome"], summary["detail"] = exc.outcome, str(exc)
        summary["wall_s"] = round(time.monotonic() - started, 1)
        audit = json.loads((intermediates / "tool_audit.json").read_text())
        trace = json.loads((intermediates / "skill_trace.json").read_text())
        summary["skills_invoked"] = [e["skill"] for e in trace if e.get("skill")]
        summary["tool_calls"] = [{"tool": c.get("tool"), "decision": c.get("decision"), "input": c.get("input")}
                                 for c in audit.get("calls", [])]
        summary["grant"], summary["usage"] = audit.get("grant"), audit.get("usage")
        summary["grounding_calls"] = _calls(intermediates / "grounding.jsonl", lambda e: {
            "question": e["input"]["question"], "cached": e.get("cached"), "cost_usd": e.get("cost_usd"),
            "segments": len((e.get("result") or {}).get("segments", [])), "error": e.get("error")})
        summary["pubmed_calls"] = _calls(intermediates / "pubmed.jsonl", lambda e: {
            "tool": e["tool"], "input": e["input"], "error": e.get("error")})
        out.mkdir(parents=True, exist_ok=True)
        for name in RECORDS:
            if (intermediates / name).is_file():
                shutil.copyfile(intermediates / name, out / f"{label}.{name}")
        if keep is not None:
            summary["runtime"] = str(layout.root)
    return summary


async def main_async(args) -> int:
    work = Path(tempfile.mkdtemp(prefix="grounding-smoke-", dir=args.keep_dir))
    sessions = [s for s in SESSIONS if s[0] in args.sessions]
    results = []
    with grounding_server(cache_dir=args.cache_dir, run_budget_usd=args.budget_usd) as grounding, \
            pubmed_server() as pubmed:
        servers = {"grounding": grounding, "pubmed": pubmed}
        for label, provider, web in sessions:
            print(f"--- {label} ({MODELS[provider]}, {', '.join(web)})", file=sys.stderr)
            try:
                results.append(await one(label, provider, web, servers, work, args.out, args.keep_dir))
            except Exception as exc:  # one session failing does not stop the others
                results.append({"session": label, "outcome": "error", "detail": f"{type(exc).__name__}: {exc}"})
            print(json.dumps(results[-1], indent=1, ensure_ascii=False)[:3000], file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=HERE / "grounding-smoke")
    parser.add_argument("--cache-dir", type=Path, default=HERE / "grounding-smoke" / "cache")
    parser.add_argument("--budget-usd", type=float, default=1.0, help="the grounding server's budget for the run")
    parser.add_argument("--keep-dir", type=Path, help="keep the runtimes here, to read the transcripts")
    parser.add_argument("--sessions", nargs="+", default=[s[0] for s in SESSIONS])
    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
