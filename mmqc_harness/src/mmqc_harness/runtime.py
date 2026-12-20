"""Assembling the sealed runtime for one example, and the session profile.

The runtime is a copy of one example's content -- byte-identical, minus
whatever the caller excludes -- plus exactly one version of every skill, and
nothing else: no evaluation contract, no gold, no sibling example, no link
back to the repository. `_assert_sealed` re-checks that on every assembly, in
production as well as in the tests, because the cost of a leak is a scored
run that quietly saw the answer.

Assembly knows nothing about where examples are stored or what kind they
are. The caller states the content as an :class:`ExampleContent`: mmQC's
benchmark from its example store, an application from its own data.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import (
    Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union,
)

from mmqc_harness.pinning import (
    SkillSet,
    SkillSetEntry,
    checklist_pins,
    validate_version_manifest,
)
from mmqc_harness.servers import OUR_SERVERS, PUBMED, GroundingSettings, our_servers_in
from mmqc_harness.skills import (
    SKILL_FILENAME,
    _read_json,
    Skill,
    call_closure,
    select_versions,
    validate_skills,
)

__all__ = [
    "ExampleContent",
    "RuntimeLayout",
    "assemble_runtime",
    "default_orientation",
    "session_options",
    "effective_session_options",
    "describe_permission_profile",
    "runtime_skill_set",
    "session_cache_key",
    "ASSEMBLY_CLOSURE",
    "ASSEMBLY_ALL",
    "_leaf_schema",
]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# The runtime's layout and the session's permission profile
# ---------------------------------------------------------------------------
#
# Fixed by the harness, not configurable by a caller: the containment
# boundary is a property of the sealed runtime, as `model-defaults.yaml`'s
# loader already insists for checklists.

#: Directory name prefix of each runtime, under the runtime parent.
AGENTIC_RUNTIME_PREFIX = "soda-mmqc-agentic-"

#: Where the SDK expects to find skills, relative to the runtime root.
AGENTIC_SKILLS_SUBDIR = Path(".claude") / "skills"

#: Where the session writes intermediate artifacts and the final prediction,
#: relative to the runtime root. The only writable location in the profile.
AGENTIC_ARTIFACTS_SUBDIR = Path("artifacts")

#: Where the current example's inputs are copied, relative to the runtime root.
AGENTIC_INPUT_SUBDIR = Path("input")

#: `CLAUDE_CONFIG_DIR` for the session, inside the runtime.
#:
#: Without it the session writes its transcript to
#: `~/.claude/projects/<slugified-cwd>/` -- outside the runtime, surviving
#: teardown, and holding the gold-derived reasoning the containment exists to
#: keep in. Redirecting it also folds the transcript into the same artifact as
#: the skills and the staged example, so `--keep-runtime` preserves what the
#: session actually thought.
AGENTIC_AGENT_HOME_SUBDIR = Path("agent-home")

#: The base set of built-in tools the session *has*, as opposed to the ones it
#: may use without prompting.
#:
#: `tools` and `allowed_tools` are different mechanisms and the distinction
#: cost this project real containment. The SDK: `tools` is "the base set of
#: available built-in tools"; `allowed_tools` is "tool names that are
#: auto-allowed without prompting". Naming three tools in `allowed_tools`
#: left roughly twenty in the model's context, and the profile then had to
#: enumerate every dangerous one by name -- a list that grew on 2026-09-14
#: after a live session reported what it actually had, missed
#: `ShareOnboardingGuide` until 2026-09-19, and left `Write` reachable but
#: unscoped, so a skill told to write `artifacts/panels.json` could equally
#: have overwritten its own `SKILL.md`.
#:
#: Naming what the session may have turns "enumerate everything dangerous"
#: into "enumerate what is needed", which is a list the checks can justify:
#: Skill to reach the DAG. That is all.
#:
#: **The session writes nothing.** A check observes an example; it does not
#: change one. The final answer is a structured result the runner serialises,
#: so no file needs writing to deliver it, and the only remaining reason to
#: write was to hand an intermediate to a later check -- which is a channel
#: between runs that nothing bounds. "Only `panels.json`" is a convention,
#: not a constraint: a session with a write tool can put anything anywhere it
#: is allowed to write, and a later check picking that up would be an
#: interaction nobody declared.
#:
#: Not a permanent position. Whether skills should exchange artefacts on disk
#: is a real design question and deserves an experiment of its own, comparing
#: arms that do and do not. Starting without means the comparison has a
#: baseline; starting with means every arm already contains the thing under
#: test.
#:
#: No Glob either: the manifest names every staged file, and searching is not
#: the agent's job. The deny list below stays as defence in depth over a much
#: smaller surface.
AGENTIC_BASE_TOOLS = ("Skill",)

#: Ceiling for the SDK's newline-delimited JSON reader.
#:
#: The SDK reads the CLI's stream with a 1 MB default buffer, and a figure the
#: session opens arrives base64-encoded inside a single JSON message. Reading
#: one overflows that buffer and kills the session with a decode error rather
#: than anything that names an image. Nothing hit this until the harness began
#: naming the staged figure: before that the agent guessed filenames, never
#: opened one, and answered from the caption alone.
#:
#: A ceiling, not an allocation -- nothing is reserved.
AGENTIC_MAX_BUFFER_BYTES = 64 * 1024 * 1024

#: The generated per-run orientation file, relative to the runtime root.
#: The runtime's project instructions. `CLAUDE.md` rather than a bespoke
#: orientation file: the SDK loads it automatically when `setting_sources`
#: includes "project" (which it does), so the session starts with the layout
#: already in context instead of spending its first turn reading a file. It is
#: the same for every run of an application -- everything per-run lives in
#: the manifest below.
AGENTIC_ORIENTATION_FILENAME = "CLAUDE.md"

#: Template copied verbatim into each runtime as `CLAUDE.md`, unless the
#: caller supplies its own orientation. It lives beside the harness rather
#: than under `data/` because it is what dictates the agent's general
#: behaviour, not a data asset a checklist owns. It is written for mmQC's
#: checks; an application whose sessions do something else (reviewing a whole
#: manuscript, say) passes ``orientation=`` instead of rewriting the file after
#: assembly, so the audit and the cache key see what the session was told.
AGENTIC_CLAUDE_TEMPLATE = Path(__file__).resolve().parent / "CLAUDE.md"

#: How the audit and the layout name the harness's own template.
DEFAULT_ORIENTATION_SOURCE = "default"


def ours_only(web: Sequence[str]) -> Tuple[str, ...]:
    """The names of a network grant made of our servers only, in registry
    order; empty if it grants anything else, or nothing."""
    ours = tuple(server.name for server in our_servers_in(tuple(web)))
    return ours if web and len(ours) == len(tuple(web)) else ()


def default_orientation(
    provider: Optional[str] = None, *, servers: Sequence[str] = (), pubmed: bool = False
) -> Tuple[Path, str]:
    """The harness's default orientation for ``provider``, and its source.

    ``servers`` names a grant of our servers and nothing else on the
    network (:func:`ours_only`); it picks the variant written for them,
    ``<host's file>-<name>[-<name>...].md`` with the names in registry order
    (``CLAUDE-pubmed.md``, ``CLAUDE-google-sdk-pubmed.md``; Thomas,
    2026-12-14): it names their tools and their built-in skills. Each
    variant is written whole and reviewed, not put together from parts
    (grounding plan, Milestone 3): a combination without one has no default
    (:func:`has_default_orientation`). ``pubmed=True`` is
    ``servers=("pubmed",)``.

    Each host's default names the tools that load a skill on it: `Skill` on
    ``claude-sdk``, ``openai`` and ``openai-sdk``, ADK's `load_skill` and
    `load_skill_resource` on ``google-sdk``. ``None`` gives the `Skill`
    wording, :data:`AGENTIC_CLAUDE_TEMPLATE`. The template that is
    :data:`AGENTIC_CLAUDE_TEMPLATE` keeps the source ``"default"``, so runs
    made before there was more than one are named as they were; another is
    ``"default:<file>"``.

    Raises:
        ValueError: If ``provider`` names no host.
    """
    if provider is None:
        path = AGENTIC_CLAUDE_TEMPLATE
    else:
        from mmqc_harness.hosts import get_host

        path = AGENTIC_CLAUDE_TEMPLATE.parent / get_host(provider).orientation
    names = tuple(servers) or (("pubmed",) if pubmed else ())
    if names:
        path = path.with_name(f"{path.stem}-{'-'.join(names)}{path.suffix}")
    if path == AGENTIC_CLAUDE_TEMPLATE:
        return path, DEFAULT_ORIENTATION_SOURCE
    return path, f"{DEFAULT_ORIENTATION_SOURCE}:{path.name}"


def has_default_orientation(provider: Optional[str], web: Sequence[str]) -> bool:
    """Whether a session granted ``web`` has a default orientation on
    ``provider``: none granted, or our servers only and a variant written
    for them."""
    if not web:
        return True
    names = ours_only(web)
    return bool(names) and default_orientation(provider, servers=names)[0].is_file()


#: The opening line of the session's request, before the content, unless the
#: caller supplies its own. Like the template, it is written for mmQC's
#: checks; ``{entry}`` is the entry point.
AGENTIC_DEFAULT_INSTRUCTION = (
    "Apply the `{entry}` check to the example below, and answer with the "
    "structured output you were given a schema for."
)

#: How the audit and the layout name an instruction the caller supplied.
CALLER_INSTRUCTION_SOURCE = "caller"

#: Per-run manifest naming exactly what the harness staged. Machine-readable
#: on purpose: which files exist is data, not prose, and the agent has no way
#: to discover them otherwise.
AGENTIC_INPUT_MANIFEST_FILENAME = "inputs.json"

#: Setting sources passed to the SDK session.
#:
#: **"user" is deliberately absent.** It is what loads `~/.claude/skills/`,
#: which has nothing to do with this repository and would put whatever the
#: operator happens to have installed into a scored run -- silently, and
#: differently on every machine. Only "project" is used, and because the
#: runtime root is outside any repository, that resolves to exactly the
#: skills assembled under the runtime root.
#:
#: Widening this is a containment change and needs the same scrutiny as
#: widening the tool allowlist.
AGENTIC_SETTING_SOURCES = ("project",)

# ---------------------------------------------------------------------------
# Agentic permission profile
# ---------------------------------------------------------------------------
#
# Deny by default. The session may do exactly one thing: invoke a skill. It has
# no file tools -- the example's content travels with the request, and the
# runner serialises the structured result -- so nothing it does touches the
# filesystem.
#
# Three facts from the Agent SDK's permission documentation shape this, and
# each one invalidates an obvious-looking construction:
#
# 1. `allowed_tools` is NOT an allowlist. It is a list of *auto-approvals*.
#    "Any other tool not listed in allowed_tools is still available to Claude,
#    and a call to it that needs approval falls through to the permission mode
#    and canUseTool." So listing one tool does not remove the rest.
#
# 2. `permission_mode="dontAsk"` is what turns it into one: "Any call that
#    would otherwise prompt is denied [...] canUseTool is never called." The
#    documentation names `allowed_tools` + `dontAsk` as *the* locked-down
#    pairing. `default` -- what this profile used first -- leaves unlisted
#    tools falling through to a callback that does not exist.
#
# 3. Even under `dontAsk`, some calls "need no approval" and run regardless:
#    read-only shell commands, file reads inside the working directory, and
#    "tools like Agent that don't ask before running". The only way to put a
#    tool out of reach is a bare name in `disallowed_tools`, which removes it
#    from the model's context entirely. That is why the denials below are not
#    redundant with the allowlist -- for `Agent` in particular they are the
#    only thing that works.

#: Tool names the session may use. The options actually passed to the SDK are
#: built per-runtime by session_options().
#:
#: If a file tool ever comes back, scope writes with `Edit(...)`, never
#: `Write(...)`: "Edit(path) rules govern all built-in tools that write files,
#: including Write and NotebookEdit; a Write(path) rule is never matched by the
#: file permission checks." A scoped `Write(...)` rule would silently match
#: nothing.
AGENTIC_ALLOWED_TOOL_NAMES = ("Skill",)

#: Claude Code's own web tools, which a session has only when the caller
#: grants them through ``web=``. Built in rather than our own: the model is
#: trained on them and Anthropic runs them, and for reviews performance and
#: reliability come before replaying a run. `WebFetch` answers a prompt the
#: session writes about the page with a second, small model, so the session
#: reads that answer, not the page. All domains, auto-approved; see
#: thinking/harness-web-access.md.
AGENTIC_WEB_TOOLS = ("WebSearch", "WebFetch")

#: Where a session's host puts the URL of the run's own PubMed server
#: (:class:`mmqc_harness.mcp_servers.pubmed.PubMedServer`), which is known
#: only once the server runs. A placeholder in the options, so the cache key
#: does not change with the port. Every server of ours has one
#: (:attr:`mmqc_harness.servers.OurServer.placeholder`).
LOCAL_PUBMED_URL = PUBMED.placeholder

#: MCP servers a session may be granted by name that are not ours. Our own
#: are in :data:`mmqc_harness.servers.OUR_SERVERS`; together they are all a
#: caller can grant (:func:`mcp_server_configs`), and a caller cannot add to
#: them. Each server's tools are allowed by the server-level rule
#: ``mcp__<name>``, where the name is :func:`mcp_session_name`'s.
#:
#: `pubmed-anthropic`: Anthropic's PubMed server, read-only, no credentials
#: (an unauthenticated MCP `initialize` answered 200 on 2026-11-30); on
#: `claude-sdk` only. What ``web=("pubmed",)`` granted before gate 5A, and
#: part of what ``web=True`` granted before 0.3.0.
EXTERNAL_MCP_SERVERS: Dict[str, Dict[str, str]] = {
    "pubmed-anthropic": {"type": "http", "url": "https://pubmed.mcp.claude.com/mcp"},
}

#: The name an external server has inside a session. Anthropic's PubMed
#: server is `pubmed` there, as ours is: they are never granted together,
#: they share their tool names, and a session granted it keeps the options,
#: and so the cache keys, it had before gate 5A.
_EXTERNAL_SESSION_NAMES: Dict[str, str] = {"pubmed-anthropic": "pubmed"}

#: The tools our PubMed server offers; a host offers the model these and no
#: other.
PUBMED_TOOLS = PUBMED.tools

#: What ``web=True`` granted until 0.3.0, which removed it (G6): Claude
#: Code's web tools and Anthropic's PubMed server. Granted by these names,
#: a session has the options and the cache key ``web=True`` gave it.
AGENTIC_WEB_TRUE = AGENTIC_WEB_TOOLS + ("pubmed-anthropic",)

#: Granted together, the first wins and the others are dropped, recorded
#: (gate 5A: ours over Anthropic's).
EXCLUSIVE_CAPABILITIES = (("pubmed", "pubmed-anthropic"),)


def mcp_server_configs() -> Dict[str, Dict[str, str]]:
    """Every MCP server a session may be granted, by grant name, with the
    configuration its options carry: ours (each at its placeholder), then
    the external ones."""
    ours = {name: {"type": "http", "url": server.placeholder} for name, server in OUR_SERVERS.items()}
    return {**ours, **EXTERNAL_MCP_SERVERS}


def mcp_session_name(name: str) -> str:
    """The name a granted server has inside the session, which its tools
    carry (``mcp__pubmed__search_articles`` on ``claude-sdk``)."""
    return _EXTERNAL_SESSION_NAMES.get(name, name)


def network_capabilities() -> Tuple[str, ...]:
    """Every network capability a session may be granted, in canonical
    order: the vendor's web tools, our servers, the external servers."""
    return AGENTIC_WEB_TOOLS + tuple(OUR_SERVERS) + tuple(EXTERNAL_MCP_SERVERS)


def grantable_needs() -> Tuple[str, ...]:
    """What a skill's ``needs`` may grant: our servers that come with a
    built-in skill and say so. Anything else a skill asks for is logged,
    never granted."""
    return tuple(name for name, server in OUR_SERVERS.items() if server.grantable_by_needs)


#: Tools removed from the model's context entirely, each for a specific
#: reason. Bare names are required: a scoped rule leaves the tool available.
AGENTIC_FORBIDDEN_TOOLS = {
    # Shell and code execution: would let the session leave the runtime
    # directory entirely, making every other control cosmetic. Note that
    # read-only shell commands are auto-approved even under dontAsk, so the
    # bare-name denial is the only thing that actually removes Bash.
    "Bash": "shell access escapes the sealed runtime",
    "BashOutput": "shell access escapes the sealed runtime",
    "KillShell": "shell access escapes the sealed runtime",
    "NotebookEdit": "executes code",
    # Subagents: a spawned agent negotiates its own context and permissions,
    # which reopens containment from another direction, and its skill calls
    # do not appear in this session's trace -- so the per-example record of
    # which skills actually fired would be incomplete. The SDK documents
    # `Agent` as running without asking, so only a bare-name denial stops it.
    "Task": "subagents reopen containment and break the Skill trace",
    "Agent": "subagents reopen containment and break the Skill trace",
    # Network: nothing in a figure check needs the internet, and a fetch is
    # both an exfiltration path for gold-derived content and a source of
    # irreproducibility between runs. Lifted, for these two only, when the
    # caller grants them by name (AGENTIC_WEB_TOOLS).
    "WebFetch": "network only when the caller grants it through web=",
    "WebSearch": "network only when the caller grants it through web=",
    # --- Added 2026-09-14 after observing the SDK's *reported* tool set ---
    # The first live session reported 20 tools where this profile names 3.
    # `allowed_tools` auto-approves; it does not remove. Everything below was
    # present in the model's context and none of it was considered when the
    # profile was written -- which is precisely why gate 3B asks for the
    # reported set rather than trusting the allowlist.
    #
    # Egress and persistence. These are the serious ones: a session that can
    # message, notify or schedule can move gold-derived content out of the
    # runtime and can act after the run is over.
    "SendMessage": "egress path out of the sealed runtime",
    # Observed in the reported tool set on 2026-09-19 and missing from this
    # list: it uploads a local file and returns a shareable link, which is an
    # exfiltration path for gold-derived content exactly like the three below.
    "ShareOnboardingGuide": "egress path out of the sealed runtime",
    "PushNotification": "egress path out of the sealed runtime",
    "ScheduleWakeup": "would let the session act after the run ends",
    "CronCreate": "would let the session act after the run ends",
    "CronDelete": "scheduling surface, unused by any check",
    "CronList": "scheduling surface, unused by any check",
    "Monitor": "background observation, unused by any check",
    "Workflow": "orchestration surface, unused by any check",
    # Filesystem navigation beyond the runtime.
    "EnterWorktree": "moves the session out of the sealed runtime",
    "ExitWorktree": "moves the session out of the sealed runtime",
    # Discovery surfaces: the content arrives in the request, so there is
    # nothing to search for.
    "Glob": "no file tools: the content arrives in the request",
    "Grep": "no file tools: the content arrives in the request",
    "ToolSearch": "tool discovery, unused by any check",
    "ListAgents": "agent enumeration; subagents are already denied",
    "DesignSync": "unused by any check",
    "ReportFindings": "unused by any check",
}

#: Permission mode. `dontAsk` denies anything that would otherwise prompt,
#: which is what makes the scoped allowlist total. The runtime is unattended,
#: so there is no human to prompt anyway -- and `default` would leave unlisted
#: tools resolving through a `canUseTool` callback that is not supplied.
#:
#: Consequence worth knowing: under `dontAsk` the SDK never calls
#: `canUseTool`, so per-call human approval cannot be layered on top of this
#: mode. Interactive review has to come from a `PreToolUse` hook, which runs
#: before every other step in every mode. See the milestone 3 results doc.
AGENTIC_PERMISSION_MODE = "dontAsk"


#: Assemble the entry point and what its pinned prose reaches, transitively.
#: The default: a session holds one copy of each instruction it can use, and
#: no skill it has no route to.
ASSEMBLY_CLOSURE = "closure"
#: Assemble every skill of the checklist, reached or not. Kept for
#: reproducing runs made before closure became the default (exp-01, exp-02).
ASSEMBLY_ALL = "all"
ASSEMBLY_MODES = (ASSEMBLY_CLOSURE, ASSEMBLY_ALL)



WITHHELD_FROM_RUNTIME = ("benchmark.json", "eval-manifest.json")

#: A directory holding gold, wherever it sits. A runtime containing one is
#: refused, whatever the caller excluded.
EXAMPLE_GOLD_SUBDIR = "checks"


@dataclass(frozen=True)
class ExampleContent:
    """One example's content, as the caller states it.

    Nothing here says where the example is stored or what kind it is; that is
    the caller's knowledge, whether the caller is mmQC's benchmark or an
    application.
    """

    #: The directory staged as the runtime's ``input/``. Every path in
    #: :attr:`parts` and :attr:`files` is relative to it.
    source_root: Path
    #: What the example is, in order, as provider-neutral parts:
    #: ``{"kind": "text", "text": str}``, ``{"kind": "image", "path": str}``,
    #: or an image carrying its bytes,
    #: ``{"kind": "image", "media_type": str, "data": bytes}``; and a PDF the
    #: provider reads itself, named or carried the same way,
    #: ``{"kind": "document", "path": str}`` or
    #: ``{"kind": "document", "media_type": "application/pdf", "data": bytes}``.
    parts: Tuple[Mapping[str, Any], ...]
    #: Files that accompany the content without being sent: role to a path,
    #: ``None``, or a list of paths. Named in ``input/inputs.json``.
    files: Mapping[str, Any]
    #: How the example is named in the layout and in logs.
    label: str
    #: Names left out of the staged copy, wherever they occur under
    #: :attr:`source_root`.
    exclude: Tuple[str, ...] = ()


@dataclass(frozen=True)
class RuntimeLayout:
    """The assembled, sealed runtime directory for one example.

    Every path is inside :attr:`root`, which sits outside the repository.
    Nothing here refers back to the skill store, the benchmark, or any other
    example -- that is the point of the type.
    """

    root: Path
    skills_root: Path
    input_root: Path
    artifacts_root: Path
    orientation_path: Path
    entry_point: str
    schema_path: Path
    agent_home: Path
    example: str

    #: The example's content, as provider-neutral parts, with `path`
    #: values rebased onto this runtime.
    input_parts: Tuple[Mapping[str, Any], ...] = ()

    #: Where the runtime's `CLAUDE.md` came from: the caller's path, or
    #: ``"default"`` for the harness's template.
    orientation_source: str = DEFAULT_ORIENTATION_SOURCE
    #: SHA-256 of the runtime's `CLAUDE.md`, as staged.
    orientation_sha256: str = ""

    #: The text that opens the session's request, before the content.
    instruction: str = ""
    #: ``"default"`` for the harness's wording, ``"caller"`` otherwise.
    instruction_source: str = DEFAULT_ORIENTATION_SOURCE
    #: SHA-256 of :attr:`instruction`, UTF-8 encoded.
    instruction_sha256: str = ""

    #: The network capabilities the session was granted, in the order of
    #: :func:`network_capabilities`. Empty unless the caller grants
    #: them, or a skill's ``needs`` does.
    web: Tuple[str, ...] = ()
    #: Capabilities asked for but not granted, because another excludes them
    #: (:data:`EXCLUSIVE_CAPABILITIES`).
    web_dropped: Tuple[str, ...] = ()
    #: The latest date a PubMed record may have entered PubMed for this
    #: session (YYYY/MM/DD), held by our PubMed server.
    date_limit: Optional[str] = None
    #: With ``grounding`` granted, what it is searched with
    #: (:meth:`mmqc_harness.servers.GroundingSettings.resolved`): the
    #: caller's controls and the server's settings, defaults filled in.
    grounding: Optional[Dict[str, Any]] = None
    #: The built-in skills staged with a granted server: name, source,
    #: version and SHA-256 of each.
    builtin_skills: Tuple[Dict[str, str], ...] = ()
    #: Whether the first PubMed call made before the built-in skill is
    #: loaded is refused with a reminder (once per session).
    builtin_skill_first: bool = False



def _copy_skill(skill: Skill, destination: Path) -> None:
    """Copy one skill version into the runtime, flattened and stripped.

    The version directory disappears -- the SDK looks for
    ``<name>/SKILL.md`` -- and only the instruction file plus the runtime
    schema travel. The evaluation contracts and the legacy prompts stay in
    the store.
    """
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(skill.path, destination / SKILL_FILENAME)

    schema = skill.skill_dir / "schema.json"
    if schema.is_file():
        shutil.copy2(schema, destination / "schema.json")


def _rebase_into_input(value: Any) -> Any:
    """Move one content-relative path onto the runtime's `input/`."""
    if value is None:
        return None
    if isinstance(value, str):
        return f"{AGENTIC_INPUT_SUBDIR}/{value}"
    if isinstance(value, list):
        return [_rebase_into_input(item) for item in value]
    raise TypeError(
        f"paths must be str, None or list of str; got {type(value).__name__}"
    )


def _rebase_parts(
    parts: Sequence[Mapping[str, Any]]
) -> Tuple[Mapping[str, Any], ...]:
    """Rebase image and document paths onto the runtime; the rest passes.

    A part carrying its bytes has no path to rebase: it travels in the
    request and is never written into the runtime.
    """
    rebased: List[Mapping[str, Any]] = []
    for part in parts:
        if part["kind"] in ("image", "document") and "path" in part:
            rebased.append({**part, "path": _rebase_into_input(part["path"])})
        else:
            rebased.append(dict(part))
    return tuple(rebased)


def _write_input_manifest(
    source_root: Path, files: Mapping[str, Any]
) -> None:
    """Write `input/inputs.json`, naming the files the session may open.

    The example's *content* is not here -- it is in the opening message, so
    it cannot be missed. What remains are files the session may want and
    usually does not: a figure example may carry several spreadsheets, and
    most checks open none of them. That is the whole argument for leaving
    them as files. It is not an argument about *when* something enters
    context -- a file that is read stays in the history exactly as a pushed
    part does -- but about the ones that are never read at all, which cost
    nothing.

    The session has no shell, no glob and no directory listing, so a file
    this does not name is one it can only guess at.
    """
    manifest = {
        role: _rebase_into_input(value)
        for role, value in files.items()
    }
    path = source_root / AGENTIC_INPUT_SUBDIR / AGENTIC_INPUT_MANIFEST_FILENAME
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def _orientation_file(
    orientation: Optional[Path], provider: Optional[str] = None, *, servers: Sequence[str] = ()
) -> Tuple[Path, str]:
    """The file staged as `CLAUDE.md`, and how the audit names it.

    A symlink is refused before anything else: it would put a path outside
    the runtime behind the session's standing instructions, and
    `_assert_sealed` refuses links anyway -- better to say why up front.
    """
    if orientation is None:
        return default_orientation(provider, servers=servers)
    path = Path(orientation)
    if path.is_symlink():
        raise ValueError(f"The orientation file is a symbolic link: {path}")
    if not path.exists():
        raise ValueError(f"The orientation file does not exist: {path}")
    if not path.is_file():
        raise ValueError(f"The orientation is not a regular file: {path}")
    return path, str(path.absolute())


def _network_grant(
    web: Union[bool, Iterable[str], None], needs: Iterable[str] = ()
) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """The network capabilities ``web=`` and the skills' ``needs`` grant, in
    canonical order, and those dropped because another excludes them."""
    if web is None or web is False:
        names: Set[str] = set()
    elif web is True:
        # G6 (Thomas, 2026-12-18): every grant is named, so a caller moves
        # on purpose.
        raise ValueError(
            "web=True was removed in mmqc-harness 0.3.0: grant by name. What it "
            f"granted is web={AGENTIC_WEB_TRUE!r} (same options and cache "
            "key); our servers are 'pubmed' and 'grounding'."
        )
    elif isinstance(web, str):
        raise ValueError(
            f"web= takes a collection of names, not {web!r}"
        )
    else:
        names = set(web)
        unknown = sorted(names - set(network_capabilities()))
        if unknown:
            raise ValueError(
                f"Unknown network capability {', '.join(unknown)}; known: "
                f"{', '.join(network_capabilities())}"
            )
    names |= set(needs) & set(grantable_needs())
    dropped: Set[str] = set()
    for winner, *others in EXCLUSIVE_CAPABILITIES:
        if winner in names:
            dropped |= names & set(others)
    names -= dropped
    order = network_capabilities()
    return (tuple(n for n in order if n in names),
            tuple(n for n in order if n in dropped))


def _instruction_text(
    instruction: Optional[str], entry_point: str
) -> Tuple[str, str]:
    """The text that opens the session's request, and how the audit names
    it."""
    if instruction is None:
        return (
            AGENTIC_DEFAULT_INSTRUCTION.format(entry=entry_point),
            DEFAULT_ORIENTATION_SOURCE,
        )
    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("The instruction must be a non-empty string")
    return instruction, CALLER_INSTRUCTION_SOURCE


def assemble_runtime(
    checklist_dir: Path,
    check: str,
    content: ExampleContent,
    *,
    root: Optional[Path] = None,
    parent: Optional[Path] = None,
    pins: Optional[Mapping[str, str]] = None,
    assembly: str = ASSEMBLY_CLOSURE,
    orientation: Optional[Path] = None,
    instruction: Optional[str] = None,
    web: Union[bool, Iterable[str]] = False,
    provider: Optional[str] = None,
    date_limit: Optional[str] = None,
    grounding: Optional["GroundingSettings"] = None,
    server_skills: bool = True,
    builtin_skill_first: bool = True,
) -> RuntimeLayout:
    """Assemble a sealed runtime directory for one example.

    The result contains the named check as the entry point and **every skill
    its pinned prose reaches, transitively** -- exactly one version of each --
    and the one example's inputs. It contains no evaluation contract, no gold,
    no other example, no sibling version, and no link of any kind back to the
    repository.

    **Closure, not the whole checklist, is the default.** Assembling every
    skill put redundant copies of instructions in front of the model: a
    monolith that carries classification inline was still offered
    `classify-panels`, and a check that calls one shared skill was offered
    another it had no use for. That tested nothing a modular checklist is
    meant to be -- one maintained copy of each instruction -- and the stray
    calls it drew (up to 7% of sessions in exp-02) blurred the arrangement a
    run was labelled with. ``assembly="all"`` restores the old behaviour, for
    reproducing runs made under it.

    Assembly is atomic: the runtime is built in a staging directory and moved
    into place only once complete, so a failure leaves nothing half-built.

    Args:
        checklist_dir: The checklist's directory.
        check: The entry-point leaf.
        content: The example's content, as the caller states it.
        root: Where to put the runtime. Defaults to a fresh directory under
            ``parent``.
        parent: Where fresh runtimes are created when ``root`` is not
            given. Defaults to the system's temporary directory. It must lie
            outside any repository whose skills the SDK could discover, and
            off any synced folder; checking that is the caller's job, since
            only the caller knows its repository.
        pins: Optional ``{skill: version}``. Defaults to the checklist's
            ``version-manifest.yaml``, and -- only when there is none -- to
            the highest version of each skill.
        assembly: ``"closure"`` (default) or ``"all"``.
        orientation: A file copied verbatim as the runtime's ``CLAUDE.md``,
            the session's standing instructions. Defaults to the harness's
            template for ``provider`` (:func:`default_orientation`), which
            is written for mmQC's checks. Its source and SHA-256 are on the
            layout, in the audit and in the cache key.
        instruction: The text that opens the session's request, before the
            content, sent verbatim. Defaults to mmQC's "Apply the `<check>`
            check to the example below, ...". Recorded and hashed like the
            orientation. Name the entry point in it if the session should
            start there: nothing else in the request does.
        web: Network access, by name from :func:`network_capabilities`.
            None, the default. Our servers, on every host: ``"pubmed"``
            and ``"grounding"``. On ``claude-sdk`` only: ``"WebSearch"``,
            ``"WebFetch"`` and Anthropic's PubMed server,
            ``"pubmed-anthropic"`` (together, what ``web=True`` granted
            until 0.3.0, :data:`AGENTIC_WEB_TRUE`; ``True`` now raises).
            A skill's ``needs: [pubmed]`` grants our PubMed server too. Granted together, our PubMed server wins over
            Anthropic's, which is dropped and recorded. Needs
            ``orientation``, the default one telling the session it has a
            single tool; except our PubMed server alone, which has a default
            of its own (:func:`default_orientation` with ``pubmed``). On the layout, in the session options, the audit
            and the cache key.
        provider: The host the session will run on, which picks the default
            orientation. ``None`` gives the `Skill` wording; ``run_session``
            refuses a default orientation assembled for another host.
        date_limit: ``YYYY/MM/DD``: the latest date a record may have
            entered PubMed for this session, held by our PubMed server. Only
            with ``pubmed`` granted. In the audit and the cache key.
        grounding: What a session granted ``grounding`` is searched with
            (:class:`mmqc_harness.servers.GroundingSettings`): excluded
            works, withhold or flag, blocked domains, the cap, and the
            server's model and settings. Only with ``grounding`` granted;
            its defaults when granted without it. In the audit and the
            cache key.
        server_skills: Stage the built-in skills of the granted servers
            (``builtin-pubmed-search`` with ``pubmed``) beside the
            checklist's. ``False`` leaves them out, recorded in the audit.
        builtin_skill_first: With a built-in skill staged, refuse the
            session's first PubMed call if the skill has not been loaded
            yet, saying why; later calls run whether or not it is (Thomas,
            2026-12-14: once per session, not every time). In the audit's
            grant and the cache key.

    Raises:
        FileNotFoundError: If the checklist or the content's source
            directory is absent.
        ValueError: If the check is not a skill of the checklist, has no
            ``schema.json``, or the skills are invalid; or if the
            orientation is missing, not a regular file, or a symbolic link;
            or if ``provider`` names no host;
            or if the instruction is empty; or if ``web`` names an unknown
            capability, or grants any but our PubMed server alone with the
            default orientation; or if
            ``date_limit`` is not a full date or comes without ``pubmed``;
            or if ``grounding`` comes without ``grounding`` granted, or
            holds a setting the server would refuse.
    """
    checklist_dir = Path(checklist_dir)
    if not checklist_dir.is_dir():
        raise FileNotFoundError(f"Checklist not found: {checklist_dir}")

    # Validate the graph before building anything from it: a runtime
    # assembled from an inconsistent checklist would fail confusingly, at
    # session time, per example.
    skills = validate_skills(checklist_dir)
    if check not in skills:
        raise ValueError(
            f"{check!r} has no {SKILL_FILENAME} in {checklist_dir}; it "
            "cannot be an agentic entry point"
        )
    # The entry point's schema is the answer's contract: the session is
    # constrained to it, and the prediction validated against it.
    if not (checklist_dir / check / "schema.json").is_file():
        raise ValueError(
            f"{check!r} has no schema.json in {checklist_dir}; an entry point "
            "answers with structured output, and its schema is the contract"
        )
    if pins is None:
        pins = checklist_pins(checklist_dir)
        if pins is not None:
            validate_version_manifest(skills, pins, checklist_dir)
    selected = select_versions(skills, pins)
    if assembly == ASSEMBLY_CLOSURE:
        reached = call_closure(check, selected)
        selected = {n: s for n, s in selected.items() if n in reached}
    elif assembly != ASSEMBLY_ALL:
        raise ValueError(
            f"assembly must be one of {ASSEMBLY_MODES}, got {assembly!r}"
        )
    # What the session reaches: the caller's grant, and the capabilities the
    # assembled skills declare in `needs` (gate 5A).
    web, web_dropped = _network_grant(
        web, (need for skill in selected.values() for need in skill.needs)
    )
    # A grant of our servers only may have a default orientation written for
    # it (PubMed alone has); any other network grant needs the caller's.
    if orientation is None and not has_default_orientation(provider, web):
        raise ValueError(
            "A network grant needs an orientation (web= "
            f"{', '.join(web)}): the default CLAUDE.md tells the "
            "session that Skill is its only tool and that nothing has to be "
            "found, and no default was written for this grant. Pass "
            "orientation= with text that says what the network is for."
        )
    if date_limit is not None:
        if "pubmed" not in web:
            raise ValueError(
                "date_limit= is held by our PubMed server: grant it with "
                "web=('pubmed',) or a skill's needs: [pubmed]"
            )
        date_limit = _full_date(date_limit)
    if grounding is not None and "grounding" not in web:
        raise ValueError(
            "grounding= is held by our grounding server: grant it with "
            "web=('grounding',)"
        )
    grounding_settings = (
        (grounding or GroundingSettings()).resolved() if "grounding" in web else None
    )
    builtin = _builtin_skills(web) if server_skills else {}
    input_dir = Path(content.source_root)
    if not input_dir.is_dir():
        raise FileNotFoundError(
            f"The content of {content.label} is not a directory: {input_dir}"
        )
    orientation_file, orientation_source = _orientation_file(
        orientation, provider, servers=ours_only(web)
    )
    instruction_text, instruction_source = _instruction_text(instruction, check)

    if root is None:
        root = Path(
            tempfile.mkdtemp(
                prefix=AGENTIC_RUNTIME_PREFIX,
                dir=parent if parent is not None else tempfile.gettempdir(),
            )
        )
        root.rmdir()  # mkdtemp reserved the name; staging is renamed onto it
    root = Path(root)
    root.parent.mkdir(parents=True, exist_ok=True)

    staging = Path(
        tempfile.mkdtemp(prefix=f".{root.name}.partial-", dir=root.parent)
    )
    try:
        skills_root = staging / AGENTIC_SKILLS_SUBDIR
        skills_root.mkdir(parents=True)
        for name, skill in selected.items():
            _copy_skill(skill, skills_root / name)
        builtin_records = []
        for name, (path, record) in builtin.items():
            (skills_root / name).mkdir(parents=True)
            shutil.copy2(path, skills_root / name / SKILL_FILENAME)
            builtin_records.append(record)

        # The content is copied whole, minus what the caller excludes. For
        # mmQC's benchmark that is any nested answer key: a document-level
        # example's `content/` holds its figure sub-examples, each with its
        # own `checks/`. `_assert_sealed` catches a leak afterwards; the
        # exclusion is the copier honouring the rule rather than relying on
        # the alarm.
        shutil.copytree(
            input_dir,
            staging / AGENTIC_INPUT_SUBDIR,
            symlinks=False,
            ignore=(
                shutil.ignore_patterns(*content.exclude)
                if content.exclude else None
            ),
        )
        (staging / AGENTIC_ARTIFACTS_SUBDIR).mkdir()
        (staging / AGENTIC_AGENT_HOME_SUBDIR).mkdir()

        _write_input_manifest(staging, content.files)
        staged_orientation = staging / AGENTIC_ORIENTATION_FILENAME
        shutil.copy2(orientation_file, staged_orientation)

        layout = RuntimeLayout(
            root=root,
            skills_root=root / AGENTIC_SKILLS_SUBDIR,
            input_root=root / AGENTIC_INPUT_SUBDIR,
            agent_home=root / AGENTIC_AGENT_HOME_SUBDIR,
            artifacts_root=root / AGENTIC_ARTIFACTS_SUBDIR,
            orientation_path=root / AGENTIC_ORIENTATION_FILENAME,
            entry_point=check,
            schema_path=root / AGENTIC_SKILLS_SUBDIR / check / "schema.json",
            example=content.label,
            input_parts=_rebase_parts(content.parts),
            orientation_source=orientation_source,
            # Hashed as staged, not as found: what the session reads.
            orientation_sha256=hashlib.sha256(
                staged_orientation.read_bytes()
            ).hexdigest(),
            instruction=instruction_text,
            instruction_source=instruction_source,
            instruction_sha256=hashlib.sha256(
                instruction_text.encode("utf-8")
            ).hexdigest(),
            web=web,
            web_dropped=web_dropped,
            date_limit=date_limit,
            grounding=grounding_settings,
            builtin_skills=tuple(builtin_records),
            builtin_skill_first=bool(builtin_skill_first and builtin_records),
        )

        _assert_sealed(staging)
        os.replace(staging, root)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    logger.info(
        "Assembled runtime for %s/%s on %s at %s (%d skills, %s)",
        checklist_dir.name, check, content.label, root, len(selected),
        assembly,
    )
    return layout


def _full_date(value: str) -> str:
    """``YYYY/MM/DD`` (dashes or dots accepted), or a ``ValueError``."""
    match = re.fullmatch(r"(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})", str(value).strip())
    if not match:
        raise ValueError(f"date_limit must be a full date, YYYY/MM/DD; got {value!r}")
    year, month, day = (int(g) for g in match.groups())
    try:
        datetime.date(year, month, day)
    except ValueError as exc:
        raise ValueError(f"date_limit {value!r}: {exc}") from exc
    return f"{year:04d}/{month:02d}/{day:02d}"


def _builtin_skills(web: Iterable[str]) -> Dict[str, Tuple[Path, Dict[str, str]]]:
    """The built-in skills of the granted servers: for each, the file to
    stage and its record (name, source, version, SHA-256)."""
    from mmqc_harness.skills import builtin_skills

    staged: Dict[str, Tuple[Path, Dict[str, str]]] = {}
    for server in web:
        for skill in builtin_skills(server):
            staged[skill["name"]] = (Path(skill["path"]), {
                k: skill[k] for k in ("name", "source", "version", "sha256")
            })
    return staged


def _assert_sealed(staging: Path) -> None:
    """Refuse to hand over a runtime that leaks.

    This is a belt-and-braces check on the assembler's own output rather than
    a substitute for the tests. It runs on every assembly, including in
    production, because the cost of a leak is a scored run that quietly saw
    the answer key.
    """
    leaked = sorted(
        str(p.relative_to(staging))
        for p in staging.rglob("*")
        if p.name in WITHHELD_FROM_RUNTIME
        or p.is_symlink()
        or p.name == EXAMPLE_GOLD_SUBDIR
    )
    if leaked:
        raise ValueError(
            f"Refusing to assemble a runtime that exposes: {', '.join(leaked)}"
        )


def _leaf_schema(layout: RuntimeLayout) -> Dict[str, Any]:
    """The JSON Schema the final prediction must satisfy."""
    envelope = _read_json(layout.schema_path)
    return envelope["format"]["schema"]


def session_options(layout: RuntimeLayout) -> Dict[str, Any]:
    """Return the literal session options for one assembled runtime.

    This is the artifact human gate 3B reviews, and the thing Milestone 4
    hands to the Agent SDK. It is built from the layout so that the permission
    boundary is decided by the runtime's own shape rather than by whatever
    directory a caller happens to be in.

    Containment rests on four properties, and three of them are easy to get
    subtly wrong:

    * ``cwd`` is the runtime root, so project-scope skill discovery finds the
      assembled tree.
    * ``setting_sources`` omits ``user``, so the operator's own settings are
      not read. On its own this does **not** keep foreign skills out of the
      session's ``init`` report -- the installation's bundled ones are listed
      either way. What keeps them out of a scored run is the named ``skills``
      pool below, which is what makes them non-invocable.
    * ``permission_mode`` is ``dontAsk``. Without it ``allowed_tools`` is only
      a list of auto-approvals and every *unlisted* tool remains reachable.
    * There are **no file tools at all**. The example's content travels with
      the request, and no skill in any checklist reaches for a supporting
      file, so a ``Read`` -- even one scoped to the runtime -- would be an
      unused capability that an experiment could come to depend on by
      accident. Without it, what the model saw is exactly what it was sent.

    ``skills="all"`` is deliberate: every assembled skill must be invocable,
    because delegating discovery to the agent is the premise under test. It is
    not a widening -- the set is bounded by what was assembled.

    A layout granted network capabilities (``web=``) adds the granted web
    tools to ``tools`` and ``allowed_tools`` and drops them from
    ``disallowed_tools``; a granted MCP server goes into ``mcp_servers``,
    with ``mcp__<name>`` in ``allowed_tools``. Nothing else changes.
    """
    web = tuple(n for n in layout.web if n in AGENTIC_WEB_TOOLS)
    configs = mcp_server_configs()
    servers = {
        mcp_session_name(n): dict(configs[n]) for n in layout.web if n in configs
    }
    options = {
        "cwd": str(layout.root),
        "setting_sources": list(AGENTIC_SETTING_SOURCES),
        # The assembled skills by name, never "all". Naming the pool does not
        # empty the session's `init` report: measured 2026-09-18 against
        # claude-sonnet-5 and claude_agent_sdk 0.2.152, `init` still listed 29
        # skills -- ours plus 16 bundled with the CLI installation
        # (deep-research, code-review, debug, ...). That array is an
        # installation inventory, not this session's pool, and it is the same
        # with and without this list. Do not assert on its length.
        #
        # What the list does bound is everything downstream of it, which is
        # what the measurement needs. In the same probe the Skill tool offered
        # the model exactly our 13 names -- the foreign descriptions never
        # reached its context, so they cannot compete for its attention -- and
        # a forced call came back:
        #
        #     <tool_use_error>Skill code-review is not in this session's
        #     skills allowlist</tool_use_error>
        #
        # So the bundled skills are present in the report, invisible to the
        # model, and not invocable. Assert on invocability, never on `init`.
        #
        # This is not preselection: every skill of the checklist is listed, so
        # they all still compete with each other, which is what the plan
        # requires. It removes contamination, not choice.
        "skills": sorted(
            p.parent.name
            for p in layout.skills_root.glob(f"*/{SKILL_FILENAME}")
        ),
        # What the session *has*. Everything else is absent from its context
        # rather than merely denied, so it cannot be reached by a tool name
        # this profile failed to anticipate.
        #
        # The web tools are added only when the caller granted them.
        "tools": list(AGENTIC_BASE_TOOLS) + list(web),
        # What it may use without prompting. There are no path rules because
        # there are no file tools: the content arrives in the request and the
        # runner serialises the structured result, so nothing the session
        # does touches the filesystem.
        "allowed_tools": (
            list(AGENTIC_ALLOWED_TOOL_NAMES) + list(web)
            + [f"mcp__{name}" for name in servers]
        ),
        "disallowed_tools": sorted(set(AGENTIC_FORBIDDEN_TOOLS) - set(web)),
        "permission_mode": AGENTIC_PERMISSION_MODE,
        # Without this the session dies the moment it opens the figure: the
        # image arrives base64-encoded in one JSON message and overflows the
        # SDK's 1 MB default reader buffer.
        "max_buffer_size": AGENTIC_MAX_BUFFER_BYTES,
        # Keeps the transcript and the auto-memory directory inside the
        # runtime instead of ~/.claude/projects/, where they outlive teardown
        # and carry gold-derived reasoning out of the sealed tree.
        "env": {"CLAUDE_CONFIG_DIR": str(layout.agent_home)},
        # The schema is enforced, not described. Prose asking the model to
        # "conform exactly" is a request; this is a constraint, and the M2
        # spike measured it reaching enum level -- the model could not write
        # "MAYBE" into a yes/no field even when told to.
        "output_format": {
            "type": "json_schema",
            "schema": _leaf_schema(layout),
        },
    }
    if servers:
        options["mcp_servers"] = servers
    return options


def describe_permission_profile(layout: RuntimeLayout) -> str:
    """Render the permission profile for a human to read.

    Printed by the runner so that gate 3C can compare what actually ran
    against what was approved at gate 3B.
    """
    options = session_options(layout)
    skill_count = len(list(layout.skills_root.glob(f"*/{SKILL_FILENAME}")))
    lines = [
        "Agentic session permission profile",
        "=" * 34,
        f"  runtime root     : {options['cwd']}",
        f"  setting sources  : {', '.join(options['setting_sources'])}"
        "   (no 'user': the operator's settings are not read)",
        f"  skills           : {options['skills']}"
        f"   ({skill_count} assembled)",
        f"  permission mode  : {options['permission_mode']}"
        "   (anything that would prompt is denied)",
        "  allowed (scoped) :",
    ]
    for rule in options["allowed_tools"]:
        lines.append(f"      {rule}")
    lines.append("  forbidden tools  :")
    for tool in options["disallowed_tools"]:
        lines.append(f"      {tool:<14} {AGENTIC_FORBIDDEN_TOOLS[tool]}")
    for name, server in options.get("mcp_servers", {}).items():
        lines.append(f"  MCP server       : {name} ({server['url']})")
    return "\n".join(lines)



def effective_session_options(
    layout: RuntimeLayout,
    skills: Mapping[str, Mapping[str, Skill]],
    *,
    defaults: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Session options after checklist defaults and declared ``needs``.

    The union of the assembled skills' ``needs`` may **narrow** the Milestone
    3 permission profile but never widen it past its allowlist. That
    direction is deliberate: a skill asking for a capability is a request,
    and honouring it silently would let any future skill author widen the
    containment boundary by editing frontmatter. Anything requested that the
    profile does not already grant is dropped and logged, and granting it is
    a new human gate.

    The one exception is decided at gate 5A: a need in :func:`grantable_needs`
    (our PubMed server) is granted at assembly and recorded in
    ``layout.web``, so it counts as granted here.
    """
    options = session_options(layout)
    for key, value in (defaults or {}).items():
        if key in ("allowed_tools", "disallowed_tools", "permission_mode",
                   "setting_sources", "cwd", "tools", "mcp_servers"):
            logger.warning(
                "Ignoring checklist default %r: the permission profile is "
                "not configurable per checklist", key
            )
            continue
        options[key] = value

    requested: Set[str] = set()
    for versions in skills.values():
        for skill in versions.values():
            requested.update(skill.needs)
    granted = {
        rule.split("(")[0] for rule in options["allowed_tools"]
    } | set(layout.web)
    refused = sorted(requested - granted)
    if refused:
        logger.warning(
            "Skill `needs` requested capabilities the permission profile "
            "does not grant; refusing to widen it: %s", ", ".join(refused)
        )
    return options


def session_cache_key(
    layout: RuntimeLayout,
    *,
    model: str,
    options: Mapping[str, Any],
    skill_set: Optional[SkillSet] = None,
) -> str:
    """Key a cached session by everything that could change its output.

    Deliberately **not** keyed on the observed trace. The trace is an
    observation of the run, so keying on it would mean a session that took a
    different path could never reuse a cached result -- and, worse, that the
    cache would encode our expectation of how discovery should go. The inputs
    are what determine the output: the example, the SkillSet, the model, the
    effective configuration, the schema the answer must satisfy, the
    standing instructions in the runtime's `CLAUDE.md`, and the instruction
    that opens the request.

    The skills term is the **SkillSet digest** rather than a raw hash of the
    assembled files, so that a cache entry is attributable to the same
    identity the manifest and `dag.yaml` name. When no SkillSet is supplied
    one is derived from the assembled runtime, which keeps the key honest
    about what the session actually saw even if the caller did not say which
    versions produced it.
    """
    def digest(paths: Iterable[Path]) -> str:
        h = hashlib.sha256()
        for path in sorted(paths):
            h.update(path.name.encode())
            h.update(path.read_bytes())
        return h.hexdigest()

    if skill_set is None:
        skill_set = runtime_skill_set(layout)

    # The permission rules embed the runtime's absolute path, which is a
    # fresh temp directory every run. Hashing it verbatim would give every
    # assembly a unique key and the cache would never hit once -- so the
    # runtime root is replaced by a placeholder, leaving the part that
    # actually constrains behaviour: which tools, scoped to which position
    # inside the runtime.
    root = str(layout.root)
    canonical = json.dumps(
        {k: v for k, v in options.items() if k != "cwd"}, sort_keys=True
    ).replace(root, "<runtime>").replace(
        layout.root.resolve().as_posix(), "<runtime>"
    )

    parts = {
        "example": digest(
            p for p in layout.input_root.rglob("*") if p.is_file()
        ),

        "skill_set": skill_set.digest,
        "model": model,
        "config": hashlib.sha256(canonical.encode()).hexdigest(),
        "leaf_schema": hashlib.sha256(
            layout.schema_path.read_bytes()
        ).hexdigest(),
        # Read from the runtime, like the rest: a `CLAUDE.md` changed after
        # assembly keys differently, which is the honest answer.
        "orientation": hashlib.sha256(
            layout.orientation_path.read_bytes()
        ).hexdigest(),
        "instruction": hashlib.sha256(
            layout.instruction.encode("utf-8")
        ).hexdigest(),
    }
    # Added only when granted, so a key without the web is what it was.
    if layout.web:
        parts["web"] = list(AGENTIC_WEB_TOOLS)
    # Each server of ours: what it returns and the controls it holds (for
    # PubMed, the date limit). Which server ran is in the options already
    # (its URL, or the placeholder for ours).
    for server in our_servers_in(layout.web):
        parts[server.name] = server.key_part(layout)
    # Images and documents carried in the request are not files in the
    # runtime. Added only when present, so a key for an all-file example is
    # what it always was.
    for kind, field in (("image", "inline_images"),
                        ("document", "inline_documents")):
        inline = [
            hashlib.sha256(part["data"]).hexdigest()
            for part in layout.input_parts
            if part.get("kind") == kind and "data" in part
        ]
        if inline:
            parts[field] = inline
    return hashlib.sha256(
        json.dumps(parts, sort_keys=True).encode()
    ).hexdigest()


def runtime_skill_set(
    layout: RuntimeLayout, versions: Optional[Mapping[str, str]] = None
) -> SkillSet:
    """Build a SkillSet from what was actually assembled.

    Assembly flattens the version directory away -- the SDK looks for
    ``<name>/SKILL.md`` -- so the version labels have to be supplied by the
    caller that chose them. Content is read from the runtime regardless, so
    a runtime whose files were altered after assembly hashes differently
    than the store it came from, which is the honest answer.
    """
    versions = versions or {}
    entries = []
    for path in sorted(layout.skills_root.glob(f"*/{SKILL_FILENAME}")):
        name = path.parent.name
        entries.append(
            SkillSetEntry(
                name=name,
                version=versions.get(name, "unpinned"),
                content_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        )
    return SkillSet(entries=tuple(entries))

