"""Run exp-12: six models x three reasoning efforts, two providers, on the
production checklist.

`fig-checklist`, panel-major (`do-fig-checklist-pm`), scored against
`gold-v7`, run by each arm in turn -- a model with its own provider at one
requested effort (thinking/experiments/exp-12-providers.md):

    openai      gpt-6.1-sol, gpt-6.1-terra, gpt-6-luna
    claude-sdk  claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5
    effort      low, medium, high -- always sent, medium included

Output:

    experiments/runs/exp-12-providers/<model>/effort-<level>/pinned/rep-NN/<example>/
    experiments/runs/exp-12-providers/manifest.json     every invocation

    uv run python experiments/exp-12-providers/run.py --dry-run
    uv run python experiments/exp-12-providers/run.py --parity
    uv run python experiments/exp-12-providers/run.py --parity-report experiments/runs/exp-12-providers/parity/agentic/pinned/rep-00
    uv run python experiments/exp-12-providers/run.py --smoke
    uv run python experiments/exp-12-providers/run.py
    uv run python experiments/exp-12-providers/run.py --extend [--effort medium]   # only on the author's go-ahead

1,998 sessions: 18 arms (6 models x 3 efforts) x 37 figures x 3
replicates, at concurrency 50, one arm after another; 3,330 with --extend. Runs only from branch
`exp-12-providers` with no uncommitted change to tracked files, and refuses
to continue a run if the harness, runner or checklist changed since its
first invocation. Re-running skips what has a prediction and keeps a
recorded failure; an account or connection error stops the run.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO))

from soda_mmqc import logger                                      # noqa: E402
from soda_mmqc.agentic.runner import RunAborted, run_check_live   # noqa: E402
from soda_mmqc.config import resolve_check_dir                    # noqa: E402
from soda_mmqc.core.examples import EXAMPLE_FACTORY               # noqa: E402
from mmqc_harness import figure_image_part                        # noqa: E402
from mmqc_harness.runtime import ASSEMBLY_CLOSURE                 # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


usage = _load("exp12_usage", HERE / "usage.py")

CHECKLIST = "fig-checklist"
ENTRY = "do-fig-checklist-pm"
#: In D's order.
CHECKS = (
    "micrograph-scale-bar", "image-annotation-defined", "single-channel-for-overlay",
    "individual-data-points", "error-bars-defined", "plot-axis-units", "plot-gap-labeling",
    "stat-significance-level", "stat-test", "replication-reporting",
    "panel-image-matches-caption",
)
CLASSIFY = "classify-panels"
IDENTIFY = "identify-panels"

#: Run in this order, one after another; each names its provider.
MODELS: Dict[str, str] = {
    "gpt-6.1-sol": "openai",
    "gpt-6.1-terra": "openai",
    "gpt-6-luna": "openai",
    "claude-opus-5-5": "claude-sdk",
    "claude-sonnet-5-5": "claude-sdk",
    "claude-haiku-5-5": "claude-sdk",
}
PARITY_MODEL = "claude-sonnet-5-5"
GOLD_TAG = "gold-v7"
ASSEMBLY = ASSEMBLY_CLOSURE
ARM = "pinned"
REPLICATES, EXTENDED = 3, 5
CONCURRENCY = 50
SMOKE_FIGURES = 3

BRANCH = "exp-12-providers"
RUNS = REPO / "experiments" / "runs" / "exp-12-providers"
MANIFEST = "manifest.json"
#: exp-11's converted arm: the only like-for-like reference (Sonnet 5.5).
EXP11_SONNET = REPO / "experiments" / "runs" / "exp-11-input-parity" / "converted"
#: What must not change between the first run invocation and the last.
CODE_PATHS = (
    "mmqc_harness/src", "mmqc_harness/pyproject.toml", "mmqc_utils/src",
    "soda_mmqc/agentic", "soda_mmqc/core", "soda_mmqc/config.py",
    "soda_mmqc/data/checklist/fig-checklist", "pyproject.toml",
    "experiments/exp-12-providers/run.py",
)
KEYS = {"openai": "OPENAI_API_KEY", "claude-sdk": "ANTHROPIC_API_KEY"}
#: Requested of every model, each in its own arm; medium is sent too, so no
#: arm rests on a default (revision of 2026-12-08). What each session asked
#: for and ran at is in its audit, read by usage.session_effort; the smoke
#: report and the notebook check it per arm.
EFFORTS = ("low", "medium", "high")
#: The arms in run order: (model, effort), model-major.
ARMS: List[Tuple[str, Optional[str]]] = [(m, e) for m in MODELS for e in EFFORTS]
#: Would set every Claude session's effort above its default.
CLAUDE_EFFORT_ENV = "CLAUDE_CODE_EFFORT_LEVEL"


def arm_name(model: str, effort: Optional[str]) -> str:
    return model if effort is None else f"{model}@{effort}"


def arm_dir(root: Path, model: str, effort: Optional[str]) -> Path:
    """Where run_check_live writes one arm; ``ARM``/rep-NN sit below it.
    No effort (P0 parity, the first smoke) is the model's directory itself."""
    return Path(root) / model if effort is None else Path(root) / model / f"effort-{effort}"


def select_arms(models: Optional[Sequence[str]] = None,
                efforts: Optional[Sequence[str]] = None) -> List[Tuple[str, Optional[str]]]:
    return [(m, e) for m, e in ARMS
            if (not models or m in models) and (not efforts or e in efforts)]


# --------------------------------------------------------------------------
# Guards: one branch, one commit's code.
# --------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def git_state(repo: Path = REPO) -> Dict[str, Any]:
    """Branch, HEAD, and whether a *tracked* file has uncommitted changes.

    Untracked files are ignored: the run's own predictions are untracked
    until committed, and must not stop a resume.
    """
    return {
        "branch": _git(repo, "rev-parse", "--abbrev-ref", "HEAD"),
        "head": _git(repo, "rev-parse", "HEAD"),
        "dirty": bool(_git(repo, "status", "--porcelain", "--untracked-files=no")),
    }


def tree_problem(state: Mapping[str, Any], expected_branch: str = BRANCH) -> Optional[str]:
    if state["branch"] != expected_branch:
        return f"on branch {state['branch']!r}; exp-12 runs only from {expected_branch!r}"
    if state["dirty"]:
        return "tracked files have uncommitted changes; commit or stash them first"
    return None


def code_changed_since(first_head: str, repo: Path = REPO) -> List[str]:
    out = _git(repo, "diff", "--name-only", first_head, "HEAD", "--", *CODE_PATHS)
    return [line for line in out.splitlines() if line]


def record_invocation(root: Path, entry: Mapping[str, Any]) -> None:
    path = Path(root) / MANIFEST
    entries = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    entries.append(dict(entry))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")


def first_run_head(root: Path) -> Optional[str]:
    path = Path(root) / MANIFEST
    if not path.is_file():
        return None
    runs = [e for e in json.loads(path.read_text(encoding="utf-8")) if e.get("kind") == "run"]
    return runs[0]["head"] if runs else None


def _invocation(kind: str, state: Mapping[str, Any], arms: Sequence[Tuple[str, Optional[str]]],
                replicates: int, argv: Sequence[str]) -> Dict[str, Any]:
    def version(package: str) -> Optional[str]:
        try:
            return metadata.version(package)
        except metadata.PackageNotFoundError:
            return None

    return {
        "kind": kind, "started": datetime.now(timezone.utc).isoformat(),
        "branch": state["branch"], "head": state["head"], "argv": list(argv),
        "replicates": replicates, "concurrency": CONCURRENCY,
        "models": {m: MODELS[m] for m, _ in arms}, "gold": GOLD_TAG,
        "arms": {arm_name(m, e): {"model": m, "provider": MODELS[m], "reasoning_effort": e}
                 for m, e in arms},
        "packages": {p: version(p) for p in ("mmqc-harness", "claude-agent-sdk", "openai")},
    }


# --------------------------------------------------------------------------
# Preflight: both clients start, both keys are set, the image converts.
# --------------------------------------------------------------------------

def benchmark_examples() -> List[str]:
    return json.loads((resolve_check_dir(CHECKLIST, ENTRY) / "benchmark.json")
                      .read_text(encoding="utf-8"))["examples"]


def expected_image_sha256(example: str) -> str:
    """What every arm must have sent: the stored figure through figure_image_part."""
    stored = EXAMPLE_FACTORY.create(example, "figure").image_path
    return hashlib.sha256(figure_image_part(stored)["data"]).hexdigest()


def preflight(models: Sequence[str]) -> List[str]:
    problems: List[str] = []
    providers = {MODELS[m] for m in models}
    for provider in sorted(providers):
        if not os.environ.get(KEYS[provider]):
            problems.append(f"{KEYS[provider]} is not set ({provider})")
    if "claude-sdk" in providers:
        if os.environ.get(CLAUDE_EFFORT_ENV):
            problems.append(f"{CLAUDE_EFFORT_ENV} is set ({os.environ[CLAUDE_EFFORT_ENV]}): "
                            "it would replace every Claude model's default effort; unset it")
        try:
            import claude_agent_sdk  # noqa: F401
        except ImportError as exc:
            problems.append(f"the claude-sdk client cannot start: {exc}")
    if "openai" in providers:
        try:
            import openai  # noqa: F401
        except ImportError as exc:
            problems.append(f"the openai client cannot start: {exc}")
        try:
            usage.load_prices()
        except ValueError as exc:
            problems.append(str(exc))
    try:
        expected_image_sha256(benchmark_examples()[0])
    except ImportError as exc:
        problems.append(f"the figure cannot be converted: {str(exc).splitlines()[0]} "
                        "(export MAGICK_HOME=/opt/homebrew/opt/imagemagick)")
    return problems


# --------------------------------------------------------------------------
# The run.
# --------------------------------------------------------------------------

def run(root: Path, *, arms: Sequence[Tuple[str, Optional[str]]], replicates: int,
        limit: Optional[int], force: bool, keep_runtime: bool = False) -> List[str]:
    failures: List[str] = []
    for model, effort in arms:
        provider, name = MODELS[model], arm_name(model, effort)
        logger.info("--- %s (%s), %d replicate(s) ---", name, provider, replicates)
        _, report = run_check_live(
            CHECKLIST, ENTRY, output=arm_dir(root, model, effort), model=model,
            provider=provider, effort=effort,
            limit=limit, replicates=replicates, force=force, assembly=ASSEMBLY,
            concurrency=CONCURRENCY, keep_runtime=keep_runtime,
            # A failure is kept as one (exp-07, decided with the author).
            retry_failed=False,
        )
        failures += [f"{name} rep-{e['replicate']:02d} {e['example']}: {e.get('error', '')}"
                     for e in report if e["status"] == "failed"]
        logger.info("  %-25s %d ran, %d skipped, %d failed", name,
                    sum(e["status"] == "ok" for e in report),
                    sum(e["status"] == "skipped" for e in report),
                    sum(e["status"] == "failed" for e in report))
    return failures


# --------------------------------------------------------------------------
# Reports: read the traces and the audits, nothing else.
# --------------------------------------------------------------------------

def _session(example_dir: Path, prices: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    intermediates = example_dir / "intermediates"
    trace = json.loads((intermediates / "skill_trace.json").read_text(encoding="utf-8"))
    audit = json.loads((intermediates / "tool_audit.json").read_text(encoding="utf-8"))
    skills = [e.get("skill") for e in trace if isinstance(e, dict) and e.get("skill")]
    sent = audit.get("inputs") or []
    return {
        "skills": skills,
        "called": list(dict.fromkeys(s for s in skills if s in CHECKS)),
        "usage": usage.session_usage(audit, prices),
        "image_sha256": sent[0]["sha256"] if len(sent) == 1 else None,
        "answer_ok": (example_dir / "prediction.json").is_file(),
    }


def _prices_or_none() -> Optional[Mapping[str, Any]]:
    try:
        return usage.load_prices()
    except ValueError:
        return None


def effort_problem(effort: Optional[str], u: Mapping[str, Any]) -> Optional[str]:
    """Why a session's recorded effort is not its arm's, or None."""
    if effort is None:
        return None
    if u["requested_effort"] != effort:
        return f"requested {u['requested_effort']!r}, the arm is {effort!r}"
    if u["effort"] != effort:
        return f"ran at {u['effort']!r} ({u['effort_source']}), the arm is {effort!r}"
    return None


def report_smoke(root: Path, arms: Sequence[Tuple[str, Optional[str]]]) -> int:
    worst = 0
    prices = _prices_or_none()
    logger.info("--- smoke: dispatch, provider, answering model, effort, image, cost ---")
    for model, effort in arms:
        name = arm_name(model, effort)
        leaf = arm_dir(root, model, effort) / ARM / "rep-00"
        found = sorted(p.parent.parent for p in leaf.glob("**/intermediates/tool_audit.json"))
        if not found:
            logger.error("  %s: no sessions", name)
            worst = 1
            continue
        full = 0
        for example_dir in found:
            example = str(example_dir.relative_to(leaf))
            s = _session(example_dir, prices)
            u = s["usage"]
            missing = [c for c in CHECKS if c not in s["called"]]
            full += not missing and s["answer_ok"]
            image_ok = s["image_sha256"] == expected_image_sha256(example)
            foreign = usage.foreign_models(model, MODELS[model], u["answering_models"])
            logger.info(
                "  %-25s %-38s %2d/11%s  classify x%d  %s  answer %s  image %s  "
                "%s/%s  answered by %s  effort %s (%s)  $%s (%s)  %s turns  %s in  %s out  %s reasoning  %ss",
                name, example, len(s["called"]), f" (missing {missing})" if missing else "",
                s["skills"].count(CLASSIFY),
                "in order" if s["called"] == [c for c in CHECKS if c in s["called"]] else "OUT OF ORDER",
                "ok" if s["answer_ok"] else "NONE", "ok" if image_ok else "WRONG",
                u["provider"], u["requested_model"], u["answering_models"],
                u["effort"], u["effort_source"],
                f"{u['cost']:.3f}" if u["cost"] is not None else "?", u["cost_source"],
                u["turns"], u["input_tokens"], u["output_tokens"], u["reasoning_tokens"],
                u["seconds"])
            if (u["provider"], u["requested_model"]) != (MODELS[model], model):
                logger.error("    asked for %s/%s, recorded %s/%s", MODELS[model], model,
                             u["provider"], u["requested_model"])
                worst = 1
            wrong_effort = effort_problem(effort, u)
            if wrong_effort:
                logger.error("    effort: %s", wrong_effort)
                worst = 1
            if foreign:
                logger.warning("    answered by another model: %s", foreign)
            unexpected = set(s["skills"]) - {ENTRY, CLASSIFY, IDENTIFY, *CHECKS}
            if unexpected:
                logger.warning("    outside the closure: %s", sorted(unexpected))
            if not image_ok or not s["answer_ok"]:
                worst = 1
        logger.info("  %-25s all eleven checks and an answer in %d/%d", name, full, len(found))
        if full == 0:
            logger.error("  %s: never dispatched all eleven checks with an answer", name)
            worst = 1
    return worst


def report_parity(reference_leaf: Path, branch_leaf: Path) -> int:
    """`agentic` against `exp-12-providers`, Sonnet 5.5, the smoke figures.
    Prints both side by side; fails on a missing answer or a dispatch
    difference. Turns and cost are for the author to read."""
    worst = 0
    examples = sorted({str(p.parent.parent.relative_to(leaf))
                       for leaf in (reference_leaf, branch_leaf)
                       for p in leaf.glob("**/intermediates/tool_audit.json")})
    for example in examples:
        sides = {}
        for name, leaf in (("agentic", reference_leaf), (BRANCH, branch_leaf)):
            d = leaf / example
            sides[name] = _session(d, None) if (d / "intermediates" / "tool_audit.json").is_file() else None
        for name, s in sides.items():
            if s is None:
                logger.error("  %-38s %-18s no session", example, name)
                worst = 1
                continue
            u = s["usage"]
            logger.info("  %-38s %-18s %2d/11  answer %s  %s turns  $%s  %ss", example, name,
                        len(s["called"]), "ok" if s["answer_ok"] else "NONE", u["turns"],
                        f"{u['cost']:.3f}" if u["cost"] is not None else "?", u["seconds"])
            worst |= not s["answer_ok"]
        a, b = sides["agentic"], sides[BRANCH]
        if a and b and a["called"] != b["called"]:
            logger.error("  %s: dispatch differs: %s vs %s", example, a["called"], b["called"])
            worst = 1
    return int(worst)


# --------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--extend", action="store_true",
                        help=f"Take every arm to {EXTENDED} replicates (the author's decision)")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--smoke", action="store_true", help="Each arm on the three smoke figures, one replicate")
    parser.add_argument("--model", choices=list(MODELS), action="append", default=None,
                        help="That model's arms only (repeatable)")
    parser.add_argument("--effort", choices=list(EFFORTS), action="append", default=None,
                        help="Arms at that effort only (repeatable); --extend --effort medium "
                             "extends the preregistered arms alone")
    parser.add_argument("--keep-runtime", action="store_true", help="With --smoke: keep runtimes")
    parser.add_argument("--parity", action="store_true",
                        help=f"P0: {PARITY_MODEL} on the smoke figures from this branch")
    parser.add_argument("--parity-report", type=Path, default=None, metavar="AGENTIC_LEAF",
                        help="P0: compare the agentic run's rep-00 leaf with this branch's")
    args = parser.parse_args(argv)

    if args.parity_report:
        return report_parity(args.parity_report,
                             RUNS / "parity" / BRANCH / PARITY_MODEL / ARM / "rep-00")

    state = git_state()
    problem = tree_problem(state)
    if problem and not args.dry_run:
        logger.error("exp-12 will not run: %s", problem)
        return 2

    if args.smoke or args.parity:
        # P0 parity compares like with like: no effort, as the reference ran.
        arms = [(PARITY_MODEL, None)] if args.parity else select_arms(args.model, args.effort)
        root = RUNS / "parity" / BRANCH if args.parity else RUNS / "smoke"
        problems = preflight(sorted({m for m, _ in arms}))
        for line in problems:
            logger.error("preflight: %s", line)
        if problems:
            return 2
        record_invocation(root, _invocation("parity" if args.parity else "smoke",
                                            state, arms, 1, argv))
        try:
            failures = run(root, arms=arms, replicates=1, limit=args.limit or SMOKE_FIGURES,
                           force=True, keep_runtime=args.keep_runtime)
        except RunAborted as stopped:
            logger.error("stopped on an account or connection error: %s", stopped)
            return 2
        for line in failures:
            logger.error("  %s", line)
        return report_smoke(root, arms) or (1 if failures else 0)

    replicates = EXTENDED if args.extend else REPLICATES
    arms = select_arms(args.model, args.effort)
    n = len(benchmark_examples())
    n = min(n, args.limit) if args.limit else n
    logger.info("exp-12: up to %d session(s), %d replicates, concurrency %d, at %s",
                len(arms) * n * replicates, replicates, CONCURRENCY, state["head"][:9])
    if args.dry_run:
        for model, effort in arms:
            print(f"  {arm_name(model, effort):<25} {MODELS[model]:<11} "
                  f"-> {arm_dir(RUNS, model, effort) / ARM}")
        if problem:
            print(f"  (a real run would refuse: {problem})")
        return 0
    first = first_run_head(RUNS)
    if first:
        changed = code_changed_since(first)
        if changed:
            logger.error("code changed since the first run at %s: %s", first[:9], changed)
            return 2
    problems = preflight(sorted({m for m, _ in arms}))
    for line in problems:
        logger.error("preflight: %s", line)
    if problems:
        return 2
    record_invocation(RUNS, _invocation("run", state, arms, replicates, argv))
    try:
        failures = run(RUNS, arms=arms, replicates=replicates,
                       limit=args.limit, force=args.force)
    except RunAborted as stopped:
        logger.error("exp-12 stopped on an account or connection error: %s", stopped)
        logger.error("Fix the key, the account or the network, then rerun the same command: "
                     "predictions already written are skipped.")
        return 2
    if failures:
        logger.error("%d session(s) failed:", len(failures))
        for line in failures:
            logger.error("  %s", line)
        return 1
    logger.info("exp-12 complete; runs under %s", RUNS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
