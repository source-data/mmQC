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

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

__all__ = ["OUR_SERVERS", "OurServer", "our_server"]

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

#: Every server of ours, by name, in the order grants list them.
OUR_SERVERS: Dict[str, OurServer] = {PUBMED.name: PUBMED}


def our_server(name: str) -> OurServer:
    """The server of ours named ``name``.

    Raises:
        KeyError: If there is none.
    """
    return OUR_SERVERS[name]


def our_servers_in(names: Mapping[str, Any] | Tuple[str, ...]) -> Tuple[OurServer, ...]:
    """The servers of ours among ``names``, in registry order."""
    return tuple(server for name, server in OUR_SERVERS.items() if name in names)
