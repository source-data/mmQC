"""The ``claude-sdk`` host: a session on the Claude Agent SDK.

The SDK runs the Claude Code CLI it bundles. The session options are already
in the SDK's own shape (:func:`mmqc_harness.runtime.session_options` was
written for it), so this host passes them through, turning only the hooks
into SDK types, and yields the SDK's messages unchanged: ``run_session``'s
records were modelled on them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from mmqc_harness.hosts import import_sdk
from mmqc_harness.render import render_anthropic

__all__ = ["MAX_DOCUMENT_BYTES", "check_document_ceiling", "check_translation", "claude_sdk_client"]

#: Every SDK module this host's functions import, imported together under the
#: harness's import lock when a session starts (:func:`mmqc_harness.hosts.import_sdk`).
#: ``test_sdk_imports_are_listed`` keeps this in step with the code.
SDK_MODULES = ("claude_agent_sdk",)
#: What the ``claude`` extra installs: a missing one is a missing extra.
SDK_PACKAGES = ("claude_agent_sdk", "mcp")
SDK_HINT = 'The claude-sdk provider needs the Claude Agent SDK: pip install "mmqc-harness[claude]"'


def load_sdk() -> None:
    """Import this host's SDK, under the harness's import lock."""
    import_sdk(SDK_MODULES, provides=SDK_PACKAGES, hint=SDK_HINT)


#: The most a ``claude-sdk`` session carrying a PDF is sent, in bytes: the
#: documents and images of its message together.
#:
#: Above about 19 MB (25 MB once base64-encoded) the Claude Code CLI under the
#: Agent SDK drops document blocks without a word: the session runs, and the
#: model answers that nothing was attached. Measured on 2026-11-26 with
#: claude-agent-sdk 0.2.165, one-page PDFs padded to size: one PDF of 18.5 MB
#: arrived, 19.5 MB did not; two of 15 MB each in one message were both
#: dropped, so the ceiling is on the message, not on each document. Whether
#: images count was not measured; they are counted, as a precaution. The API
#: itself takes more; this is the CLI's ceiling. A session over it is refused
#: before it starts rather than run blind.
MAX_DOCUMENT_BYTES = 18_000_000


def check_document_ceiling(inputs: Sequence[Mapping[str, Any]]) -> None:
    """Refuse a message the CLI would silently strip of its documents.

    ``inputs`` are the fingerprints of what is about to be sent
    (:func:`mmqc_harness.render.image_fingerprints`). Only a message carrying
    a document is held to :data:`MAX_DOCUMENT_BYTES`.

    Raises:
        ValueError: Naming each part and its size.
    """
    if not any(f["kind"] == "document" for f in inputs):
        return
    total = sum(f["bytes"] for f in inputs)
    if total > MAX_DOCUMENT_BYTES:
        raise ValueError(
            f"documents and images over {MAX_DOCUMENT_BYTES:,} bytes in "
            "all would be dropped without notice by the CLI the session "
            f"runs in; got {total:,} bytes: "
            + ", ".join(f"{f['source']} ({f['bytes']:,})" for f in inputs)
        )


def check_translation(options: Mapping[str, Any], grant: Any) -> None:
    """Refuse options that offer the model more, or less, than the grant.

    On this host the grant is translated by
    :func:`mmqc_harness.runtime.session_options` -- the profile human gate
    3B reviewed, kept as it is so that its cache keys hold -- so the host
    checks that translation rather than redoing it: the tools are ``Skill``
    plus the vendor tools granted, the auto-approved ones the same plus the
    granted servers, the MCP servers exactly those granted, every other
    known tool removed by name, and nothing asked (``dontAsk``).

    Raises:
        ValueError: Naming the mismatch.
    """
    from mmqc_harness.runtime import AGENTIC_FORBIDDEN_TOOLS, AGENTIC_PERMISSION_MODE, mcp_session_name

    in_session = sorted({mcp_session_name(name) for name in grant.servers})
    expected_tools = ["Skill", *grant.vendor_tools]
    expected_allowed = [*expected_tools, *(f"mcp__{name}" for name in in_session)]
    problems = []
    if list(options.get("tools") or []) != expected_tools:
        problems.append(f"tools {options.get('tools')} (expected {expected_tools})")
    if sorted(options.get("allowed_tools") or []) != sorted(expected_allowed):
        problems.append(f"allowed_tools {options.get('allowed_tools')} (expected {expected_allowed})")
    if sorted(options.get("mcp_servers") or {}) != in_session:
        problems.append(f"mcp_servers {sorted(options.get('mcp_servers') or {})} "
                        f"(expected {in_session})")
    removed = set(AGENTIC_FORBIDDEN_TOOLS) - set(grant.vendor_tools)
    if not removed <= set(options.get("disallowed_tools") or []):
        problems.append(f"disallowed_tools misses {sorted(removed - set(options.get('disallowed_tools') or []))}")
    if options.get("permission_mode") != AGENTIC_PERMISSION_MODE:
        problems.append(f"permission_mode {options.get('permission_mode')!r}")
    if sorted(options.get("skills") or []) != sorted(grant.skills):
        problems.append("skills differ from the grant's")
    if problems:
        raise ValueError(
            "The claude-sdk options do not match the session's grant: "
            + "; ".join(problems)
        )


def _connect_local_servers(options: Mapping[str, Any], connections: Mapping[str, Any]) -> dict:
    """Put the URL of each of the run's own servers, and the session's
    headers, where the options hold its placeholder
    (:attr:`mmqc_harness.servers.OurServer.placeholder`): the options the
    cache key hashes do not change with the port.

    Raises:
        ValueError: If a local server is granted and no connection was
            given for it.
    """
    from mmqc_harness.servers import OUR_SERVERS

    placeholders = {server.placeholder for server in OUR_SERVERS.values()}
    servers = dict(options.get("mcp_servers") or {})
    for name, config in servers.items():
        if config.get("url") not in placeholders:
            continue
        connection = connections.get(name)
        if not connection:
            raise ValueError(f"The session is granted our {name} server but was given no connection to it")
        servers[name] = {"type": "http", "url": connection["url"], "headers": dict(connection.get("headers") or {})}
    return {**options, "mcp_servers": servers} if servers else dict(options)


#: The end records after which the CLI's non-zero exit says nothing more:
#: the session ran out of turns, or the SDK's structured output gave up.
_ENDINGS_WITHOUT_AN_ANSWER = frozenset({"error_max_turns", "error_max_structured_output_retries"})


async def claude_sdk_client(
    parts: Sequence[Mapping[str, Any]], options: Mapping[str, Any]
):
    """Adapter over the Agent SDK's ``query()``.

    Isolated behind one function so every test can substitute a fake and the
    SDK import stays lazy -- importing it costs a ~200 MB bundled binary's
    worth of path resolution, and a credential-free ``--mock`` run must not
    need it at all.

    ``query`` accepts ``str | AsyncIterable[dict]``. Streaming mode is used
    because the example's content travels with the request, and content
    blocks are how an image gets into an opening message.
    """
    load_sdk()
    from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, ResultError, query

    payload = dict(options)
    grant = payload.pop("grant", None)
    connections = payload.pop("mcp", None) or {}
    if grant is not None:
        check_translation(payload, grant)
    payload = _connect_local_servers(payload, connections)
    # `hooks` travels through session_options() as plain callables so the
    # profile stays reviewable and testable without importing the SDK. Only
    # here, at the boundary, does it become SDK types.
    raw_hooks = payload.pop("hooks", None)
    if raw_hooks:
        payload["hooks"] = {
            event: [HookMatcher(hooks=list(callbacks))]
            for event, callbacks in raw_hooks.items()
        }

    root = Path(payload["cwd"])

    async def message_stream():
        yield {
            "type": "user",
            "message": {
                "role": "user",
                "content": render_anthropic(parts, root),
            },
        }

    # The CLI reports a session that ended without an answer -- out of
    # turns, or its structured output given up -- in its last record, then
    # exits non-zero, which the SDK raises as `ResultError`. The record says
    # it all, and `run_session` reads the outcome from it as on every host;
    # the exception is dropped for those two endings only. Anything else (an
    # API error, a crash) is raised as before.
    ended = None
    try:
        async for message in query(
            prompt=message_stream(), options=ClaudeAgentOptions(**payload)
        ):
            ended = getattr(message, "subtype", None) if getattr(message, "num_turns", None) is not None else ended
            yield message
    except ResultError as exc:
        if ended is None or exc.subtype != ended or ended not in _ENDINGS_WITHOUT_AN_ANSWER:
            raise
