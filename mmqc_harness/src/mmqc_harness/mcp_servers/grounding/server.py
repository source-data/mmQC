"""The grounding MCP server: one tool, `ask_web`, a record per session.

One server serves every session of a run. A session names itself and its
controls in HTTP headers its host sends with every request; the model never
sees or sets them:

- `Mmqc-Session`: where its record goes (as for PubMed);
- `Mmqc-Excluded-Works`: JSON, a list of `{"title": ..., "doi": ...}` (G8);
- `Mmqc-On-Excluded`: `withhold` or `flag`, required with excluded works;
- `Mmqc-Blocked-Domains`: comma-separated (G3);
- `Mmqc-Call-Cap`: the questions the session may ask (G9).

None is applied unless given (G3), except the call cap, whose default is the
server's `--call-cap`. There is no date limit (G10): no search backend holds
one. Over stdio (one session per process) the command line gives them all.

The run's budget (`--run-budget-usd`) is counted on the estimated cost of
the questions that reached the backend; cached answers cost nothing.

Every call is appended to `<record dir>/<session>/grounding.jsonl`: the
question, the session's controls, the backend's settings, whether it came
from the cache, the API's responses without their opaque parts, the leakage
check's matches, the usage and estimated cost, and the result or the failure
the model read.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, TextContent
from pydantic import Field, ValidationError

from . import models
from .backend import (
    DEFAULT_CONCURRENCY,
    DEFAULT_EFFORT,
    DEFAULT_MAX_USES,
    DEFAULT_MODEL,
    PRICES,
    PROMPT_VERSION,
    AnthropicBackend,
    BackendFailure,
    Cache,
    estimate_cost,
)
from .leakage import ON_EXCLUDED, ExcludedWork, domain, find_excluded, is_blocked

SESSION_HEADER = "mmqc-session"
EXCLUDED_HEADER = "mmqc-excluded-works"
ON_EXCLUDED_HEADER = "mmqc-on-excluded"
BLOCKED_HEADER = "mmqc-blocked-domains"
CAP_HEADER = "mmqc-call-cap"
RECORD_FILE = "grounding.jsonl"
DEFAULT_CALL_CAP = 10
MAX_QUESTION = 2000
_SESSION = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$")

INSTRUCTIONS = """A web search for checking facts: ask one factual question and get a short answer in segments, each
with the sources and quoted page text it rests on, or marked as having none. A segment without a citation has no
source behind it: the search model's own summary or remark, or a claim it did not cite. A quote shows what a page
says, not that it is right. When to ask, how to phrase a question, and how to read and report the answer: the
`builtin-grounding-search` skill (also this server's prompt of that name)."""

#: The server's skill, offered as an MCP prompt for clients that do not stage it
#: (our hosts stage the file from the package with a `grounding` grant).
SKILL_NAME = "builtin-grounding-search"


@dataclass(frozen=True)
class Controls:
    """What a session asked for: its record, and the controls it set."""

    session: str
    excluded: tuple[ExcludedWork, ...] = ()
    on_excluded: str | None = None
    blocked: tuple[str, ...] = ()
    cap: int = DEFAULT_CALL_CAP

    def record(self) -> dict[str, Any]:
        out: dict[str, Any] = {"call_cap": self.cap}
        if self.excluded:
            out |= {"excluded_works": [w.record() for w in self.excluded], "on_excluded": self.on_excluded}
        if self.blocked:
            out["blocked_domains"] = list(self.blocked)
        return out


def controls_from(values: Mapping[str, str], default_session: str = "default",
                  default_cap: int = DEFAULT_CALL_CAP) -> Controls:
    """A session's controls from its headers (names in lowercase); a
    `ValueError` says what is wrong."""
    session = (values.get(SESSION_HEADER) or "").strip() or default_session
    if not _SESSION.match(session) or ".." in session.split("/"):
        raise ValueError(f"{SESSION_HEADER} {session!r} is not a safe name")
    excluded: tuple[ExcludedWork, ...] = ()
    if (values.get(EXCLUDED_HEADER) or "").strip():
        try:
            listed = json.loads(values[EXCLUDED_HEADER])
        except json.JSONDecodeError as exc:
            raise ValueError(f"{EXCLUDED_HEADER} is not JSON: {exc}") from exc
        if not isinstance(listed, list):
            raise ValueError(f"{EXCLUDED_HEADER} must be a JSON list")
        excluded = tuple(ExcludedWork.parse(w) for w in listed)
    on_excluded = (values.get(ON_EXCLUDED_HEADER) or "").strip().lower() or None
    if on_excluded is not None and on_excluded not in ON_EXCLUDED:
        raise ValueError(f"{ON_EXCLUDED_HEADER} is withhold or flag, not {on_excluded!r}")
    if excluded and on_excluded is None:
        raise ValueError(f"excluded works need {ON_EXCLUDED_HEADER}: withhold or flag (there is no default)")
    blocked = tuple(dict.fromkeys(domain(d) for d in (values.get(BLOCKED_HEADER) or "").split(",") if d.strip()))
    cap = default_cap
    if (values.get(CAP_HEADER) or "").strip():
        try:
            cap = int(values[CAP_HEADER])
        except ValueError as exc:
            raise ValueError(f"{CAP_HEADER} must be a whole number") from exc
        if cap < 0:
            raise ValueError(f"{CAP_HEADER} must be 0 or more")
    return Controls(session=session, excluded=excluded, on_excluded=on_excluded, blocked=blocked, cap=cap)


def headers_for(session: str, *, excluded_works: list[dict[str, str]] | None = None, on_excluded: str | None = None,
                blocked_domains: list[str] | None = None, call_cap: int | None = None) -> dict[str, str]:
    """The headers a session's host sends, checked as the server reads them."""
    sent = {SESSION_HEADER: session}
    if excluded_works:
        sent[EXCLUDED_HEADER] = json.dumps(excluded_works, ensure_ascii=True)
    if on_excluded:
        sent[ON_EXCLUDED_HEADER] = on_excluded
    if blocked_domains:
        sent[BLOCKED_HEADER] = ",".join(blocked_domains)
    if call_cap is not None:
        sent[CAP_HEADER] = str(call_cap)
    controls_from(sent)  # refuse what the server would refuse, before any call
    return sent


@dataclass
class Settings:
    backend: Any
    cache: Cache | None = None
    offline: bool = False
    record_root: Path | None = None
    #: The session and controls of a call that sends no headers (stdio).
    defaults: dict[str, str] = field(default_factory=dict)
    call_cap: int = DEFAULT_CALL_CAP
    run_budget_usd: float | None = None


class Recorder:
    def __init__(self, root: Path | None):
        self.root = root
        self._lock = asyncio.Lock()

    async def write(self, session: str, entry: dict[str, Any]) -> None:
        if self.root is None:
            return
        path = self.root / session / RECORD_FILE
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        async with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)


class Grounding:
    """What the tool does, apart from MCP: count, ask (or read the cache),
    check, record."""

    def __init__(self, settings: Settings):
        if settings.run_budget_usd is not None and getattr(settings.backend, "model", None) not in PRICES:
            raise ValueError(f"no prices for {settings.backend.model!r}: a run budget cannot be counted")
        self.settings = settings
        self.recorder = Recorder(settings.record_root)
        self.calls: dict[str, int] = {}
        self.spent = 0.0
        self._lock = asyncio.Lock()

    def controls(self, headers: Mapping[str, str] | None) -> Controls:
        sent = {k.lower(): v for k, v in (headers or {}).items()}
        merged = {**{k.lower(): v for k, v in self.settings.defaults.items()},
                  **{k: v for k, v in sent.items() if v}}
        try:
            return controls_from(merged, default_cap=self.settings.call_cap)
        except ValueError as exc:
            raise ToolError(f"The server cannot serve this session: {exc}.") from exc

    async def _take_a_call(self, controls: Controls) -> int:
        async with self._lock:
            used = self.calls.get(controls.session, 0)
            if used >= controls.cap:
                raise BackendFailure(f"This session has asked its {controls.cap} questions; answer without "
                                     f"another search.")
            budget = self.settings.run_budget_usd
            if budget is not None and self.spent >= budget:
                raise BackendFailure("The run's search budget is spent; answer without another search.")
            self.calls[controls.session] = used + 1
            return controls.cap - used - 1

    async def ask(self, question: str, headers: Mapping[str, str] | None) -> dict[str, Any]:
        controls = self.controls(headers)
        backend = self.settings.backend
        started = time.time()
        entry: dict[str, Any] = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
                                 "tool": "ask_web", "input": {"question": question},
                                 "controls": controls.record(), "backend": backend.settings()}

        async def fail(message: str, **more: Any) -> None:
            entry.update(more, error=message, seconds=round(time.time() - started, 3))
            await self.recorder.write(controls.session, entry)
            raise ToolError(message)

        question = question.strip()
        if not question:
            await fail("Ask a question.")
        if len(question) > MAX_QUESTION:
            await fail(f"Ask one question, in at most {MAX_QUESTION} characters.")
        try:
            calls_left = await self._take_a_call(controls)
        except BackendFailure as exc:
            await fail(str(exc), refused=True)
        key = Cache.key(backend.settings(), question, list(controls.blocked))
        entry["cache_key"] = key
        answer = self.settings.cache.get(key) if self.settings.cache else None
        entry["cached"] = answer is not None
        if answer is None:
            if self.settings.offline:
                await fail("This server is offline and has no recorded answer to this question.")
            try:
                answer = await backend.ask(question, list(controls.blocked))
            except BackendFailure as exc:
                more: dict[str, Any] = {}
                if exc.responses:
                    cost = estimate_cost(backend.model, exc.usage)
                    async with self._lock:
                        self.spent += cost or 0.0
                    more = {"responses": exc.responses, "usage": exc.usage, "cost_usd": cost}
                await fail(str(exc), **more)
            cost = estimate_cost(backend.model, answer.usage)
            async with self._lock:
                self.spent += cost or 0.0
            entry["cost_usd"] = cost
            if self.settings.cache:
                self.settings.cache.put(key, answer)
        entry |= {"responses": answer.responses, "usage": answer.usage}
        if answer.search_errors:
            entry["search_errors"] = answer.search_errors

        result: dict[str, Any] = {"question": question, "segments": answer.segments, "sources": answer.sources,
                                  "queries": answer.queries, "calls_left": calls_left, "backend": backend.name,
                                  "model": backend.model, "tool": backend.tool}
        withheld: list[str] = []
        # Blocked domains, checked again on what came back.
        slipped = [s["url"] for s in answer.sources if is_blocked(s["url"], controls.blocked)]
        cited_blocked = sorted({c["url"] for seg in answer.segments for c in seg["citations"]
                                if is_blocked(c["url"], controls.blocked)})
        if slipped:
            entry["blocked_sources_returned"] = slipped
            result["sources"] = [s for s in answer.sources if s["url"] not in slipped]
        if cited_blocked:
            withheld.append("it cites a page on a domain this session blocks")
        # The excluded works.
        if controls.excluded:
            quotes = [c for seg in answer.segments for c in seg["citations"]]
            matches = find_excluded(controls.excluded, answer.sources, quotes)
            entry["excluded_works_found"] = matches
            if matches and controls.on_excluded == "withhold":
                withheld.append("a source is one of the works this session excludes")
            elif matches:
                result["excluded_works_found"] = matches
        if withheld:
            result |= {"segments": [], "sources": [], "excluded_works_found": [],
                       "withheld": f"The answer was withheld: {'; and '.join(withheld)}."}
        try:
            data = models.AskResult.model_validate(result).model_dump(mode="json", exclude_defaults=True)
        except ValidationError as exc:
            await fail(f"The server's result did not match its schema ({exc.error_count()} errors).",
                       schema_errors=exc.errors(include_url=False, include_input=False))
        entry |= {"result": data, "seconds": round(time.time() - started, 3)}
        await self.recorder.write(controls.session, entry)
        return data


def build_server(settings: Settings) -> MCPServer:
    server = MCPServer(name="grounding", instructions=INSTRUCTIONS)
    grounding = Grounding(settings)

    @server.tool(description=(
        "Check a fact on the web. Ask one self-contained factual question; a search model searches and answers "
        "from what it finds. The answer comes sentence by sentence, each with its sources and the page text "
        "quoted, or marked cited: false when no source is behind it (the search model's own summary or remark, "
        "or a claim it did not cite). Each question counts against this session's limit. When to ask and how to "
        "read the answer: the builtin-grounding-search skill."))
    async def ask_web(
        question: Annotated[str, Field(description="One factual question, self-contained.")],
        ctx: Context,
    ) -> Annotated[CallToolResult, models.AskResult]:
        data = await grounding.ask(question, ctx.headers if ctx is not None else None)
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
                              structured_content=data)

    @server.prompt(name=SKILL_NAME, title="Grounding search", description=(
        "How to check a fact with ask_web: when to ask, phrasing the question, reading and reporting the answer."))
    def grounding_search_skill() -> str:
        from mmqc_harness.skills import builtin_skills

        (skill,) = [s for s in builtin_skills("grounding") if s["name"] == SKILL_NAME]
        return skill["text"]

    return server


def main(argv: list[str] | None = None) -> None:
    """`mmqc-grounding-server`: serve `ask_web` over stdio (one session) or
    HTTP (every session of a run, each naming itself in its headers). The
    Anthropic key comes from the environment (`ANTHROPIC_API_KEY`, or an
    `ant auth login` profile), never from the command line."""
    p = argparse.ArgumentParser(prog="mmqc-grounding-server", description=main.__doc__)
    p.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8792)
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"The model that searches (default {DEFAULT_MODEL}).")
    p.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max", "api"), default=DEFAULT_EFFORT,
                   help=f"The model's effort (default {DEFAULT_EFFORT}; `api`: the API's own default).")
    p.add_argument("--prompt-version", default=PROMPT_VERSION,
                   help=f"The prompt, prompts/ask_web.v<N>.md (default {PROMPT_VERSION}).")
    p.add_argument("--max-uses", type=int, default=DEFAULT_MAX_USES, help="Searches per question.")
    p.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY, help="API requests at once.")
    p.add_argument("--call-cap", type=int, default=DEFAULT_CALL_CAP,
                   help="Questions a session may ask, unless its header says otherwise.")
    p.add_argument("--run-budget-usd", type=float, help="Stop answering once this much is spent (estimated).")
    p.add_argument("--cache-dir", type=Path, help="Cache answers here (none if not given).")
    p.add_argument("--offline", action="store_true", help="Serve only from the cache.")
    p.add_argument("--record-dir", type=Path, help="Write each session's calls under this directory.")
    p.add_argument("--session", default="default", help="The session of calls that name none (stdio).")
    p.add_argument("--excluded-works", help="stdio: a JSON list of {title, doi}.")
    p.add_argument("--on-excluded", choices=ON_EXCLUDED, help="stdio: withhold or flag.")
    p.add_argument("--blocked-domains", help="stdio: comma-separated domains.")
    args = p.parse_args(argv)
    defaults = {SESSION_HEADER: args.session}
    for header, value in ((EXCLUDED_HEADER, args.excluded_works), (ON_EXCLUDED_HEADER, args.on_excluded),
                          (BLOCKED_HEADER, args.blocked_domains)):
        if value:
            defaults[header] = value
    try:
        controls_from(defaults, default_cap=args.call_cap)
        backend = AnthropicBackend(model=args.model, effort=None if args.effort == "api" else args.effort,
                                   max_uses=args.max_uses, concurrency=args.concurrency,
                                   prompt_version=args.prompt_version)
        settings = Settings(backend=backend, cache=Cache(args.cache_dir) if args.cache_dir else None,
                            offline=args.offline, record_root=args.record_dir, defaults=defaults,
                            call_cap=args.call_cap, run_budget_usd=args.run_budget_usd)
        server = build_server(settings)
    except ValueError as exc:
        p.error(str(exc))
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
