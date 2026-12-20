"""The search behind `ask_web`: one interface, one implementation today.

A backend takes a question and the blocked domains and returns an `Answer`:
the answer in segments with their citations, the sources, the queries sent,
the usage and the response itself (for the record). The interface names no
vendor, so another backend can sit behind it later (phase 2 plan, G1).

`AnthropicBackend` makes one Messages API call with Anthropic's web search
(`web_search_20250305`: its citations carry the page text they rest on;
`_20260318` returned none in the demo, 2026-12-17). The inner model gets the
system prompt (`prompts/`) and the question, nothing else: no manuscript, no
skills, no other tool, so a page cannot reach the session that asked. A turn
the API pauses (`pause_turn`) is continued; a refusal is a failure the session
reads. The SDK retries 429, 5xx and overloaded answers with backoff.

Responses are kept without their opaque parts (`encrypted_content`,
`encrypted_index`, `signature`), which only Anthropic can read, in the
record and the cache.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from .models import SCHEMA_VERSION

TOOL_VERSION = "web_search_20250305"
DEFAULT_MODEL = "claude-sonnet-5-5"  # gate 2A
DEFAULT_EFFORT = "medium"  # gate 2A: Sonnet 5.5's own default is high
DEFAULT_MAX_USES = 5  # gate 2A: 3 left a four-part question incomplete
MAX_TOKENS = 8192
#: Continuations of a paused turn before giving up.
MAX_CONTINUATIONS = 3
#: Requests to the API at once, across every session of a run.
DEFAULT_CONCURRENCY = 8
#: The system prompt: `prompts/ask_web.v<PROMPT_VERSION>.md` (v1 gate 1A; v2 after gate 2A,
#: approved 2026-12-20).
PROMPT_VERSION = "2"

#: Dollars per million input and output tokens, and per search, to estimate a
#: call's cost for the run budget (G9). Anthropic's list prices, 2026-12-18;
#: Haiku 5.5's apply to prompts up to 100K tokens.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
SEARCH_PRICE = 0.01

_OPAQUE = ("encrypted_content", "encrypted_index", "signature")

Send = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class BackendFailure(Exception):
    """A question the backend did not answer; the message is for the model.
    What the API sent back, if anything, goes to the record."""

    def __init__(self, message: str, *, responses: list[dict[str, Any]] | None = None,
                 usage: dict[str, Any] | None = None):
        super().__init__(message)
        self.responses = responses or []
        self.usage = usage or {}


def prompt_text(version: str = PROMPT_VERSION) -> str:
    return resources.files(__package__).joinpath("prompts", f"ask_web.v{version}.md").read_text(encoding="utf-8")


def stripped(value: Any) -> Any:
    """The response without the parts only Anthropic can read."""
    if isinstance(value, dict):
        return {k: stripped(v) for k, v in value.items() if k not in _OPAQUE}
    if isinstance(value, list):
        return [stripped(v) for v in value]
    return value


def estimate_cost(model: str, usage: dict[str, Any]) -> float | None:
    """The call's estimated cost in dollars; `None` for a model without prices."""
    if model not in PRICES:
        return None
    per_in, per_out = PRICES[model]
    tokens_in = sum(usage.get(k) or 0 for k in
                    ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    searches = (usage.get("server_tool_use") or {}).get("web_search_requests") or 0
    return round(tokens_in * per_in / 1e6 + (usage.get("output_tokens") or 0) * per_out / 1e6
                 + searches * SEARCH_PRICE, 6)


@dataclass
class Answer:
    segments: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    queries: list[str]
    usage: dict[str, Any]
    #: The API's responses, stripped, one per request (more after a pause).
    responses: list[dict[str, Any]] = field(default_factory=list)
    search_errors: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"segments": self.segments, "sources": self.sources, "queries": self.queries, "usage": self.usage,
                "responses": self.responses, "search_errors": self.search_errors}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Answer:
        return cls(**data)


#: Abbreviations a sentence does not end at.
_ABBREVIATIONS = ("e.g.", "i.e.", "et al.", "vs.", "cf.", "fig.", "figs.", "ca.", "approx.", "no.", "dr.", "sp.",
                  "spp.", "st.", "ref.", "refs.", "vol.", "eq.")
#: A sentence of fewer words joins the next one ("Yes." with what follows).
MIN_SENTENCE_WORDS = 3


def _sentence_ends(text: str) -> list[int]:
    """Where each sentence ends, the whitespace after it included: at a line
    break (a list item, a heading, a paragraph) or after `.`, `!`, `?` (and
    closing markup) followed by a space, except after an abbreviation."""
    ends: list[int] = []
    for m in re.finditer(r"\n+|(?<=[.!?])[*_\])\"'']*[ \t]+", text):
        if not m.group().startswith("\n"):
            before = text[:m.start()].lower()
            if any(before.endswith(a) for a in _ABBREVIATIONS):
                continue
        ends.append(m.end())
    if not ends or ends[-1] < len(text):
        ends.append(len(text))
    return ends


def by_sentence(pieces: list[tuple[str, list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    """The answer as sentences, from the pieces the API cuts it into (it cuts
    before and after each cited phrase). Each sentence takes the citations of
    every piece in it, so `cited: false` means a whole sentence with no
    source behind it. The sentences, joined, are the answer as written."""
    text = "".join(t for t, _ in pieces)
    spans, at = [], 0
    for t, cites in pieces:
        spans.append((at, at + len(t), cites))
        at += len(t)
    sentences: list[dict[str, Any]] = []
    start = 0
    for end in _sentence_ends(text):
        chunk = text[start:end]
        if sentences and not chunk.strip():
            sentences[-1]["text"] += chunk
        else:
            sentences.append({"text": chunk, "start": start, "end": end})
        start = end
    merged: list[dict[str, Any]] = []
    for sent in sentences:
        if merged and len(re.findall(r"\w+", merged[-1]["text"])) < MIN_SENTENCE_WORDS:
            merged[-1]["text"] += sent["text"]
            merged[-1]["end"] = sent["end"]
        else:
            merged.append(sent)
    out = []
    for sent in merged:
        citations, seen = [], set()
        for a, b, cites in spans:
            if a < sent["end"] and b > sent["start"]:
                for c in cites:
                    key = (c.get("url"), c.get("quote"))
                    if key not in seen:
                        seen.add(key)
                        citations.append(c)
        if sent["text"].strip():
            out.append({"text": sent["text"], "cited": bool(citations), "citations": citations})
    return out


def parse_content(content: list[dict[str, Any]]) -> tuple[list[dict], list[dict], list[str], list[str]]:
    """Segments (sentences), sources, queries and search errors from a turn's
    blocks. The answer is the text after the last search; text written
    between searches is the model's working, not its answer."""
    pieces: list[tuple[str, list[dict[str, Any]]]] = []
    sources: list[dict[str, Any]] = []
    queries: list[str] = []
    errors: list[str] = []
    seen: set[str] = set()
    for b in content:
        kind = b.get("type")
        if kind == "server_tool_use" and b.get("name") == "web_search":
            pieces = []
            q = (b.get("input") or {}).get("query")
            if q:
                queries.append(q)
        elif kind == "web_search_tool_result":
            results = b.get("content")
            if isinstance(results, list):
                for r in results:
                    url = r.get("url")
                    if url and url not in seen:
                        seen.add(url)
                        sources.append({k: v for k, v in (("url", url), ("title", r.get("title")),
                                                         ("page_age", r.get("page_age"))) if v})
            elif isinstance(results, dict):
                errors.append(results.get("error_code") or "unknown")
        elif kind == "text":
            citations = [{k: v for k, v in (("url", c.get("url")), ("title", c.get("title")),
                                            ("quote", c.get("cited_text") or "")) if v is not None}
                         for c in (b.get("citations") or []) if c.get("url")]
            pieces.append((b.get("text") or "", citations))
    return by_sentence(pieces), sources, queries, errors


def _add_usage(total: dict[str, Any], usage: dict[str, Any]) -> None:
    for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        total[k] = (total.get(k) or 0) + (usage.get(k) or 0)
    searches = (usage.get("server_tool_use") or {}).get("web_search_requests") or 0
    total.setdefault("server_tool_use", {"web_search_requests": 0})
    total["server_tool_use"]["web_search_requests"] += searches


class AnthropicBackend:
    """Anthropic's web search on the Messages API.

    Args:
        model: The model that searches and answers (Sonnet 5.5 by default, gate 2A).
        effort: `output_config.effort` (medium by default, gate 2A), or the API's default when `None`.
        max_uses: Searches the model may run per question.
        concurrency: Requests to the API at once.
        send: The call itself, a request in and the response's JSON out; by
            default the Anthropic SDK (key from the environment or `ant auth`).
            Tests pass recorded responses.
    """

    name = "anthropic"
    tool = TOOL_VERSION

    def __init__(self, *, model: str = DEFAULT_MODEL, effort: str | None = DEFAULT_EFFORT,
                 max_uses: int = DEFAULT_MAX_USES, concurrency: int = DEFAULT_CONCURRENCY,
                 send: Send | None = None, prompt_version: str = PROMPT_VERSION):
        if max_uses < 1:
            raise ValueError("max_uses must be at least 1")
        self.model, self.effort, self.max_uses = model, effort, max_uses
        self.prompt_version = prompt_version
        self.system = prompt_text(prompt_version)
        self._send = send
        self._client: Any = None
        self._gate = asyncio.Semaphore(concurrency)

    def settings(self) -> dict[str, Any]:
        """What decides an answer, besides the question and blocked domains:
        in the cache key and every record."""
        return {"backend": self.name, "model": self.model, "effort": self.effort, "tool": self.tool,
                "max_uses": self.max_uses, "prompt_version": self.prompt_version,
                "prompt_sha256": hashlib.sha256(self.system.encode()).hexdigest(),
                "schema_version": SCHEMA_VERSION}

    def request(self, question: str, blocked: list[str]) -> dict[str, Any]:
        tool: dict[str, Any] = {"type": self.tool, "name": "web_search", "max_uses": self.max_uses}
        if blocked:
            tool["blocked_domains"] = list(blocked)
        request: dict[str, Any] = {"model": self.model, "max_tokens": MAX_TOKENS, "system": self.system,
                                   "tools": [tool], "messages": [{"role": "user", "content": question}]}
        if self.effort:
            request["output_config"] = {"effort": self.effort}
        return request

    async def _sdk_send(self, request: dict[str, Any]) -> dict[str, Any]:
        import anthropic

        if self._client is None:
            self._client = anthropic.AsyncAnthropic(max_retries=4)
        try:
            raw = await self._client.messages.with_raw_response.create(**request)
        except anthropic.APIStatusError as exc:
            raise BackendFailure(f"The search service refused the request (HTTP {exc.status_code}); "
                                 f"try again later or answer without it.") from exc
        except anthropic.APIError as exc:
            raise BackendFailure(f"The search service did not answer ({type(exc).__name__}); "
                                 f"try again later or answer without it.") from exc
        return json.loads(raw.http_response.text)

    async def ask(self, question: str, blocked: list[str]) -> Answer:
        request = self.request(question, blocked)
        send = self._send or self._sdk_send
        content: list[dict[str, Any]] = []
        usage: dict[str, Any] = {}
        responses: list[dict[str, Any]] = []
        async with self._gate:
            for _ in range(MAX_CONTINUATIONS + 1):
                body = await send(request)
                responses.append(stripped(body))
                content += body.get("content") or []
                _add_usage(usage, body.get("usage") or {})
                stop = body.get("stop_reason")
                if stop != "pause_turn":
                    break
                # Continue the paused turn: send it back as it came.
                request = {**request, "messages": [request["messages"][0],
                                                   {"role": "assistant", "content": content}]}
            else:
                raise BackendFailure("The search did not finish its answer; ask a narrower question.",
                                     responses=responses, usage=usage)
        if stop == "refusal":
            raise BackendFailure("The search model declined to answer this question.", responses=responses,
                                 usage=usage)
        segments, sources, queries, errors = parse_content(content)
        if not segments:
            detail = f" (search errors: {', '.join(errors)})" if errors else ""
            raise BackendFailure(f"The search returned no answer{detail}; try again or rephrase the question.",
                                 responses=responses, usage=usage)
        return Answer(segments=segments, sources=sources, queries=queries, usage=usage,
                      responses=responses, search_errors=errors)


@dataclass
class Cache:
    """Answers on disk, one JSON file per question and settings."""

    root: Path

    @staticmethod
    def key(settings: dict[str, Any], question: str, blocked: list[str]) -> str:
        blob = json.dumps([settings, question.strip(), sorted(blocked)], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> Answer | None:
        path = self._path(key)
        if not path.is_file():
            return None
        return Answer.from_json(json.loads(path.read_text(encoding="utf-8")))

    def put(self, key: str, answer: Answer) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(answer.to_json(), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
