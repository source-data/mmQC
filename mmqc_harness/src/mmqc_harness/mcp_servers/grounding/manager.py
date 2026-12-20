"""One grounding server for a run: a local process the sessions share, as
the PubMed server is (`mcp_servers.pubmed.manager`)::

    with grounding_server(cache_dir=..., record_dir=...) as grounding:
        ...  # each session's host sends grounding.headers(session, ...)

One process holds the run's budget and the limit on API requests at once,
however many sessions ask. The Anthropic key comes from the environment,
which the process inherits; it is never on its command line.

Milestone 3 of the grounding plan merges this with the PubMed manager.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from .backend import DEFAULT_CONCURRENCY, DEFAULT_EFFORT, DEFAULT_MAX_USES, PROMPT_VERSION, DEFAULT_MODEL, PRICES
from .server import DEFAULT_CALL_CAP, RECORD_FILE, headers_for

__all__ = ["GroundingServer", "grounding_server"]

_INITIALIZE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "mmqc-harness", "version": "0"}},
}


def _free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


class GroundingServer:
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

    def __init__(self, *, model: str = DEFAULT_MODEL, effort: str | None = DEFAULT_EFFORT, max_uses: int = DEFAULT_MAX_USES,
                 prompt_version: str = PROMPT_VERSION, concurrency: int = DEFAULT_CONCURRENCY,
                 call_cap: int = DEFAULT_CALL_CAP,
                 run_budget_usd: float | None = None, cache_dir: Path | None = None,
                 record_dir: Path | None = None, offline: bool = False, host: str = "127.0.0.1",
                 port: int | None = None, startup_timeout: float = 30.0):
        if run_budget_usd is not None and model not in PRICES:
            raise ValueError(f"no prices for {model!r}: a run budget cannot be counted")
        self.model, self.effort, self.max_uses, self.prompt_version = model, effort, max_uses, prompt_version
        self.concurrency, self.call_cap, self.run_budget_usd = concurrency, call_cap, run_budget_usd
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._own_records = record_dir is None
        self.record_dir = Path(record_dir) if record_dir is not None else None
        self.offline = offline
        self.host, self.port, self.startup_timeout = host, port, startup_timeout
        self._process: subprocess.Popen | None = None
        self._log: Any = None

    @property
    def url(self) -> str:
        if self.port is None:
            raise RuntimeError("The grounding server is not started.")
        return f"http://{self.host}:{self.port}/mcp"

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def headers(self, session: str, *, excluded_works: list[dict[str, str]] | None = None,
                on_excluded: str | None = None, blocked_domains: list[str] | None = None,
                call_cap: int | None = None) -> dict[str, str]:
        """What a session's host sends with every request: its name and the
        controls it sets, none by default (G3)."""
        return headers_for(session, excluded_works=excluded_works, on_excluded=on_excluded,
                           blocked_domains=blocked_domains, call_cap=call_cap)

    def record_of(self, session: str) -> Path:
        assert self.record_dir is not None
        return self.record_dir / session / RECORD_FILE

    def copy_record(self, session: str, destination: Path) -> bool:
        """Copy a session's record to ``destination``; ``False`` if the
        session asked nothing."""
        source = self.record_of(session)
        if not source.is_file():
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        return True

    def command(self) -> list[str]:
        assert self.record_dir is not None and self.port is not None
        command = [sys.executable, "-m", "mmqc_harness.mcp_servers.grounding.server",
                   "--transport", "streamable-http", "--host", self.host, "--port", str(self.port),
                   "--record-dir", str(self.record_dir), "--model", self.model,
                   "--effort", self.effort or "api", "--max-uses", str(self.max_uses),
                   "--prompt-version", self.prompt_version, "--concurrency", str(self.concurrency),
                   "--call-cap", str(self.call_cap)]
        if self.run_budget_usd is not None:
            command += ["--run-budget-usd", str(self.run_budget_usd)]
        if self.cache_dir is not None:
            command += ["--cache-dir", str(self.cache_dir)]
        if self.offline:
            command.append("--offline")
        return command

    def start(self) -> GroundingServer:
        if self.running:
            return self
        if self.record_dir is None:
            self.record_dir = Path(tempfile.mkdtemp(prefix="mmqc-grounding-records-"))
        self.record_dir.mkdir(parents=True, exist_ok=True)
        if self.port is None:
            self.port = _free_port(self.host)
        self._log = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        self._process = subprocess.Popen(self.command(), stdout=self._log, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, env=os.environ.copy())
        try:
            self._wait_until_answering()
        except BaseException:
            self.stop()
            raise
        return self

    def _wait_until_answering(self) -> None:
        deadline = time.monotonic() + self.startup_timeout
        last = "no answer"
        with httpx.Client(timeout=2.0) as client:
            while time.monotonic() < deadline:
                if self._process is not None and self._process.poll() is not None:
                    raise RuntimeError(f"The grounding server exited ({self._process.returncode}): {self._output()}")
                try:
                    answer = client.post(self.url, json=_INITIALIZE,
                                         headers={"Accept": "application/json, text/event-stream"})
                    if answer.status_code == 200 and '"grounding"' in answer.text:
                        return
                    last = f"HTTP {answer.status_code}"
                except httpx.TransportError as exc:
                    last = type(exc).__name__
                time.sleep(0.1)
        raise RuntimeError(f"The grounding server did not answer at {self.url} within {self.startup_timeout:g} s "
                           f"({last}): {self._output()}")

    def _output(self) -> str:
        if self._log is None:
            return ""
        self._log.seek(0)
        return self._log.read()[-2000:].strip()

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if self._log is not None:
            self._log.close()
            self._log = None
        if self._own_records and self.record_dir is not None:
            shutil.rmtree(self.record_dir, ignore_errors=True)
            self.record_dir = None

    def __enter__(self) -> GroundingServer:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    async def __aenter__(self) -> GroundingServer:
        return self.start()

    async def __aexit__(self, *exc: Any) -> None:
        self.stop()


def grounding_server(**kwargs: Any) -> GroundingServer:
    """A :class:`GroundingServer`, to open with ``with``."""
    return GroundingServer(**kwargs)
