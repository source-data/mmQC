"""The MCP servers of our own that a session may be granted, by name.

Everything the harness needs to know about one of them is here, so that the
runtime, the session, the hosts and the approver run any of them the way they
run PubMed (grounding plan, Milestone 3): its tools, its manager, the headers
a session sends it, its record, its built-in skills, its part of the cache
key, and whether a skill's ``needs`` may grant it.

A caller grants a server by its name (``web=("pubmed",)``); nothing outside
this registry can be granted that way. Nothing here imports a server: the
manager is named, and imported only when a session needs one started.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

__all__ = ["GROUNDING", "OUR_SERVERS", "PUBMED", "GroundingSettings", "OurServer", "our_server"]

_PACKAGE = Path(__file__).resolve().parent


def _session_only(manager: Any, session: str, layout: Any) -> Dict[str, str]:
    return manager.headers(session)


def _no_extra_key(layout: Any) -> Dict[str, Any]:
    return {}


@dataclass(frozen=True)
class OurServer:
    """One server of ours, as the harness runs it.

    Attributes:
        name: The grant name (``web=(name,)``), the name the server answers
            MCP's ``initialize`` with, and its name inside a session: its
            tools are ``mcp__<name>__<tool>`` on ``claude-sdk``.
        title: How messages name it ("PubMed").
        tools: The tools a host offers the model, and no other the server
            may have.
        manager: ``"module:Class"`` of its manager, a
            :class:`mmqc_harness.mcp_servers.local.LocalServer`.
        requires: The install that brings it, for error messages.
        record_file: The session's record, copied beside its trace.
        skills_dir: Where its built-in skills live, under the package.
        builtin_skills: Their names (each ``<skills_dir>/<name>/vN/SKILL.md``).
        grantable_by_needs: Whether a skill's ``needs: [<name>]`` grants it.
        skill_purpose: What its built-in skill is for, in the reminder given
            when the session's first call comes before the skill is loaded.
        schema_file: The module holding its result's ``SCHEMA_VERSION``,
            read as text for the cache key.
        session_headers: ``(manager, session, layout) -> headers``: what the
            session's host sends with every request.
        key_extra: ``layout -> dict``: what of the session's grant, besides
            the schema version and the built-in skill switch, keys it.
        process_settings: ``layout -> dict``: what the server's process is
            started with that the session's answers depend on, as its
            manager's arguments and attributes. A server a session starts is
            started with them; a server given to it must have them.
    """

    name: str
    title: str
    tools: Tuple[str, ...]
    manager: str
    requires: str
    record_file: str
    skills_dir: Optional[str] = None
    builtin_skills: Tuple[str, ...] = ()
    grantable_by_needs: bool = False
    skill_purpose: str = ""
    schema_file: Optional[str] = None
    session_headers: Callable[[Any, str, Any], Dict[str, str]] = field(default=_session_only)
    key_extra: Callable[[Any], Dict[str, Any]] = field(default=_no_extra_key)
    process_settings: Callable[[Any], Dict[str, Any]] = field(default=_no_extra_key)

    @property
    def placeholder(self) -> str:
        """The URL in the session's options until the host connects: the
        server's port is known only once it runs, and the cache key must not
        change with it."""
        return f"<mmqc-{self.name}-server>"

    def is_call(self, tool_name: str) -> bool:
        """Whether a tool call, as a host names it, is to this server."""
        prefix = f"mcp__{self.name}__"
        return tool_name in self.tools or (
            tool_name.startswith(prefix) and tool_name[len(prefix):] in self.tools)

    def schema_version(self) -> str:
        """Its ``SCHEMA_VERSION``, read without importing the server (its
        extra may not be installed where keys are computed)."""
        if self.schema_file is None:
            return "unknown"
        path = _PACKAGE / self.schema_file
        match = re.search(r'^SCHEMA_VERSION = "([^"]+)"', path.read_text(encoding="utf-8"), re.M)
        return match.group(1) if match else "unknown"

    def key_part(self, layout: Any) -> Dict[str, Any]:
        """Its part of a session's cache key."""
        return {"schema_version": self.schema_version(), **self.key_extra(layout),
                "builtin_skill_first": layout.builtin_skill_first}

    def mismatch(self, manager: Any, layout: Any) -> Optional[str]:
        """How a running server differs from what the session was assembled
        for (:attr:`process_settings`), or ``None``."""
        wrong = [f"{k} {getattr(manager, k, None)!r}, not {v!r}"
                 for k, v in self.process_settings(layout).items() if getattr(manager, k, None) != v]
        return "; ".join(wrong) or None

    def manager_class(self) -> Any:
        """Its manager class, imported now."""
        import importlib

        module, _, name = self.manager.partition(":")
        return getattr(importlib.import_module(module), name)


PUBMED = OurServer(
    name="pubmed",
    title="PubMed",
    tools=(
        "search_articles", "get_article_metadata", "find_related_articles",
        "convert_article_ids", "lookup_article_by_citation",
        "get_full_text_article", "lookup_mesh",
    ),
    manager="mmqc_harness.mcp_servers.pubmed.manager:PubMedServer",
    requires='pip install "mmqc-harness[pubmed-server]"',
    record_file="pubmed.jsonl",
    skills_dir="mcp_servers/pubmed/skills",
    builtin_skills=("builtin-pubmed-search",),
    # Gate 5A: a skill that searches the literature brings the search.
    grantable_by_needs=True,
    skill_purpose="It says how to write PubMed queries, read the results and report them.",
    schema_file="mcp_servers/pubmed/models.py",
    # The session's name and its date limit, which the server holds.
    session_headers=lambda manager, session, layout: manager.headers(session, layout.date_limit),
    key_extra=lambda layout: {"date_limit": layout.date_limit},
)

# --- grounding -------------------------------------------------------------------

_GROUNDING = _PACKAGE / "mcp_servers" / "grounding"


def _constant(path: Path, name: str) -> Any:
    """A constant of a module, read as text: the module needs its extra to
    be imported, and keys are computed where it may not be installed."""
    match = re.search(rf'^{name} = (?:"([^"]*)"|(\d+))', path.read_text(encoding="utf-8"), re.M)
    if match is None:
        raise RuntimeError(f"{name} not found in {path}")
    return match.group(1) if match.group(1) is not None else int(match.group(2))


@dataclass(frozen=True)
class GroundingSettings:
    """What a session granted ``grounding`` is searched with (grounding plan,
    Milestone 4), given to :func:`mmqc_harness.assemble_runtime` as
    ``grounding=``. Recorded in the grant and in the cache key.

    The controls are the caller's, and none is set by default (G3):

    Attributes:
        excluded_works: Works the session must not read, each
            ``{"title": ..., "doi": ...}`` (either or both; G8).
        on_excluded: ``"withhold"`` or ``"flag"`` an answer that rests on
            one of them; required with ``excluded_works``.
        blocked_domains: Domains the search does not read.
        call_cap: Questions the session may ask (G9); the server's default
            when not given.

    The server's own settings, which the run's one process holds; the
    server's defaults when not given (gate 2A):

    Attributes:
        model: The model that searches and answers (G2).
        effort: Its effort; ``"api"`` for the API's own default.
        max_uses: Searches per question.
        prompt_version: The search model's prompt,
            ``prompts/ask_web.v<N>.md``.
    """

    excluded_works: Tuple[Mapping[str, str], ...] = ()
    on_excluded: Optional[str] = None
    blocked_domains: Tuple[str, ...] = ()
    call_cap: Optional[int] = None
    model: Optional[str] = None
    effort: Optional[str] = None
    max_uses: Optional[int] = None
    prompt_version: Optional[str] = None

    def resolved(self) -> Dict[str, Any]:
        """Every setting, the server's defaults filled in, checked and
        normalised as the server reads them (DOIs and domains in lowercase).

        Raises:
            ValueError: If a setting is one the server would refuse.
        """
        from mmqc_harness.mcp_servers.grounding.leakage import ExcludedWork, domain

        works = [ExcludedWork.parse(dict(w)).record() for w in self.excluded_works]
        if self.on_excluded not in (None, "withhold", "flag"):
            raise ValueError(f"on_excluded is withhold or flag, not {self.on_excluded!r}")
        if works and self.on_excluded is None:
            raise ValueError("excluded_works need on_excluded: withhold or flag (there is no default)")
        cap = _constant(_GROUNDING / "server.py", "DEFAULT_CALL_CAP") if self.call_cap is None else self.call_cap
        if not isinstance(cap, int) or cap < 0:
            raise ValueError(f"call_cap must be a whole number, 0 or more; got {cap!r}")
        effort = self.effort or _constant(_GROUNDING / "backend.py", "DEFAULT_EFFORT")
        if effort not in ("low", "medium", "high", "xhigh", "max", "api"):
            raise ValueError(f"effort is low, medium, high, xhigh, max or api, not {effort!r}")
        prompt_version = self.prompt_version or _constant(_GROUNDING / "backend.py", "PROMPT_VERSION")
        prompt = _GROUNDING / "prompts" / f"ask_web.v{prompt_version}.md"
        if not prompt.is_file():
            raise ValueError(f"there is no prompt version {prompt_version!r}")
        return {
            "excluded_works": works,
            "on_excluded": self.on_excluded if works else None,
            "blocked_domains": list(dict.fromkeys(domain(d) for d in self.blocked_domains)),
            "call_cap": cap,
            "model": self.model or _constant(_GROUNDING / "backend.py", "DEFAULT_MODEL"),
            "effort": effort,
            "max_uses": self.max_uses or _constant(_GROUNDING / "backend.py", "DEFAULT_MAX_USES"),
            "prompt_version": prompt_version,
            "prompt_sha256": hashlib.sha256(prompt.read_bytes()).hexdigest(),
            "tool": _constant(_GROUNDING / "backend.py", "TOOL_VERSION"),
        }


def _grounding_headers(manager: Any, session: str, layout: Any) -> Dict[str, str]:
    g = layout.grounding
    return manager.headers(session, excluded_works=g["excluded_works"] or None, on_excluded=g["on_excluded"],
                           blocked_domains=g["blocked_domains"] or None, call_cap=g["call_cap"])


def _grounding_key(layout: Any) -> Dict[str, Any]:
    g = dict(layout.grounding)
    # The works by their hash: the key is a digest anyway, and this keeps
    # the titles out of anything that prints its parts.
    works = g.pop("excluded_works")
    g["excluded_works_sha256"] = hashlib.sha256(
        json.dumps(works, sort_keys=True).encode("utf-8")).hexdigest() if works else None
    return g


def _grounding_process(layout: Any) -> Dict[str, Any]:
    g = layout.grounding
    return {"model": g["model"], "effort": None if g["effort"] == "api" else g["effort"],
            "max_uses": g["max_uses"], "prompt_version": g["prompt_version"]}


GROUNDING = OurServer(
    name="grounding",
    title="grounding",
    tools=("ask_web",),
    manager="mmqc_harness.mcp_servers.grounding.manager:GroundingServer",
    requires='pip install "mmqc-harness[grounding-server]"',
    record_file="grounding.jsonl",
    skills_dir="mcp_servers/grounding/skills",
    builtin_skills=("builtin-grounding-search",),
    # Not by a skill's needs: the excluded works are the caller's to set,
    # and a grant made by a skill would come without them.
    grantable_by_needs=False,
    skill_purpose="It says what to ask `ask_web`, and how to read and report its answers.",
    schema_file="mcp_servers/grounding/models.py",
    session_headers=_grounding_headers,
    key_extra=_grounding_key,
    process_settings=_grounding_process,
)


#: Every server of ours, by name, in the order grants list them.
OUR_SERVERS: Dict[str, OurServer] = {PUBMED.name: PUBMED, GROUNDING.name: GROUNDING}


def our_server(name: str) -> OurServer:
    """The server of ours named ``name``.

    Raises:
        KeyError: If there is none.
    """
    return OUR_SERVERS[name]


def our_servers_in(names: Mapping[str, Any] | Tuple[str, ...]) -> Tuple[OurServer, ...]:
    """The servers of ours among ``names``, in registry order."""
    return tuple(server for name, server in OUR_SERVERS.items() if name in names)
