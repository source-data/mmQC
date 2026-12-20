"""Walking a benchmark: one session per (example, check), and the predictions.

The harness's whole job here is mechanical -- which examples, which check,
where the output goes. Everything about which skills get called, and in what
order, belongs to the agent.
"""

from __future__ import annotations

import dataclasses

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from soda_mmqc import logger
from soda_mmqc.config import (
    CACHE_DIR,
    AGENTIC_DEFAULT_MODEL,
    AGENTIC_SKILLSET_WARN_THRESHOLD,
    EVALUATION_DIR,
    resolve_agentic_runtime_root,
    resolve_check_dir,
)
from soda_mmqc.core.examples import EXAMPLE_FACTORY
from soda_mmqc.agentic.benchmark import example_content
from mmqc_harness.hosts import get_host
from mmqc_harness.pinning import (
    validate_version_manifest,
    SkillSet,
    checklist_pins,
    expand_skill_sets,
    load_model_defaults,
)
from mmqc_harness.servers import GROUNDING, GroundingSettings
from mmqc_harness.runtime import (
    ASSEMBLY_CLOSURE,
    effective_session_options,
    runtime_skill_set,
)
from mmqc_harness.session import (
    compare_declared_and_observed,
    INTERMEDIATES_DIRNAME,
    runtime_session,
    PREDICTION_FILENAME,
    PUBMED_RECORD_FILENAME,
    SKILL_SET_FILENAME,
    SKILL_TRACE_FILENAME,
    TOOL_AUDIT_FILENAME,
    run_session,
    interactive_approver,
    session_client,
)
from mmqc_harness.skills import (
    load_skills,
    _read_json,
    select_versions,
    validate_skills,
)

#: Top-level key under which scored records are stored in `analysis.json`.
DEFAULT_RUN_LABEL = "agentic"

__all__ = [
    "run_check_mock",
    "run_check_live",
    "load_excluded_works",
    "RunAborted",
    "RECOMMENDED_CONCURRENCY",
    "default_predictions_dir",
    "resolve_model",
    "PREDICTION_FILENAME",
    "DEFAULT_RUN_LABEL",
    "INTERMEDIATES_DIRNAME",
]


class RunAborted(RuntimeError):
    """A session failed for a reason every later session would share.

    An invalid or revoked API key, or an account out of credit, fails each
    session the same way, minutes apiece after the SDK's retries. Recording
    those as per-example failures and carrying on turned an unattended run
    into hours of nothing: exp-04's first full run, 2026-10-05, spent over an
    hour failing 25 sessions on a revoked key before it was noticed.

    ``report`` holds the entries up to and including the failure that ended
    the run; every prediction written before it stays, so rerunning resumes.
    """

    def __init__(self, message: str, report: List[Dict[str, Any]]):
        super().__init__(message)
        self.report = report


#: The concurrency experiment runs should pass to ``run_check_live``. The
#: default stays 1, so a plain call behaves as it always has; 38 -- one
#: condition's benchmark figures per wave -- was measured on 2026-10-07 at
#: an eighth of the output-token rate limit and ~10 GB of memory, with
#: per-session durations and cost indistinguishable from sequential runs
#: (thinking/plans/2026-10-07-concurrent-harness.md).
RECOMMENDED_CONCURRENCY = 38


#: Errors about the account rather than the example: authentication,
#: permission, credit. A rate limit or an overloaded API is not here -- it
#: passes, and a later session may succeed.
_ACCOUNT_ERROR = re.compile(
    r"\b40[13]\b|failed to authenticate|invalid x-api-key|api key is invalid"
    r"|authentication_error|permission_error|credit balance|billing",
    re.IGNORECASE,
)


def is_account_error(exc: BaseException) -> bool:
    """Whether a session's failure would recur in every later session."""
    return bool(_ACCOUNT_ERROR.search(str(exc)))


#: The API could not be reached at all. exp-07's extension (2026-10-12) lost
#: 99 sessions in a few seconds to a dropped network: like an account error,
#: it recurs in every later session, and it says nothing about the model.
_CONNECTION_ERROR = re.compile(
    r"can't reach the api server|ENOTFOUND|ECONNREFUSED|ECONNRESET|ETIMEDOUT"
    r"|EAI_AGAIN|getaddrinfo|network is unreachable|connection error",
    re.IGNORECASE,
)


def is_connection_error(exc: BaseException) -> bool:
    """Whether a session failed because the API could not be reached."""
    return bool(_CONNECTION_ERROR.search(str(exc)))


def default_predictions_dir(checklist: str, check: str, model: str) -> Path:
    """The root a run writes under, when no ``--output`` is given.

    A root is a directory whose children are arms: the harness appends
    ``<arm>/rep-NN/<example>/`` beneath this. There is no ``predictions``
    segment, because the leaf holds its ``analysis.json`` too -- and
    without it a production root has the same shape as an experiment's
    ``experiments/runs/<exp>/<check>/``, so one walker serves both.
    """
    return EVALUATION_DIR / checklist / check / model


def _write_prediction(
    predictions_dir: Path,
    example: str,
    prediction: Dict[str, Any],
    trace: List[Dict[str, Any]],
    skill_set: Optional[SkillSet] = None,
    arm: str = "pinned",
    replicate: int = 0,
    assembled: Optional[SkillSet] = None,
    assembly: Optional[str] = None,
) -> Path:
    """Write one example's leaf JSON plus its trace sidecar."""
    example_dir = predictions_dir / example
    example_dir.mkdir(parents=True, exist_ok=True)

    prediction_path = example_dir / PREDICTION_FILENAME
    prediction_path.write_text(
        json.dumps(prediction, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    intermediates = example_dir / INTERMEDIATES_DIRNAME
    intermediates.mkdir(exist_ok=True)
    if skill_set is not None:
        (intermediates / SKILL_SET_FILENAME).write_text(
            json.dumps(
                {
                    "digest": skill_set.digest,
                    # Which configuration and which sample, recorded rather
                    # than inferred: the path says the same thing, but a path
                    # can be moved and a sidecar travels with the prediction.
                    "arm": arm,
                    "replicate": replicate,
                    "skills": [
                        dataclasses.asdict(e)
                        for e in sorted(
                            skill_set.entries, key=lambda e: e.name
                        )
                    ],
                    # `skills` is what the arm pinned; this is what the
                    # session actually held. Under closure assembly they
                    # differ, and only the second says what the model saw.
                    **(
                        {
                            "assembly": assembly,
                            "assembled": sorted(
                                e.name for e in assembled.entries
                            ),
                            "assembled_digest": assembled.digest,
                        }
                        if assembled is not None else {}
                    ),
                },
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
    (intermediates / SKILL_TRACE_FILENAME).write_text(
        json.dumps(trace, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return prediction_path


def _mock_trace(checklist_dir: Path, check: str) -> List[Dict[str, Any]]:
    """A deterministic stand-in for the trace a real session would leave.

    It reports the hops the entry point *declares*, which is what a correctly
    behaving session would produce. That makes `--mock` exercise the whole
    path -- including the declared-versus-observed comparison -- without
    credentials.

    It is explicitly **not** evidence that discovery works. Mock traces are
    generated from the frontmatter, so comparing them against the frontmatter
    is circular; only a live run answers that question, which is what gate 4D
    is for. `source: "mock"` marks every entry so the two can never be
    confused in a report.
    """
    skills = load_skills(checklist_dir)
    selected = select_versions(skills, checklist_pins(checklist_dir))
    entry = selected[check]
    return [
        {
            "skill": name,
            "version": selected[name].version,
            "tool_input": {"name": name},
            "tool_use_id": f"mock-{index:04d}",
            "timestamp": None,
            "source": "mock",
        }
        for index, name in enumerate(entry.requires)
    ]


def _as_prediction(gold: Mapping[str, Any], schema: Mapping[str, Any]) -> Dict[str, Any]:
    """Project a gold record onto the fields the output schema declares.

    Gold files carry curation metadata -- ``updated_at`` and friends -- that
    the leaf schema does not allow, because the schema describes what a
    *session* must produce, not what the curation UI stores. Writing gold
    verbatim as a mock prediction therefore produces output that a real
    session would be rejected for, which would make ``--mock`` exercise a
    path the live runner cannot take.

    So the mock writes the contracted fields only. The stripped keys are
    metadata by construction; nothing scored is lost, because the evaluator
    reads the same gold through its own path.
    """
    allowed = set(schema.get("properties") or {})
    if not allowed:
        return dict(gold)
    return {key: value for key, value in gold.items() if key in allowed}


def run_check_mock(
    checklist: str,
    check: str,
    *,
    output: Optional[Path] = None,
    model: str = AGENTIC_DEFAULT_MODEL,
    examples: Optional[Sequence[str]] = None,
) -> Path:
    """Write each benchmark example's gold as its prediction, offline.

    This is the credential-free path: it opens no session, contacts no
    provider, and validates nothing it has not been given. Its purpose is to
    let CI exercise prediction layout, trace layout and scoring end to end.

    **It is genuinely offline**, which the legacy ``evaluate --mock`` is not:
    that path validates the model against the provider first and so aborts
    without an API key. Milestone 1's gate 1B recorded that as debt precisely
    because it makes a credential-free gate impossible; this implementation
    does not repeat it.

    Returns:
        The predictions directory.
    """
    check_dir = resolve_check_dir(checklist, check)
    checklist_dir = check_dir.parent
    benchmark = _read_json(check_dir / "benchmark.json")
    schema = _read_json(check_dir / "schema.json")["format"]["schema"]

    check_name = benchmark.get("name", check)
    example_class = benchmark["example_class"]
    wanted = list(examples) if examples else list(benchmark.get("examples") or [])
    if not wanted:
        raise ValueError(f"No examples to run for {check_name}")

    # The same shape as a live run, with no exception for the fact that mock
    # assembles no skills: it is scored by the same command, and one layout
    # means one reader.
    predictions_dir = (
        Path(output or default_predictions_dir(checklist, check, model))
        / "pinned" / "rep-00"
    )
    trace = _mock_trace(checklist_dir, check)

    written = 0
    for relative_source_path in wanted:
        example = EXAMPLE_FACTORY.create(relative_source_path, example_class)
        expected = example.get_expected_output(check_name)
        if not expected:
            logger.warning(
                "No expected output for %s; skipping", relative_source_path
            )
            continue
        _write_prediction(
            predictions_dir,
            relative_source_path,
            _as_prediction(expected, schema),
            trace,
        )
        written += 1

    if not written:
        raise ValueError(
            f"No gold found for any example of {check_name}; nothing written"
        )
    logger.info(
        "Wrote %d mock prediction(s) to %s", written, predictions_dir
    )
    return predictions_dir


def resolve_model(
    checklist_dir: Path, provider: str, model: Optional[str] = None
) -> str:
    """Pick the model: the caller's choice, the checklist default, then ours.

    The checklist default sits in the middle deliberately. A checklist knows
    which model its skills were written and scored against; the runner's
    constant knows nothing except which provider it is talking to.
    """
    if model:
        return model
    return (
        load_model_defaults(checklist_dir).model_for(provider)
        or AGENTIC_DEFAULT_MODEL
    )


def run_check_live(
    checklist: str,
    check: str,
    *,
    output: Optional[Path] = None,
    model: Optional[str] = None,
    examples: Optional[Sequence[str]] = None,
    limit: Optional[int] = None,
    keep_runtime: bool = False,
    approve_tools: bool = False,
    provider: str,
    unpin: Optional[Mapping[str, Optional[Sequence[str]]]] = None,
    replicates: int = 1,
    force: bool = False,
    assembly: str = ASSEMBLY_CLOSURE,
    concurrency: int = 1,
    retry_failed: bool = True,
    web: Sequence[str] = (),
    grounding: Optional[GroundingSettings] = None,
    excluded_works: Optional[Mapping[str, Sequence[Mapping[str, str]]]] = None,
) -> Tuple[Path, List[Dict[str, Any]]]:
    """Run one real session per example, for each selected SkillSet.

    One sealed runtime and one session per example, assembled fresh and
    removed afterwards unless ``keep_runtime``. A failure on one example is
    recorded and the run continues: a single malformed output should not cost
    the whole batch, and the failures are as interesting as the successes.

    Versions come from the checklist's ``version-manifest.yaml``. ``unpin``
    varies one or more of those pins, producing one SkillSet per combination;
    each gets its own arm directory named after what it changed, so two
    versions of one skill can be scored against the same gold with the same
    shared ``eval-manifest.json``.

    ``assembly`` is ``"closure"`` by default: each session holds the entry
    point and what its pinned prose reaches, and nothing else. ``"all"``
    assembles every skill of the checklist, as runs before exp-03 did.

    Every run writes ``<root>/<arm>/rep-NN/<example>/``, with no exception for
    a single arm or a single replicate: one shape means one reader, and a run
    that later wants replicates never has to relocate the one it has.

    ``concurrency`` is how many sessions run at once. 1 -- the default -- runs
    them one after another, as every run before 2026-10-07 did. Above 1,
    sessions run in a pool of that many workers; the report keeps the
    sequential order. Each session records the concurrency it ran at in its
    ``tool_audit.json``, because wall time and prompt-cache hits depend on it.

    ``retry_failed`` False leaves a session that failed -- one with
    ``intermediates/failure.json`` and no prediction -- as it is, so that
    extending a run does not quietly turn a recorded failure into a success.
    A failure to reach the API is ``transient`` and always rerun; ``force``
    reruns any.

    ``web`` grants each session the network capabilities it names (none by
    default; a skill's ``needs: [pubmed]`` still grants PubMed). With
    ``"grounding"``, ``excluded_works`` is required: each example, or the
    manuscript folder it sits in, mapped to the works its sessions must not
    read (``{"title": ..., "doi": ...}``; an empty list for none, on
    purpose). An example missing from it stops the run before anything
    starts: a session must not search the web unprotected by accident.
    ``grounding`` holds the rest of what grounding is searched with
    (withhold or flag, blocked domains, the cap, the server's settings);
    one grounding server serves the run, as one PubMed server does.

    Returns:
        ``(run root, per-example report)``. The root holds one directory per
        arm, each holding one per replicate; scoring is pointed at a leaf.
    """
    # The runtime is always named; there is no default. Checked first, so a
    # run with none fails before anything is read or assembled.
    get_host(provider)
    if replicates < 1:
        raise ValueError(f"replicates must be at least one, got {replicates}")
    if concurrency < 1:
        raise ValueError(f"concurrency must be at least one, got {concurrency}")
    if approve_tools and concurrency > 1:
        # The approver asks at the terminal, one call at a time; concurrent
        # sessions would interleave their questions.
        raise ValueError("approve_tools needs concurrency 1")

    check_dir = resolve_check_dir(checklist, check)
    checklist_dir = check_dir.parent
    benchmark = _read_json(check_dir / "benchmark.json")
    check_name = benchmark.get("name", check)

    wanted = list(examples) if examples else list(benchmark.get("examples") or [])
    if limit is not None:
        wanted = wanted[:limit]
    if not wanted:
        raise ValueError(f"No examples to run for {check_name}")
    grounding_for = _grounding_per_example(web, grounding, excluded_works, wanted)

    skills = validate_skills(checklist_dir)
    pins = checklist_pins(checklist_dir)
    if pins is None:
        pins = {name: s.version for name, s in select_versions(skills).items()}
    else:
        validate_version_manifest(skills, pins, checklist_dir)

    skill_sets = expand_skill_sets(
        skills, pins, dict(unpin or {}),
        warn_above=AGENTIC_SKILLSET_WARN_THRESHOLD,
    )
    model = resolve_model(checklist_dir, provider, model)
    defaults = load_model_defaults(checklist_dir).session
    root_dir = Path(output or default_predictions_dir(checklist, check, model))
    approver = interactive_approver() if approve_tools else None

    # One unit per session, in the order a sequential run takes them. Every
    # axis is a directory, with no exception for the degenerate case: a run
    # that later wants replicates must not have to relocate the one it has.
    units = [
        (skill_set, skill_set.label(pins), skill_set.pins, replicate,
         root_dir / skill_set.label(pins) / f"rep-{replicate:02d}", example)
        for skill_set in skill_sets
        for replicate in range(replicates)
        for example in wanted
    ]

    def run_one(unit) -> Dict[str, Any]:
        """One session: skipped if done, else run, recorded, never raised."""
        skill_set, label, versions, replicate, predictions_dir, relative_source_path = unit
        entry: Dict[str, Any] = {
            "example": relative_source_path,
            "skill_set": skill_set.digest,
            "label": label,
            "replicate": replicate,
        }
        done = (
            predictions_dir / relative_source_path / PREDICTION_FILENAME
        )
        if done.is_file() and not force:
            # Resumability is not a convenience at this size: a full
            # experiment is thousands of sessions and hours long, so an
            # interruption must cost what it interrupted and not the
            # whole run. `force` is how a deliberate rerun says so.
            logger.info(
                "Skipping %s on %s [%s rep-%02d]: already has a "
                "prediction",
                check_name, relative_source_path, label, replicate,
            )
            entry["status"] = "skipped"
            return entry
        failed_before = (predictions_dir / relative_source_path
                         / INTERMEDIATES_DIRNAME / FAILURE_FILENAME)
        if (failed_before.is_file() and not retry_failed and not force
                and not json.loads(failed_before.read_text(encoding="utf-8")).get("transient")):
            logger.info(
                "Skipping %s on %s [%s rep-%02d]: failed before, and kept as "
                "a failure", check_name, relative_source_path, label, replicate,
            )
            entry["status"] = "skipped"
            return entry
        logger.info(
            "Running %s on %s [%s]", check_name, relative_source_path, label
        )
        try:
            with runtime_session(
                checklist_dir, check,
                example_content(checklist, check, relative_source_path),
                parent=resolve_agentic_runtime_root(),
                keep=keep_runtime, pins=versions, assembly=assembly,
                provider=provider, web=tuple(web),
                grounding=grounding_for.get(relative_source_path),
            ) as layout:
                try:
                    options = effective_session_options(
                        layout, skills, defaults=defaults
                    )
                    options["model"] = model
                    client = session_client(provider)
                    prediction, recorder, audit = asyncio.run(
                        run_session(
                            layout,
                            versions=versions,
                            approver=approver,
                            options=options,
                            client=client,
                            provider=provider,
                            servers=_servers_for(layout, pubmed, grounding_server),
                        )
                    )
                    # The file-production contract is gone with the write
                    # tool: nothing the session does touches the filesystem.
                    # What that check protected -- a shared skill that was
                    # declared but never fired -- is answered by the hop
                    # trace below, which reads the session's own tool calls
                    # and needs no artifact to exist.
                    entry["hops"] = compare_declared_and_observed(
                        checklist_dir, check, recorder.invoked, pins=versions
                    )
                    entry["tools"] = audit.summary()
                    entry["reported_tools"] = audit.session_info.get("tools")
                    # What this session spent, so a caller can total a run
                    # without reopening every sidecar.
                    if audit.usage:
                        entry["usage"] = dict(audit.usage)
                    _write_prediction(
                        predictions_dir,
                        relative_source_path,
                        prediction,
                        recorder.entries,
                        skill_set,
                        arm=label,
                        replicate=replicate,
                        assembled=runtime_skill_set(layout, versions),
                        assembly=assembly,
                    )
                    # How many sessions ran at once: wall time and prompt-cache
                    # hits depend on it, so time and cost are comparable only
                    # between runs that share it.
                    audit.note_session({**audit.session_info, "concurrency": concurrency})
                    _copy_sidecar(
                        audit.path,
                        predictions_dir / relative_source_path
                        / INTERMEDIATES_DIRNAME / TOOL_AUDIT_FILENAME,
                    )
                    # Our servers' records of the session's calls.
                    for record in (PUBMED_RECORD_FILENAME, GROUNDING.record_file):
                        _copy_sidecar(
                            audit.path.parent / record,
                            predictions_dir / relative_source_path
                            / INTERMEDIATES_DIRNAME / record,
                        )
                    entry["status"] = "ok"
                except Exception as exc:
                    # The session's own record of what it did lives in the
                    # runtime, which is removed on the way out; keep it, so
                    # a failure can be read like any other session.
                    _keep_failed_session(
                        layout, predictions_dir / relative_source_path, exc,
                        concurrency=concurrency,
                    )
                    raise
        except Exception as exc:  # noqa: BLE001 - one example must not end the run
            logger.error("%s failed: %s", relative_source_path, exc)
            entry["status"] = "failed"
            entry["error"] = str(exc)
            # ...but an account that cannot run this session cannot run the
            # next one either; the caller stops the run on this flag.
            entry["account_error"] = is_account_error(exc) or is_connection_error(exc)
        return entry

    def stop(entry: Dict[str, Any], done: List[Dict[str, Any]]) -> None:
        logger.error(
            "Stopping the run: %s failed on the account or the connection, and every later session "
            "would fail the same way. Predictions written so far are kept; "
            "rerun to resume.",
            entry["example"],
        )
        raise RunAborted(entry.get("error", ""), done)

    pubmed = _RunPubMed()
    grounding_server = _RunGrounding()
    try:
        return _run_units(units, run_one, concurrency, stop, skill_sets, root_dir)
    finally:
        pubmed.stop()
        grounding_server.stop()


def _run_units(units, run_one, concurrency, stop, skill_sets, root_dir):
    """Run the sessions, one after another or in a pool, in report order."""
    report: List[Dict[str, Any]] = []
    if concurrency == 1:
        for unit in units:
            entry = run_one(unit)
            report.append(entry)
            if entry.pop("account_error", False):
                stop(entry, report)
    else:
        # Sessions are independent -- each assembles its own runtime in its own
        # temporary directory and writes its own prediction -- so several can
        # run at once. Each worker thread runs its session's event loop with
        # asyncio.run, exactly as the sequential path does.
        results: Dict[int, Dict[str, Any]] = {}
        aborted: Optional[Dict[str, Any]] = None
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = {pool.submit(run_one, unit): i for i, unit in enumerate(units)}
            for future in as_completed(futures):
                if future.cancelled():
                    # Dropped after an account error: it never ran.
                    continue
                entry = future.result()
                results[futures[future]] = entry
                if entry.pop("account_error", False) and aborted is None:
                    aborted = entry
                    # Sessions not yet started are dropped; those running
                    # finish and keep what they write.
                    for pending in futures:
                        pending.cancel()
        report = [results[i] for i in sorted(results)]
        if aborted is not None:
            stop(aborted, report)

    ok = sum(1 for e in report if e["status"] == "ok")
    logger.info(
        "Completed %d/%d session(s) over %d SkillSet(s); predictions in %s",
        ok, len(report), len(skill_sets), root_dir,
    )
    return root_dir, report








FAILURE_FILENAME = "failure.json"


def _keep_failed_session(layout, example_dir: Path, exc: Exception, *, concurrency: int) -> None:
    """Copy a failed session's trace and audit out of its runtime, with the error.

    Written beside where the prediction would have been, under
    ``intermediates/``; there is no ``prediction.json``, so a rerun still runs
    the session (and overwrites these). Best effort: a failure to keep the
    record must not hide the session's own failure.
    """
    try:
        source = layout.artifacts_root / INTERMEDIATES_DIRNAME
        target = example_dir / INTERMEDIATES_DIRNAME
        for name in (SKILL_TRACE_FILENAME, TOOL_AUDIT_FILENAME, PUBMED_RECORD_FILENAME, GROUNDING.record_file):
            _copy_sidecar(source / name, target / name)
        audit_path = target / TOOL_AUDIT_FILENAME
        if audit_path.is_file():
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            audit["session"] = {**(audit.get("session") or {}), "concurrency": concurrency}
            audit_path.write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n",
                                  encoding="utf-8")
        target.mkdir(parents=True, exist_ok=True)
        (target / FAILURE_FILENAME).write_text(
            json.dumps({"error": str(exc), "type": type(exc).__name__,
                        # The harness's outcome, the same on every provider:
                        # no_answer or invalid_answer, and why.
                        "outcome": getattr(exc, "outcome", None),
                        "reason": getattr(exc, "reason", None),
                        # Not the model's doing: rerun even when failures are kept.
                        "transient": is_connection_error(exc)}, indent=2,
                       ensure_ascii=False) + "\n", encoding="utf-8")
    except Exception as keep_error:  # noqa: BLE001
        logger.warning("could not keep the failed session's record: %s", keep_error)


#: Where the run's PubMed server caches NCBI's answers, across runs.
PUBMED_CACHE_DIR = CACHE_DIR / "pubmed"


class _RunPubMed:
    """One PubMed server for the whole run, started when the first session
    granted PubMed needs it, shared by every worker, stopped at the end
    (pan-provider plan, Milestone 6): NCBI's rate limit is per key, so 38
    sessions must share one server's limiter, not start 38 of their own."""

    def __init__(self, cache_dir: Path = PUBMED_CACHE_DIR):
        self.cache_dir = cache_dir
        self._server = None
        self._lock = threading.Lock()

    def for_layout(self, layout) -> Optional[Any]:
        if "pubmed" not in getattr(layout, "web", ()):
            return None
        with self._lock:
            if self._server is None:
                from mmqc_harness.mcp_servers.pubmed import pubmed_server

                self.cache_dir.mkdir(parents=True, exist_ok=True)
                self._server = pubmed_server(cache_dir=self.cache_dir).start()
                logger.info("PubMed server for this run at %s (cache %s)", self._server.url, self.cache_dir)
            return self._server

    def stop(self) -> None:
        with self._lock:
            if self._server is not None:
                self._server.stop()
                self._server = None


#: Where the run's grounding server caches its answers, across runs.
GROUNDING_CACHE_DIR = CACHE_DIR / "grounding"


class _RunGrounding:
    """One grounding server for the whole run, as for PubMed: it holds the
    run's limit on requests at once and its budget. Started by the first
    session granted grounding, with that session's server settings (the
    same for every session of a run); stopped at the end."""

    def __init__(self, cache_dir: Path = GROUNDING_CACHE_DIR):
        self.cache_dir = cache_dir
        self._server = None
        self._lock = threading.Lock()

    def for_layout(self, layout) -> Optional[Any]:
        if "grounding" not in getattr(layout, "web", ()):
            return None
        with self._lock:
            if self._server is None:
                from mmqc_harness.mcp_servers.grounding import grounding_server

                self.cache_dir.mkdir(parents=True, exist_ok=True)
                self._server = grounding_server(
                    cache_dir=self.cache_dir, **GROUNDING.process_settings(layout)).start()
                logger.info("Grounding server for this run at %s (cache %s)", self._server.url, self.cache_dir)
            return self._server

    def stop(self) -> None:
        with self._lock:
            if self._server is not None:
                self._server.stop()
                self._server = None


def _servers_for(layout, pubmed: "_RunPubMed", grounding: _RunGrounding) -> Dict[str, Any]:
    """The run's servers a session is granted, by name."""
    found = {"pubmed": pubmed.for_layout(layout), "grounding": grounding.for_layout(layout)}
    return {name: server for name, server in found.items() if server is not None}


def load_excluded_works(path: Path) -> Dict[str, List[Dict[str, str]]]:
    """A caller's excluded works, from YAML or JSON: each example, or the
    manuscript folder it sits in, mapped to a list of ``{title, doi}``.

    Raises:
        ValueError: If the file is not such a mapping.
    """
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(
        isinstance(works, list) and all(isinstance(w, dict) for w in works) for works in data.values()
    ):
        raise ValueError(f"{path}: excluded works map each example to a list of {{title, doi}}")
    return {str(example): [dict(w) for w in works] for example, works in data.items()}


def _works_of(excluded_works: Mapping[str, Sequence[Mapping[str, str]]], example: str):
    """An example's excluded works: its own entry, or its manuscript's (the
    first folder of its path); ``None`` if it has neither."""
    for key in (example, example.split("/", 1)[0]):
        if key in excluded_works:
            return excluded_works[key]
    return None


def _grounding_per_example(
    web: Sequence[str],
    grounding: Optional[GroundingSettings],
    excluded_works: Optional[Mapping[str, Sequence[Mapping[str, str]]]],
    examples: Sequence[str],
) -> Dict[str, GroundingSettings]:
    """Each example's grounding settings: the caller's, with the example's
    excluded works. Checked for every example before any session starts.

    Raises:
        ValueError: If grounding settings come without ``"grounding"`` in
            ``web``; or if grounding is granted without ``excluded_works``,
            or an example has no entry in it; or if a setting is one the
            server would refuse.
    """
    if "grounding" not in web:
        if grounding is not None or excluded_works is not None:
            raise ValueError("grounding= and excluded_works= need web to grant 'grounding'")
        return {}
    if excluded_works is None:
        raise ValueError(
            "A run granted grounding needs excluded_works (--excluded-works): each example's "
            "own manuscript, so that its sessions cannot read it on the web"
        )
    base = grounding or GroundingSettings()
    if base.excluded_works:
        raise ValueError("Give the excluded works per example, in excluded_works, not in grounding=")
    missing = [example for example in examples if _works_of(excluded_works, example) is None]
    if missing:
        raise ValueError(
            f"No excluded works for {len(missing)} example(s): {', '.join(missing[:5])}"
            f"{' ...' if len(missing) > 5 else ''}. Add each (an empty list for none, on purpose)."
        )
    per_example = {}
    for example in examples:
        settings = dataclasses.replace(base, excluded_works=tuple(_works_of(excluded_works, example)))
        settings.resolved()  # refuse now what assembly would refuse later
        per_example[example] = settings
    return per_example


def _copy_sidecar(source: Path, destination: Path) -> None:
    if source.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
