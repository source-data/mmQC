"""Grounding web search as an MCP server of our own (the `grounding-server`
extra; `mmqc-grounding-server` runs it).

One tool, `ask_web`: a factual question in, an answer out in segments, each
with the sources and quoted page text it rests on, or marked as having none.
Behind it, Anthropic's web search on the Messages API (`backend`). The
controls are the caller's and none is applied by default (`leakage`):
excluded works by title and DOI, withheld or flagged; blocked domains; a
cap on questions per session and a budget per run. No date limit: no search
backend holds one. Every call is recorded per session and answers can be
cached. See `server` for how a session names itself.
"""

import importlib
from typing import Any

#: Each public name and the module it comes from. Imported when first used,
#: so that `leakage` (the standard library only) is importable where the
#: `grounding-server` extra is not installed: the harness checks a session's
#: excluded works and blocked domains at assembly.
_FROM = {
    **dict.fromkeys(("DEFAULT_MODEL", "PROMPT_VERSION", "TOOL_VERSION", "Answer", "AnthropicBackend",
                     "BackendFailure", "Cache"), "backend"),
    **dict.fromkeys(("PREPRINT_AND_REVIEW_DOMAINS", "ExcludedWork", "find_excluded", "is_blocked"), "leakage"),
    **dict.fromkeys(("GroundingServer", "grounding_server"), "manager"),
    **dict.fromkeys(("BLOCKED_HEADER", "CAP_HEADER", "EXCLUDED_HEADER", "ON_EXCLUDED_HEADER", "SESSION_HEADER",
                     "Controls", "Grounding", "Settings", "build_server", "controls_from", "headers_for", "main"),
                    "server"),
}

__all__ = sorted(_FROM)


def __getattr__(name: str) -> Any:
    if name not in _FROM:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(importlib.import_module(f".{_FROM[name]}", __name__), name)
