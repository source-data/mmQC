"""What a session may do, as one object every host translates.

Confinement used to mean removing tools from Claude Code until only `Skill`
remained. That does not carry over to every SDK (ADK loads skills through its
own tools), so it is stated as capabilities instead (pan-provider plan,
Milestone 3; ``thinking/harness-own-vs-open-source.md``):

* **reads** only within the runtime: the skill closure and the inputs, which
  travel in the request;
* **no writes**: the answer comes back as the session's result, and the
  runner writes it;
* **network** only through what is granted: MCP servers by name, or the
  vendor's own tools by name; nothing by default;
* **the skill closure and the orientation**, nothing else;
* **a schema-bound answer**, validated by us;
* **every tool call audited**, before it runs.

Only the network is granted per session; the rest is fixed. A :class:`Grant`
says what one session got. Each host offers the model its own tools for
loading skills (:attr:`mmqc_harness.hosts.Host.skill_tools_offered`) plus
exactly what the grant names, and refuses a grant it cannot carry before
anything is sent, rather than running without it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Tuple

__all__ = ["Grant", "grant_for", "grant_from_options"]


@dataclass(frozen=True)
class Grant:
    """What one session may use.

    Attributes:
        skills: The skill pool, by name: the assembled closure. ``None``
            only for a host called directly with options that name no pool:
            every skill in the runtime.
        servers: The MCP servers granted, by name (none by default).
        vendor_tools: The vendor's own tools granted, by name (none by
            default; ``WebSearch`` and ``WebFetch`` on ``claude-sdk``).
        schema: The JSON Schema the answer is held to.
    """

    skills: Optional[Tuple[str, ...]]
    servers: Tuple[str, ...] = ()
    vendor_tools: Tuple[str, ...] = ()
    schema: Mapping[str, Any] = field(default_factory=dict)
    #: The latest entry date our PubMed server shows this session.
    date_limit: Optional[str] = None
    #: What our grounding server searches with for this session.
    grounding: Optional[Mapping[str, Any]] = None
    #: Capabilities asked for and dropped because another excludes them.
    dropped: Tuple[str, ...] = ()
    #: The built-in skills staged with the granted servers (name, source,
    #: version, SHA-256), and whether they were turned off.
    builtin_skills: Tuple[Mapping[str, str], ...] = ()
    #: Whether a server's first call before its built-in skill is loaded is
    #: refused, once per session and server.
    builtin_skill_first: bool = False

    @property
    def network(self) -> Tuple[str, ...]:
        """Everything granted that reaches the network."""
        return self.vendor_tools + self.servers

    def record(self) -> Dict[str, Any]:
        """The grant as the audit keeps it (the schema by its absence or not:
        its hash is in the cache key already)."""
        record: Dict[str, Any] = {
            "skills": None if self.skills is None else list(self.skills),
            "servers": list(self.servers),
            "vendor_tools": list(self.vendor_tools),
            "schema": bool(self.schema),
        }
        # Only when there is something to say, so a grant without our
        # server is recorded as before.
        if self.date_limit:
            record["date_limit"] = self.date_limit
        if self.grounding:
            record["grounding"] = dict(self.grounding)
        if self.dropped:
            record["dropped"] = list(self.dropped)
        if self.builtin_skills:
            record["builtin_skills"] = [dict(s) for s in self.builtin_skills]
            record["builtin_skill_first"] = "once" if self.builtin_skill_first else False
        return record


def grant_for(layout: Any) -> Grant:
    """The grant of an assembled runtime.

    The skills are those assembled, the network capabilities those the
    caller granted with ``web=``, split into MCP servers and vendor tools,
    and the schema the entry point's.
    """
    from mmqc_harness.runtime import AGENTIC_WEB_TOOLS, _leaf_schema, mcp_server_configs
    from mmqc_harness.skills import SKILL_FILENAME

    return Grant(
        skills=tuple(sorted(
            path.parent.name for path in layout.skills_root.glob(f"*/{SKILL_FILENAME}")
        )),
        servers=tuple(name for name in layout.web if name in mcp_server_configs()),
        vendor_tools=tuple(name for name in layout.web if name in AGENTIC_WEB_TOOLS),
        schema=_leaf_schema(layout),
        date_limit=getattr(layout, "date_limit", None),
        grounding=getattr(layout, "grounding", None),
        dropped=tuple(getattr(layout, "web_dropped", ())),
        builtin_skills=tuple(getattr(layout, "builtin_skills", ())),
        builtin_skill_first=bool(getattr(layout, "builtin_skill_first", False)),
    )


def grant_from_options(options: Mapping[str, Any], *, provider: str) -> Grant:
    """The grant a host translates: ``options["grant"]``, which
    ``run_session`` sets, or for a host called directly the one the options
    describe (their ``skills`` and ``output_format``, nothing granted).

    A grant the host cannot carry is refused, though ``run_session``
    refuses it first.

    Raises:
        ValueError: If the grant names a server or a vendor tool the host
            cannot carry.
    """
    grant = options.get("grant")
    if grant is None:
        pool = options.get("skills")
        grant = Grant(
            skills=None if pool is None else tuple(pool),
            schema=(options.get("output_format") or {}).get("schema") or {},
        )
    from mmqc_harness.hosts import get_host

    get_host(provider).check_grant(grant)
    return grant
