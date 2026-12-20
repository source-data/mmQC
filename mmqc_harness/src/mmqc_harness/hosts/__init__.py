"""The agent runtimes a session can run on, by name.

A host is the code that runs one session on one vendor's agent SDK. Every
host takes the same two things -- the session's content parts and its
options, the shared description of the session that
:func:`mmqc_harness.runtime.session_options` builds from the runtime -- and
translates them for its SDK. It yields the records ``run_session`` reads
(``docs/session-records.md``). What is shared stays outside the hosts: the
trace, the audit, the content builders, pinning and validation.

The caller always names the host. There is no default, so a run never goes to
a vendor nobody chose.
"""

from __future__ import annotations

import importlib
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

__all__ = ["Host", "HOSTS", "PROVIDERS", "get_host", "import_sdk"]


#: Held while a session imports an SDK. The imports are lazy -- the harness
#: and a ``--mock`` run need no SDK -- so it is a run's first sessions that
#: import them, and runs start sessions on several threads at once. The MCP
#: SDK's modules import one another in a cycle (``mcp.server`` -> ``mcp`` ->
#: ``mcp.client`` -> ``mcp.server``): two threads importing it together
#: deadlock, or one is handed a partly initialised module. Under the lock the
#: first import completes before another starts, and later ones find the
#: modules in ``sys.modules``. Reentrant, because a host's loader takes it
#: and its client takes it again.
_IMPORTING = threading.RLock()


def import_sdk(modules: Sequence[str], *, provides: Sequence[str], hint: str) -> None:
    """Import ``modules``, one thread at a time.

    Args:
        modules: Every SDK module the caller's functions import.
        provides: The packages the install extra provides. When one of them
            is missing, raises ``ImportError(hint)``. Any other failure (a
            missing dependency of the SDK, a broken install, an error raised
            while importing) is raised unchanged, so its cause stays visible.
        hint: What to install, such as
            ``pip install "mmqc-harness[claude]"``.
    """
    with _IMPORTING:
        for module in modules:
            try:
                importlib.import_module(module)
            except ModuleNotFoundError as exc:
                missing = exc.name or ""
                if missing and any(
                    package == missing or package.startswith(missing + ".")
                    for package in provides
                ):
                    raise ImportError(hint) from exc
                raise


#: The signature of a host's run function: ``client(parts, options)`` is an
#: async iterator of records.
SessionClient = Callable[..., Any]


@dataclass(frozen=True)
class Host:
    """One agent runtime.

    Attributes:
        name: The provider name a caller passes (``provider=``).
        load_client: Returns the run function. Called only when a session
            runs, so a host's SDK is imported only by those who use it.
        check_before_sending: Called with the fingerprints of the images and
            documents about to be sent; raises if this host would lose or
            mangle them. ``None`` when the host has no such limit.
        tools: The tools the model is offered on this host before anything
            is granted: those that load a skill, and the SDK's own tool for
            the structured answer where it has one. The contract tests hold
            each host to exactly these plus the grant's
            (:mod:`mmqc_harness.grant`).
        external_servers: The MCP servers not of ours this host can be
            granted, by name. Every server of ours
            (:data:`mmqc_harness.servers.OUR_SERVERS`) it carries through
            its SDK's own MCP client; :attr:`servers` lists both.
        vendor_tools: The vendor's own tools this host can be granted, by
            name. A session granted anything the host cannot carry is
            refused before anything is sent, rather than run without it.
        requires: The install that brings the host's SDK, for error messages.
        skill_tools: The names of the tools that load a skill, which the
            skill trace records: ``Skill`` unless the host uses its SDK's own
            mechanism under other names.
        orientation: The harness's default orientation for this host, a
            file beside the harness staged as the runtime's ``CLAUDE.md``
            when the caller gives none. It names the host's skill tools.
    """

    name: str
    load_client: Callable[[], SessionClient]
    check_before_sending: Optional[Callable[[Sequence[Mapping[str, Any]]], None]] = None
    tools: Tuple[str, ...] = ("Skill",)
    external_servers: Tuple[str, ...] = ()
    vendor_tools: Tuple[str, ...] = ()
    requires: str = ""
    skill_tools: Tuple[str, ...] = ("Skill",)
    orientation: str = "CLAUDE.md"

    @property
    def servers(self) -> Tuple[str, ...]:
        """The MCP servers this host can be granted: ours, then the
        external ones it names."""
        from mmqc_harness.servers import OUR_SERVERS

        return tuple(OUR_SERVERS) + self.external_servers

    @property
    def network(self) -> bool:
        """Whether the host can carry any network grant."""
        return bool(self.servers or self.vendor_tools)

    def check_grant(self, grant: Any) -> None:
        """Refuse a grant this host cannot carry.

        Raises:
            ValueError: Naming what cannot be carried.
        """
        missing = [n for n in grant.servers if n not in self.servers] + [
            n for n in grant.vendor_tools if n not in self.vendor_tools
        ]
        if missing:
            raise ValueError(
                f"web= grants {', '.join(missing)}, which the {self.name} "
                "provider cannot carry"
                + (f"; it carries {', '.join(self.network_names)}"
                   if self.network_names else "; it carries no network")
            )

    @property
    def network_names(self) -> Tuple[str, ...]:
        """Every network capability this host can carry."""
        return self.vendor_tools + self.servers


def _claude_sdk() -> SessionClient:
    with _IMPORTING:
        from mmqc_harness.hosts.claude_sdk import claude_sdk_client

    return claude_sdk_client


def _claude_sdk_check(inputs: Sequence[Mapping[str, Any]]) -> None:
    from mmqc_harness.hosts.claude_sdk import check_document_ceiling

    check_document_ceiling(inputs)


def _openai_sdk() -> SessionClient:
    with _IMPORTING:
        from mmqc_harness.hosts.openai_sdk import openai_sdk_client

    return openai_sdk_client


def _google_sdk() -> SessionClient:
    with _IMPORTING:
        from mmqc_harness.hosts.google_sdk import google_sdk_client

    return google_sdk_client


HOSTS: Dict[str, Host] = {
    host.name: host
    for host in (
        Host(
            name="claude-sdk",
            load_client=_claude_sdk,
            check_before_sending=_claude_sdk_check,
            # The CLI's own tool for the structured answer (`output_format`).
            tools=("Skill", "StructuredOutput"),
            # Our servers, and Anthropic's PubMed server (gate 5A).
            external_servers=("pubmed-anthropic",),
            vendor_tools=("WebSearch", "WebFetch"),
            requires='pip install "mmqc-harness[claude]"',
        ),
        Host(
            name="openai-sdk",
            load_client=_openai_sdk,
            # Our servers, through the SDK's MCP client.
            requires='pip install "mmqc-harness[openai-sdk]"',
        ),
        Host(
            name="google-sdk",
            load_client=_google_sdk,
            requires='pip install "mmqc-harness[google-sdk]"',
            # Our servers, through ADK's McpToolset.
            # ADK's SkillToolset (gate 1B): the model loads a skill with
            # load_skill(skill_name).
            skill_tools=("load_skill",),
            tools=("load_skill", "load_skill_resource"),
            # The same orientation, naming ADK's tools instead of `Skill`
            # (Thomas, 2026-12-14).
            orientation="CLAUDE-google-sdk.md",
        ),
    )
}

#: The provider names a caller can pass.
PROVIDERS: Tuple[str, ...] = tuple(HOSTS)


def get_host(provider: Optional[str]) -> Host:
    """The host named ``provider``.

    Raises:
        ValueError: If ``provider`` is missing or names no host. The message
            lists the choices.
    """
    if not provider:
        raise ValueError(
            "provider is required (there is no default): one of "
            + ", ".join(PROVIDERS)
        )
    try:
        return HOSTS[provider]
    except KeyError:
        raise ValueError(
            f"unknown provider {provider!r}: one of " + ", ".join(PROVIDERS)
        ) from None
