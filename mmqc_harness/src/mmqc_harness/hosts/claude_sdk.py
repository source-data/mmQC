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

from mmqc_harness.render import render_anthropic

__all__ = ["MAX_DOCUMENT_BYTES", "check_document_ceiling", "claude_sdk_client"]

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
    try:
        from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, ResultError, query
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise ImportError(
            "The claude-sdk provider needs the Claude Agent SDK: "
            'pip install "mmqc-harness[claude]"'
        ) from exc

    payload = dict(options)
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
