"""One grounding server for a run: a local process the sessions share, as
the PubMed server is (`mcp_servers.pubmed.manager`)::

    with grounding_server(cache_dir=..., record_dir=...) as grounding:
        ...  # each session's host sends grounding.headers(session, ...)

One process holds the run's budget and the limit on API requests at once,
however many sessions ask. The Anthropic key comes from the environment,
which the process inherits; it is never on its command line.

What starting, waiting and stopping share with PubMed's is in
:class:`mmqc_harness.mcp_servers.local.LocalServer`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..local import LocalServer
from .backend import DEFAULT_CONCURRENCY, DEFAULT_EFFORT, DEFAULT_MAX_USES, DEFAULT_MODEL, PRICES, PROMPT_VERSION
from .server import DEFAULT_CALL_CAP, RECORD_FILE, headers_for

__all__ = ["GroundingServer", "grounding_server"]


class GroundingServer(LocalServer):
    """The grounding server as a local process, started and stopped by its
    owner.

    Args:
        model: The model that searches and answers (default Sonnet 5.5, gate 2A).
        effort: Its effort (medium by default), or the API's default when `None`.
        max_uses: Searches per question.
        prompt_version: The prompt, ``prompts/ask_web.v<N>.md``.
        concurrency: API requests at once, across the run.
        call_cap: Questions a session may ask unless its headers say
            otherwise (G9).
        run_budget_usd: Stop answering once this much is spent (estimated).
        cache_dir: Cache answers here (none if not given).
        record_dir: Where each session's record goes, as
            ``<record_dir>/<session>/grounding.jsonl``; a temporary directory,
            removed at the end, if not given.
        offline: Serve only from the cache.
        host, port, startup_timeout: As for the PubMed server.
    """

    name = "grounding"
    title = "grounding"
    module = "mmqc_harness.mcp_servers.grounding.server"
    record_file = RECORD_FILE

    def __init__(self, *, model: str = DEFAULT_MODEL, effort: str | None = DEFAULT_EFFORT,
                 max_uses: int = DEFAULT_MAX_USES, prompt_version: str = PROMPT_VERSION,
                 concurrency: int = DEFAULT_CONCURRENCY, call_cap: int = DEFAULT_CALL_CAP,
                 run_budget_usd: float | None = None, cache_dir: Path | None = None,
                 record_dir: Path | None = None, offline: bool = False, host: str = "127.0.0.1",
                 port: int | None = None, startup_timeout: float = 30.0):
        if run_budget_usd is not None and model not in PRICES:
            raise ValueError(f"no prices for {model!r}: a run budget cannot be counted")
        super().__init__(cache_dir=cache_dir, record_dir=record_dir, offline=offline, host=host, port=port,
                         startup_timeout=startup_timeout)
        self.model, self.effort, self.max_uses, self.prompt_version = model, effort, max_uses, prompt_version
        self.concurrency, self.call_cap, self.run_budget_usd = concurrency, call_cap, run_budget_usd

    def headers(self, session: str, *, excluded_works: list[dict[str, str]] | None = None,
                on_excluded: str | None = None, blocked_domains: list[str] | None = None,
                call_cap: int | None = None) -> dict[str, str]:
        """What a session's host sends with every request: its name and the
        controls it sets, none by default (G3)."""
        return headers_for(session, excluded_works=excluded_works, on_excluded=on_excluded,
                           blocked_domains=blocked_domains, call_cap=call_cap)

    def server_args(self) -> list[str]:
        args = ["--model", self.model, "--effort", self.effort or "api", "--max-uses", str(self.max_uses),
                "--prompt-version", self.prompt_version, "--concurrency", str(self.concurrency),
                "--call-cap", str(self.call_cap)]
        if self.run_budget_usd is not None:
            args += ["--run-budget-usd", str(self.run_budget_usd)]
        return args


def grounding_server(**kwargs: Any) -> GroundingServer:
    """A :class:`GroundingServer`, to open with ``with``."""
    return GroundingServer(**kwargs)
