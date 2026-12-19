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

from .backend import DEFAULT_MODEL, PROMPT_VERSION, TOOL_VERSION, Answer, AnthropicBackend, BackendFailure, Cache
from .leakage import PREPRINT_AND_REVIEW_DOMAINS, ExcludedWork, find_excluded, is_blocked
from .manager import GroundingServer, grounding_server
from .server import (BLOCKED_HEADER, CAP_HEADER, EXCLUDED_HEADER, ON_EXCLUDED_HEADER, SESSION_HEADER, Controls,
                     Grounding, Settings, build_server, controls_from, headers_for, main)

__all__ = ["BLOCKED_HEADER", "CAP_HEADER", "DEFAULT_MODEL", "EXCLUDED_HEADER", "ON_EXCLUDED_HEADER",
           "PREPRINT_AND_REVIEW_DOMAINS", "PROMPT_VERSION", "SESSION_HEADER", "TOOL_VERSION", "Answer",
           "AnthropicBackend", "BackendFailure", "Cache", "Controls", "ExcludedWork", "Grounding", "GroundingServer",
           "Settings", "build_server", "controls_from", "find_excluded", "grounding_server", "headers_for",
           "is_blocked", "main"]
