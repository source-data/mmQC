"""Running one session against an assembled runtime, and watching what it did.

The session is given the runtime, the entry point and the example's content,
and nothing else. Every assembled skill's description is loaded and the runner
preselects nothing, so which skills fire has to be found by the agent -- that
trace is the instrument, which is why the audit log and the skill trace are
written on every call rather than only on success.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import (
    Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set,
    Tuple, Union,
)

import yaml

from mmqc_harness.hosts import PROVIDERS, get_host, import_sdk
from mmqc_harness.pinning import checklist_pins
from mmqc_harness.render import image_fingerprints
from mmqc_harness.servers import PUBMED, OurServer, our_server, our_servers_in
from mmqc_harness.grant import grant_for
from mmqc_harness.runtime import (
    ASSEMBLY_CLOSURE,
    DEFAULT_ORIENTATION_SOURCE,
    ExampleContent,
    RuntimeLayout,
    _leaf_schema,
    assemble_runtime,
    default_orientation,
    ours_only,
    session_options,
)
from mmqc_harness.skills import (
    _FRONTMATTER,
    SKILL_TOOL,
    load_skills,
    select_versions,
)

#: Directory of debug sidecars beside each prediction, and the scratch
#: directory the harness writes them into during a run.
INTERMEDIATES_DIRNAME = "intermediates"

#: Name of the file holding one example's final leaf JSON.
PREDICTION_FILENAME = "prediction.json"

#: Tool inputs longer than this are recorded by shape rather than in full.
#:
#: The one that matters is the structured answer: the session passes it back
#: as a tool input, so the audit was storing a verbatim second copy of the
#: file sitting next to it. That was 3.9 KB of a 7 KB audit -- more than half
#: of every committed run -- against a 0.25 KB skill trace that is the thing
#: the experiments actually measure.
#:
#: A size rule rather than a check on the tool's name, because the name comes
#: from the SDK and a rename would silently restore the duplication.
AUDIT_INPUT_MAX_BYTES = 1024

#: Sidecars written beside every prediction.
SKILL_TRACE_FILENAME = "skill_trace.json"
TOOL_AUDIT_FILENAME = "tool_audit.json"
#: Our PubMed server's record of the session's calls, beside the trace. Each
#: server of ours has its own (:attr:`mmqc_harness.servers.OurServer.record_file`).
PUBMED_RECORD_FILENAME = PUBMED.record_file
SKILL_SET_FILENAME = "skill_set.json"

__all__ = [
    "run_session",
    "AnswerFailure",
    "STRUCTURED_OUTPUT_FAILED",
    "runtime_session",
    "session_client",
    "PROVIDERS",
    "SkillTraceRecorder",
    "ToolAuditLog",
    "make_pretooluse_hook",
    "interactive_approver",
    "validate_against_schema",
    "compare_declared_and_observed",
    "load_skill_file",
    "INTERMEDIATES_DIRNAME",
    "PREDICTION_FILENAME",
    "SKILL_TRACE_FILENAME",
    "PUBMED_RECORD_FILENAME",
    "TOOL_AUDIT_FILENAME",
    "SKILL_SET_FILENAME",
]

logger = logging.getLogger(__name__)


@contextlib.contextmanager
def runtime_session(
    checklist_dir: Path,
    check: str,
    content: ExampleContent,
    *,
    root: Optional[Path] = None,
    parent: Optional[Path] = None,
    keep: bool = False,
    pins: Optional[Mapping[str, str]] = None,
    assembly: str = ASSEMBLY_CLOSURE,
    orientation: Optional[Path] = None,
    instruction: Optional[str] = None,
    web: Union[bool, Iterable[str]] = False,
    provider: Optional[str] = None,
    date_limit: Optional[str] = None,
    grounding: Optional[Any] = None,
    server_skills: bool = True,
    builtin_skill_first: bool = True,
) -> Iterator[RuntimeLayout]:
    """Assemble a runtime, yield it, and remove it afterwards.

    The runtime is removed even when the body raises, because the common
    reason for raising is a failed session and leaving gold-derived
    intermediates behind is exactly what the sealed runtime exists to avoid.
    ``keep=True`` preserves it for debugging, including after a failure --
    which is when it is most wanted.
    """
    layout = assemble_runtime(
        checklist_dir, check, content, root=root, parent=parent, pins=pins,
        assembly=assembly, orientation=orientation, instruction=instruction,
        web=web, provider=provider, date_limit=date_limit, grounding=grounding,
        server_skills=server_skills, builtin_skill_first=builtin_skill_first,
    )
    try:
        yield layout
    finally:
        if keep:
            logger.info("Keeping runtime at %s", layout.root)
        else:
            shutil.rmtree(layout.root, ignore_errors=True)


def validate_against_schema(payload: Any, schema: Mapping[str, Any]) -> None:
    """Raise if ``payload`` does not satisfy ``schema``.

    Raises:
        ValueError: With every validation error, not just the first, so a
            malformed prediction can be fixed in one pass.
    """
    import jsonschema

    validator = jsonschema.Draft7Validator(schema)
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        detail = "; ".join(
            f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}"
            for e in errors
        )
        raise ValueError(f"Output does not match the schema: {detail}")


class SkillTraceRecorder:
    """Records ``Skill`` invocations as they happen.

    This is the milestone's primary instrument -- the only evidence that the
    prose actually reached the intended skill -- so it is deliberately dumb:
    it records what the SDK reports about a tool call and nothing else. It
    never parses transcript JSONL and never infers a call from agent prose,
    because an inferred trace would be indistinguishable from a wish.

    Entries are appended to disk as calls occur, so a session that fails
    halfway still leaves the record of how far it got. That is usually the
    session whose trace matters most.
    """

    def __init__(
        self,
        path: Path,
        versions: Mapping[str, str],
        skill_tools: Sequence[str] = (SKILL_TOOL,),
    ):
        """``skill_tools``: the names of the tools that load a skill on this
        host (``Skill``; ``load_skill`` for ADK's ``SkillToolset``)."""
        self.path = Path(path)
        self._versions = dict(versions)
        self._skill_tools = frozenset(skill_tools)
        self.entries: List[Dict[str, Any]] = []
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._flush()

    def record(self, tool_name: str, tool_input: Any, tool_use_id: Any) -> None:
        """Record one tool call if it loads a skill."""
        if tool_name not in self._skill_tools:
            return
        name = None
        if isinstance(tool_input, Mapping):
            for key in ("name", "skill", "skill_name", "command"):
                value = tool_input.get(key)
                if isinstance(value, str) and value:
                    name = value.lstrip("/")
                    break
        self.entries.append(
            {
                "skill": name,
                "version": self._versions.get(name),
                "tool_input": tool_input,
                "tool_use_id": tool_use_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "source": "hook",
            }
        )
        self._flush()

    def _flush(self) -> None:
        self.path.write_text(
            json.dumps(self.entries, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    @property
    def invoked(self) -> List[str]:
        return [e["skill"] for e in self.entries if e["skill"]]


def compare_declared_and_observed(
    checklist_dir: Path,
    check: str,
    observed: Sequence[str],
    *,
    pins: Optional[Mapping[str, str]] = None,
) -> Dict[str, List[str]]:
    """Report declared hops against the ones that actually fired.

    Diagnostic only, never enforcement. A declared hop that never fired is a
    prompt-authoring problem to fix in the skill text; it is emphatically not
    something the runner should paper over by calling the skill itself, which
    would make the trace a record of our control flow instead of the agent's.

    ``pins`` must name the version that actually ran. Without it this falls
    back to the checklist manifest, and only then to the highest version --
    comparing a ``v1`` session against ``v2``'s declared hops would invent
    both missing and extra hops out of nothing, in exactly the unpinned
    comparison this diagnostic exists to inform.
    """
    skills = load_skills(checklist_dir)
    if pins is None:
        pins = checklist_pins(checklist_dir)
    declared = set(select_versions(skills, pins)[check].requires)
    seen = set(observed)
    return {
        "declared": sorted(declared),
        "observed": sorted(seen),
        "declared_not_observed": sorted(declared - seen),
        "observed_not_declared": sorted(seen - declared),
    }


def session_client(provider: str):
    """The ``client`` that runs a session on ``provider``.

    There is no default provider: the caller always names it.

    Raises:
        ValueError: If ``provider`` is missing or not one of
            :data:`PROVIDERS`.
    """
    return get_host(provider).load_client()


def _session_message(layout: RuntimeLayout) -> List[Dict[str, Any]]:
    """The request handed to the session: an instruction, then the content.

    It names the entry point and does **not** name the entry point's
    dependencies or order them: reaching them is the agent's job, and
    supplying a closure here would make the trace a measurement of this
    string rather than of the skills' prose.

    The example's content follows the instruction rather than waiting in a
    file. A session cannot fail to fetch what it was already given, which is
    why the gate that used to check is gone -- and why the session has no
    file tool left to fetch anything with.

    The instruction's wording was settled at assembly: mmQC's by default, or
    the caller's own.
    """
    instruction = {"kind": "text", "text": layout.instruction}
    return [instruction, *(dict(part) for part in layout.input_parts)]


def _extract_result_text(message: Any) -> Optional[str]:
    """The session's final structured answer, if this message carries one.

    Tolerant of object and mapping shapes so a fake client can be a plain
    dict, like the other extractors here.
    """
    if isinstance(message, Mapping):
        value = message.get("result")
    else:
        value = getattr(message, "result", None)
    return value if isinstance(value, str) else None


def _extract_session_info(message: Any) -> Optional[Dict[str, Any]]:
    """Pull the SDK's startup report out of the `init` system message.

    That message carries the tool set and skills the session actually got,
    which is the evidence human gate 3B asks for and the only place it
    exists. Tolerant of object and mapping shapes so a fake client can supply
    a plain dict.
    """
    def get(obj, key):
        if isinstance(obj, Mapping):
            return obj.get(key)
        return getattr(obj, key, None)

    if get(message, "subtype") != "init":
        return None
    data = get(message, "data")
    source = data if isinstance(data, Mapping) else message
    return {
        key: get(source, key)
        for key in (
            "tools", "skills", "model", "reasoning_effort", "permissionMode", "cwd",
            # "configured" when the host reports what it set up because its
            # SDK cannot report what the session got.
            "source",
        )
        if get(source, key) is not None
    }


def _extract_turn(message: Any) -> Optional[Dict[str, Any]]:
    """The model behind one assistant message, and whether a subagent sent it.

    A session can change model mid-run: Claude Code re-runs a request its
    safety classifier flags on a fallback model and continues there
    (code.claude.com/docs/en/model-config, "Automatic model fallback"). The
    result's ``model_usage`` says how much each model did; this says when.
    """
    def get(obj, key):
        if isinstance(obj, Mapping):
            return obj.get(key)
        return getattr(obj, key, None)

    if get(message, "subtype") is not None or get(message, "content") is None:
        return None
    model = get(message, "model")
    if not model:
        return None
    turn = {"model": model, "parent_tool_use_id": get(message, "parent_tool_use_id"),
            "message_id": get(message, "message_id"), "stop_reason": get(message, "stop_reason")}
    usage = get(message, "usage")
    if isinstance(usage, Mapping):
        # This turn's own tokens, where the runtime reports them (the session
        # totals are in the result), so a context's growth can be plotted.
        turn["usage"] = dict(usage)
    error = get(message, "error")
    if error is not None:
        turn["error"] = str(error)
    return turn


def _extract_event(message: Any) -> Optional[Dict[str, Any]]:
    """A system message other than ``init``, kept short: where a fallback
    notice, if the CLI sends one, would appear."""
    def get(obj, key):
        if isinstance(obj, Mapping):
            return obj.get(key)
        return getattr(obj, key, None)

    subtype = get(message, "subtype")
    data = get(message, "data")
    if subtype in (None, "init") or data is None or get(message, "total_cost_usd") is not None:
        return None
    return {"subtype": subtype, "data": json.dumps(data, default=str)[:500]}


def _extract_usage(message: Any) -> Optional[Dict[str, Any]]:
    """Pull cost, turns and token usage out of the SDK's result message.

    The SDK reports all of it and the harness was keeping only `result`. It
    is the only place the numbers exist: a provider bills per call, and
    nothing downstream can reconstruct what a session spent.

    ``model_usage`` is the CLI's per-model breakdown, keyed by the model that
    answered (with its ``canonicalModel`` where an alias resolved): the only
    record of which model ran, beside the one requested.
    """
    def get(obj, key):
        if isinstance(obj, Mapping):
            return obj.get(key)
        return getattr(obj, key, None)

    fields = ("total_cost_usd", "num_turns", "duration_ms", "usage", "model_usage",
              "stop_reason", "terminal_reason")
    captured = {key: get(message, key) for key in fields}
    if all(value is None for value in captured.values()):
        return None
    # The end record's subtype (``success``, ``error_max_turns``,
    # :data:`STRUCTURED_OUTPUT_FAILED`): how the session ended, in the
    # SDK's words.
    captured["subtype"] = get(message, "subtype")
    return {key: value for key, value in captured.items() if value is not None}


def _extract_tool_calls(message: Any) -> Iterator[Tuple[str, Any, Any]]:
    """Yield ``(tool_name, tool_input, tool_use_id)`` from an SDK message.

    Tolerant of both object and mapping shapes so a fake client can be a
    plain dict and the real SDK's dataclasses work unchanged.
    """
    content = None
    if isinstance(message, Mapping):
        content = message.get("content")
    else:
        content = getattr(message, "content", None)
    if not isinstance(content, (list, tuple)):
        return
    for block in content:
        if isinstance(block, Mapping):
            name = block.get("name")
            payload = block.get("input")
            use_id = block.get("id")
        else:
            name = getattr(block, "name", None)
            payload = getattr(block, "input", None)
            use_id = getattr(block, "id", None)
        if isinstance(name, str):
            yield name, payload, use_id


#: The end record's ``subtype`` when the SDK's own constraint on the answer
#: gave up: the Claude Agent SDK's name for it, which every host uses.
STRUCTURED_OUTPUT_FAILED = "error_max_structured_output_retries"


class AnswerFailure(ValueError):
    """A session that ended without a usable answer, the same on every host.

    Two outcomes, beside an answer:

    * ``"no_answer"``: the session ended without one (``reason`` is the
      host's ``terminal_reason``, such as ``max_turns``);
    * ``"invalid_answer"``: it answered, but not with what the schema asks
      for. ``reason`` is ``"not_json"`` (prose, a fenced block),
      ``"schema"`` (JSON that fails the schema; the prediction is written
      first, so it can be inspected) or ``"constraint"`` (the SDK's own
      structured output gave up).

    A ``ValueError``, as before, so callers that caught that still do. The
    outcome is in the audit too, under ``outcome``.
    """

    NO_ANSWER = "no_answer"
    INVALID_ANSWER = "invalid_answer"

    def __init__(self, message: str, *, outcome: str, reason: Optional[str] = None):
        super().__init__(message)
        self.outcome = outcome
        self.reason = reason

    def record(self) -> Dict[str, Any]:
        """The outcome as the audit keeps it."""
        return {"outcome": self.outcome, "reason": self.reason, "detail": str(self)[:500]}


def _answer_failure(audit: "ToolAuditLog", message: str, *, outcome: str,
                    reason: Optional[str]) -> AnswerFailure:
    failure = AnswerFailure(message, outcome=outcome, reason=reason)
    audit.note_outcome(failure.record())
    return failure


def _server_class(server: OurServer) -> Any:
    """A server of ours' manager, imported under the harness's import lock.

    The server's package imports the MCP SDK, which threads must not import
    together (:func:`mmqc_harness.hosts.import_sdk`).
    """
    import_sdk(
        (server.manager.partition(":")[0],),
        provides=("mcp", "httpx"),
        hint=f"Our {server.title} server needs the MCP SDK: {server.requires}",
    )
    return server.manager_class()


def _pubmed_server_class() -> Any:
    """Our PubMed server's manager (:func:`_server_class`)."""
    return _server_class(PUBMED)


async def run_session(
    layout: RuntimeLayout,
    *,
    client=None,
    trace_path: Optional[Path] = None,
    versions: Optional[Mapping[str, str]] = None,
    audit_log: Optional[ToolAuditLog] = None,
    approver: Optional[Any] = None,
    options: Optional[Mapping[str, Any]] = None,
    provider: str,
    pubmed: Optional[Any] = None,
    servers: Optional[Mapping[str, Any]] = None,
) -> Tuple[Dict[str, Any], SkillTraceRecorder, ToolAuditLog]:
    """Run one session against an assembled runtime and return its output.

    The session is given the runtime, the entry point and the example, and
    nothing else. Every assembled skill's description is loaded -- the runner
    preselects nothing -- so the hops have to be found by the agent.

    ``provider`` names the runtime (:data:`PROVIDERS`), always: there is no
    default. ``options["model"]`` picks the model. ``client`` overrides the
    runtime's run function, for tests; ``provider`` is still required with
    it, because the checks that depend on the runtime (the CLI's document
    ceiling, the web grant) read it.

    ``servers`` are the run's servers of ours, by name
    (``{"pubmed": ..., "grounding": ...}``), each a running manager
    (:class:`mmqc_harness.mcp_servers.local.LocalServer`), for a session
    granted them: the host connects to each, naming the session and its
    controls in headers (for PubMed, its date limit). A server granted and
    not given is started for this session and stopped after it. Each
    server's record of the session's calls is copied beside the trace and
    the audit, under its own name (``pubmed.jsonl``). ``pubmed`` is
    ``servers={"pubmed": pubmed}``, as before.

    The prediction is read from the artifacts directory and **validated
    before it is returned**, so an invalid output fails before any caller can
    write it as a prediction.

    Raises:
        AnswerFailure: A ``ValueError``: the session ended without an
            answer, or answered with something that is not JSON or does not
            satisfy the leaf schema. Recorded in the audit under ``outcome``.
        ValueError: Before anything is sent, if
            a ``claude-sdk`` session carries a document and its documents
            and images together are over
            :data:`mmqc_harness.hosts.claude_sdk.MAX_DOCUMENT_BYTES`; or if
            the layout grants the web and the provider cannot carry it; or if
            ``provider`` is missing or unknown; or if the runtime carries the
            default orientation of another provider.
    """
    host = get_host(provider)
    # A default orientation names one host's skill tools: sent to another,
    # it would tell the model to call a tool it does not have.
    if layout.orientation_source.startswith(DEFAULT_ORIENTATION_SOURCE):
        expected = default_orientation(provider, servers=ours_only(layout.web))[1]
        if layout.orientation_source != expected:
            raise ValueError(
                f"The runtime's default orientation ({layout.orientation_source}) "
                f"is not {provider}'s ({expected}): assemble it with "
                f"provider={provider!r}"
            )
    intermediates = layout.artifacts_root / INTERMEDIATES_DIRNAME
    recorder = SkillTraceRecorder(
        trace_path or intermediates / SKILL_TRACE_FILENAME, versions or {},
        skill_tools=host.skill_tools,
    )
    audit = audit_log or ToolAuditLog(intermediates / TOOL_AUDIT_FILENAME)
    # Before anything is sent, so a session that fails still records what
    # the model was shown.
    audit.note_inputs(image_fingerprints(layout.input_parts, layout.root))
    # Each host's own limits, before anything is sent (the Claude CLI's
    # document ceiling).
    if host.check_before_sending is not None:
        host.check_before_sending(audit.inputs)
    audit.note_orientation(
        {"source": layout.orientation_source,
         "sha256": layout.orientation_sha256}
    )
    audit.note_instruction(
        {"source": layout.instruction_source,
         "sha256": layout.instruction_sha256}
    )
    audit.note_web(layout.web)
    # What the session may use, which the host translates; refused here if
    # the host cannot carry it, since the session would run without it,
    # silently.
    grant = grant_for(layout)
    audit.note_grant(grant.record())
    host.check_grant(grant)
    run = client or host.load_client()
    options = dict(options if options is not None else session_options(layout))
    # Beside the options, not in them: `session_options` is what the cache
    # key hashes, and the grant is derived from the same layout.
    options["grant"] = grant
    if grant.builtin_skill_first:
        # One reminder per server, each for its own skills and calls.
        for ours in our_servers_in(grant.servers):
            names = [s["name"] for s in grant.builtin_skills if s.get("source") == f"server:{ours.name}"]
            if names:
                approver = builtin_skill_first_approver(names, host.skill_tools, approver, server=ours.name)
    options["hooks"] = {
        "PreToolUse": [
            make_pretooluse_hook(audit, approver)
        ]
    }

    given = dict(servers or {})
    if pubmed is not None:
        given.setdefault("pubmed", pubmed)
    session_name = layout.root.name
    connected: List[Tuple[OurServer, Any]] = []
    own: List[Any] = []
    try:
        for ours in our_servers_in(grant.servers):
            server = given.get(ours.name)
            if server is None:
                # A single session gets a server of its own (gate 5A).
                server = await asyncio.to_thread(_server_class(ours)(**ours.process_settings(layout)).start)
                own.append(server)
            elif not server.running:
                raise ValueError(f"The {ours.title} server given to run_session is not running")
            elif ours.mismatch(server, layout):
                # The session's cache key names what it was assembled for.
                raise ValueError(
                    f"The {ours.title} server given to run_session does not run as the session was "
                    f"assembled: {ours.mismatch(server, layout)}"
                )
            connected.append((ours, server))
    except BaseException:
        for server in own:
            await asyncio.to_thread(server.stop)
        raise
    if connected:
        options["mcp"] = {
            ours.name: {"url": server.url, "headers": ours.session_headers(server, session_name, layout)}
            for ours, server in connected
        }

    read_paths: Set[str] = set()
    result_text: Optional[str] = None
    try:
        async for message in run(_session_message(layout), options):
            info = _extract_session_info(message)
            if info:
                audit.note_session(info)
            spent = _extract_usage(message)
            if spent:
                audit.note_usage(spent)
            turn = _extract_turn(message)
            if turn:
                audit.note_turn(turn)
            event = _extract_event(message)
            if event:
                audit.note_event(event)
            result_text = _extract_result_text(message) or result_text
            for tool_name, tool_input, tool_use_id in _extract_tool_calls(message):
                recorder.record(tool_name, tool_input, tool_use_id)
                if tool_name == "Read" and isinstance(tool_input, Mapping):
                    read_paths.add(str(tool_input.get("file_path") or ""))
    finally:
        for ours, server in connected:
            server.copy_record(session_name, intermediates / ours.record_file)
        for server in own:
            await asyncio.to_thread(server.stop)

    # The structured result is the answer; the runner serialises it. Asking
    # the session to write the file made "forgot to write it" and "wrote
    # something that is not JSON" into failure modes of the measurement
    # rather than of the model's judgement. Every host ends the same way:
    # an answer, no answer, or an answer that is not what the schema asks.
    if audit.usage.get("subtype") == STRUCTURED_OUTPUT_FAILED:
        raise _answer_failure(
            audit,
            "The session's answer does not match the schema: the SDK's "
            "structured output gave up after its retries.",
            outcome=AnswerFailure.INVALID_ANSWER, reason="constraint",
        )
    if result_text is None:
        ended = audit.usage.get("terminal_reason")
        raise _answer_failure(
            audit,
            "The session returned no structured result: it ended without "
            f"answering (terminal reason: {ended or 'not reported'}).",
            outcome=AnswerFailure.NO_ANSWER, reason=ended,
        )
    try:
        prediction = json.loads(result_text)
    except json.JSONDecodeError as exc:
        # Documented behaviour: asked for something the schema cannot express,
        # the model explains itself in prose instead. That is a real outcome,
        # and the decode failure is how it is detected.
        raise _answer_failure(
            audit,
            f"The session's result is not JSON, which means it declined to "
            f"answer within the schema: {exc}. First 200 characters: "
            f"{result_text[:200]!r}",
            outcome=AnswerFailure.INVALID_ANSWER, reason="not_json",
        ) from exc
    output_path = layout.artifacts_root / PREDICTION_FILENAME
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(prediction, indent=2) + "\n", encoding="utf-8")
    try:
        validate_against_schema(prediction, _leaf_schema(layout))
    except ValueError as exc:
        raise _answer_failure(
            audit, str(exc), outcome=AnswerFailure.INVALID_ANSWER, reason="schema",
        ) from exc
    audit.note_outcome({"outcome": "answer", "reason": None, "detail": None})
    return prediction, recorder, audit




def _audit_input(tool_input: Any) -> Any:
    """One tool call's input, by shape when it is too big to keep whole.

    What the audit is for is *what was attempted* -- which tool, with what
    intent, allowed or denied. The full payload of a large input serves none
    of that, and for the structured answer it is a second copy of
    `prediction.json`. Shape is enough to tell the calls apart.
    """
    try:
        encoded = json.dumps(tool_input, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return {"elided": {"bytes": None, "keys": None}}
    if len(encoded) <= AUDIT_INPUT_MAX_BYTES:
        return tool_input
    return {
        "elided": {
            "bytes": len(encoded),
            "keys": sorted(tool_input) if isinstance(tool_input, Mapping) else None,
        }
    }


class ToolAuditLog:
    """Every tool call the session attempted, and what happened to it.

    The permission profile decides what is *allowed*; this records what was
    *attempted*. The two differ in the case that matters — a session trying to
    read outside the runtime is invisible in the profile and obvious here.

    Written to disk on every call, so a session that is interrupted or dies
    still leaves the record of what it tried.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: List[Dict[str, Any]] = []
        #: What the SDK reported about the session at startup, notably the
        #: tool set it actually granted. Human gate 3B asks for exactly this,
        #: diffed against our allowlist, and it is only available from a live
        #: session -- so it is captured here rather than inferred.
        self.session_info: Dict[str, Any] = {}
        #: What the session cost, from the SDK's result message: dollars,
        #: turns, wall time and token usage. Deciding how many replicates an
        #: experiment can afford is a question about cost, and a run that
        #: does not record it cannot answer it. Empty rather than zero when
        #: the provider reports nothing, so a free-looking run is
        #: distinguishable from an unreported one.
        self.usage: Dict[str, Any] = {}
        #: One entry per assistant message: the model that wrote it, and the
        #: subagent call it belongs to, if any. A message streamed in several
        #: parts is recorded once.
        self.turns: List[Dict[str, Any]] = []
        #: System messages other than init, truncated; capped.
        self.events: List[Dict[str, Any]] = []
        #: A fingerprint of each image sent to the model -- media type,
        #: size, dimensions, SHA-256 -- so what the model saw can be checked
        #: later without keeping the image.
        self.inputs: List[Dict[str, Any]] = []
        #: The session's standing instructions, the runtime's `CLAUDE.md`:
        #: where it came from (a path, or "default" for the harness's
        #: template) and its SHA-256.
        self.orientation: Dict[str, Any] = {}
        #: The text that opened the request: "default" or "caller", and its
        #: SHA-256. The text itself is on the layout.
        self.instruction: Dict[str, Any] = {}
        #: The network capabilities the session was granted (``web=``).
        self.web: List[str] = []
        #: What the session may use (:class:`mmqc_harness.grant.Grant`):
        #: skills, MCP servers and vendor tools granted, and whether the
        #: answer is held to a schema.
        self.grant: Dict[str, Any] = {}
        #: How the session ended, the same on every host: ``answer``,
        #: ``no_answer`` or ``invalid_answer``, with a reason
        #: (:class:`AnswerFailure`). Empty until it ends.
        self.outcome: Dict[str, Any] = {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._flush()

    def record(
        self,
        tool_name: str,
        tool_input: Any,
        tool_use_id: Any,
        decision: str,
        reason: str = "",
    ) -> None:
        self.entries.append(
            {
                "tool": tool_name,
                "input": _audit_input(tool_input),
                "tool_use_id": tool_use_id,
                "decision": decision,
                "reason": reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._flush()

    def _flush(self) -> None:
        self.path.write_text(
            json.dumps(
                {
                    "session": self.session_info,
                    "orientation": self.orientation,
                    "instruction": self.instruction,
                    "web": self.web,
                    "grant": self.grant,
                    "inputs": self.inputs,
                    "usage": self.usage,
                    "outcome": self.outcome,
                    "turns": self.turns,
                    "events": self.events,
                    "calls": self.entries,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    def note_inputs(self, fingerprints: Sequence[Mapping[str, Any]]) -> None:
        self.inputs = [dict(f) for f in fingerprints]
        self._flush()

    def note_orientation(self, info: Mapping[str, Any]) -> None:
        self.orientation = dict(info)
        self._flush()

    def note_instruction(self, info: Mapping[str, Any]) -> None:
        self.instruction = dict(info)
        self._flush()

    def note_web(self, granted: Sequence[str]) -> None:
        self.web = list(granted)
        self._flush()

    def note_session(self, info: Mapping[str, Any]) -> None:
        self.session_info = dict(info)
        self._flush()

    def note_usage(self, info: Mapping[str, Any]) -> None:
        self.usage = dict(info)
        self._flush()

    def note_grant(self, grant: Mapping[str, Any]) -> None:
        self.grant = dict(grant)
        self._flush()

    def note_outcome(self, outcome: Mapping[str, Any]) -> None:
        self.outcome = dict(outcome)
        self._flush()

    def note_turn(self, turn: Mapping[str, Any]) -> None:
        last = self.turns[-1] if self.turns else None
        if last and turn.get("message_id") and last.get("message_id") == turn.get("message_id"):
            if turn.get("stop_reason"):
                last["stop_reason"] = turn["stop_reason"]
            return
        self.turns.append(dict(turn))
        self._flush()

    def note_event(self, event: Mapping[str, Any]) -> None:
        if len(self.events) < 200:
            self.events.append(dict(event))
            self._flush()

    @property
    def denied(self) -> List[Dict[str, Any]]:
        return [e for e in self.entries if e["decision"] == "deny"]

    def summary(self) -> str:
        counts: Dict[str, int] = {}
        for entry in self.entries:
            key = f"{entry['tool']} ({entry['decision']})"
            counts[key] = counts.get(key, 0) + 1
        if not counts:
            return "no tool calls"
        return ", ".join(f"{k} x{v}" for k, v in sorted(counts.items()))


def make_pretooluse_hook(
    audit: ToolAuditLog,
    approver: Optional[Any] = None,
):
    """Build the ``PreToolUse`` hook: audit always, approval optionally.

    This is the answer to "how do we get more human input?" recorded at gate
    3B. It has to be a hook rather than a ``canUseTool`` callback, because the
    SDK never calls ``canUseTool`` under ``dontAsk`` and skips it for
    auto-approved tools in every mode -- so the calls most worth reviewing are
    exactly the ones it would never receive. A ``PreToolUse`` hook runs before
    every other step in every mode.

    ``approver`` is a callable ``(tool_name, tool_input) -> (bool, reason)``.
    Omit it for an unattended run: the audit still records everything, which
    is what makes a completed run reviewable after the fact.

    The hook only ever *narrows*: an approver can deny a call the profile
    allowed, and
    never allows one the profile denied -- a hook ``allow`` does not override
    a deny rule in the SDK's evaluation order, and relying on it to do so
    would put the containment boundary in two places.
    """

    async def hook(input_data, tool_use_id, context):  # noqa: ANN001
        payload = input_data if isinstance(input_data, Mapping) else {}
        tool_name = payload.get("tool_name") or ""
        tool_input = payload.get("tool_input") or {}
        use_id = payload.get("tool_use_id", tool_use_id)

        decision, reason = "allow", ""
        if approver is not None:
            approved, why = approver(tool_name, tool_input)
            if not approved:
                decision = "deny"
                reason = why or "denied by operator"

        audit.record(tool_name, tool_input, use_id, decision, reason)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }

    return hook


def _is_pubmed_call(tool_name: str) -> bool:
    return PUBMED.is_call(tool_name)


def builtin_skill_first_approver(
    skills: Sequence[str], skill_tools: Sequence[str], inner: Optional[Any] = None,
    *, server: str = "pubmed",
):
    """An approver that refuses the session's first call to ``server`` if
    none of its built-in ``skills`` has been loaded yet, saying which to load
    and with what tool; every later call runs, whether or not it was loaded
    (Thomas, 2026-12-14: once per session, not every time). ``inner``, the
    caller's approver or another server's, decides everything else, and is
    asked first: one approver per server, chained.
    """
    ours = our_server(server)
    state = {"loaded": False, "reminded": False}
    loader = skill_tools[0] if skill_tools else "Skill"

    def approve(tool_name: str, tool_input: Any) -> Tuple[bool, str]:
        if inner is not None:
            approved, why = inner(tool_name, tool_input)
            if not approved:
                return approved, why
        if tool_name in skill_tools and isinstance(tool_input, Mapping):
            named = {tool_input.get(k) for k in ("name", "skill", "skill_name", "command")}
            if named & set(skills):
                state["loaded"] = True
            return True, ""
        if ours.is_call(tool_name) and not state["loaded"] and not state["reminded"]:
            state["reminded"] = True
            names = ", ".join(f"`{s}`" for s in skills)
            return False, (
                f"Not run: load the {names} skill first, with `{loader}`. {ours.skill_purpose} "
                f"This reminder is given once; later {ours.title} calls run whether or not the "
                "skill is loaded."
            )
        return True, ""

    return approve


def interactive_approver(
    prompt_fn: Optional[Any] = None, out: Optional[Any] = None
):
    """An approver that asks a person before each tool call.

    Intended for the handful of supervised examples gate 4C authorises, not
    for a full benchmark: a run of 38 examples would ask hundreds of times.
    Answering ``a`` stops asking for that tool for the rest of the session,
    which keeps a supervised run finishable while still requiring a decision
    the first time each capability is used.
    """
    ask = prompt_fn or input
    stream = out or sys.stdout
    always: Set[str] = set()

    def approve(tool_name: str, tool_input: Any) -> Tuple[bool, str]:
        if tool_name in always:
            return True, ""
        detail = json.dumps(tool_input, ensure_ascii=False)
        if len(detail) > 300:
            detail = detail[:300] + "…"
        print(f"\n  tool: {tool_name}\n  input: {detail}", file=stream)
        answer = (ask("  allow? [y]es / [n]o / [a]lways: ") or "").strip().lower()
        if answer.startswith("a"):
            always.add(tool_name)
            return True, ""
        if answer.startswith("y"):
            return True, ""
        return False, "denied by operator"

    return approve


def load_skill_file(path: Path) -> Dict[str, str]:
    """Read an assembled SKILL.md, which has no version directory above it."""
    text = Path(path).read_text(encoding="utf-8")
    match = _FRONTMATTER.match(text)
    if match is None:
        raise ValueError(f"{path}: no YAML frontmatter")
    front = yaml.safe_load(match.group("yaml")) or {}
    return {
        "name": front.get("name", Path(path).parent.name),
        "description": " ".join(str(front.get("description", "")).split()),
        "body": match.group("body").strip(),
    }
