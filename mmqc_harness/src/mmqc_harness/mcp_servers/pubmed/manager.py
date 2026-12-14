"""One PubMed server for a run: a local process the sessions share.

NCBI's rate limit is per key and a run has many sessions at once, so the
server runs once per run, over Streamable HTTP on the loopback interface,
rather than once per session over stdio (pan-provider plan, Milestone 5,
gate 5A). A run opens it around its sessions::

    with pubmed_server(cache_dir=..., record_dir=...) as pubmed:
        ...  # run_session(..., pubmed=pubmed) for each session

and each session's host sends :meth:`PubMedServer.headers`: the session's
name, where the server writes its record, and its date limit. The server
holds the limit; the model never sees or sets either header.

The NCBI key and contact email come from the environment
(``NCBI_API_KEY``, ``NCBI_EMAIL``), which the process inherits; they are
never put on its command line.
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

from .dates import DateLimit
from .server import LIMIT_HEADER, RECORD_FILE, SESSION_HEADER

__all__ = ["PubMedServer", "pubmed_server"]

_INITIALIZE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "mmqc-harness", "version": "0"}},
}


def _free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


class PubMedServer:
    """The PubMed server as a local process, started and stopped by its
    owner.

    Args:
        cache_dir: Cache NCBI's answers here (none if not given).
        record_dir: Where each session's record goes, as
            ``<record_dir>/<session>/pubmed.jsonl``. A temporary directory,
            removed at the end, if not given: the session copies its own
            record out first (:meth:`copy_record`).
        offline: Serve only from the cache.
        date_limit: A ceiling for every session's limit (YYYY/MM/DD).
        host: The interface to listen on; loopback only, by default.
        port: The port; a free one if not given.
        startup_timeout: Seconds to wait for the server to answer.
    """

    name = "pubmed"

    def __init__(self, *, cache_dir: Path | None = None, record_dir: Path | None = None, offline: bool = False,
                 date_limit: str | None = None, host: str = "127.0.0.1", port: int | None = None,
                 startup_timeout: float = 30.0):
        if date_limit is not None:
            DateLimit.parse(date_limit)  # refuse a bad ceiling before starting anything
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._own_records = record_dir is None
        self.record_dir = Path(record_dir) if record_dir is not None else None
        self.offline = offline
        self.date_limit = date_limit
        self.host = host
        self.port = port
        self.startup_timeout = startup_timeout
        self._process: subprocess.Popen | None = None
        self._log: Any = None

    @property
    def url(self) -> str:
        if self.port is None:
            raise RuntimeError("The PubMed server is not started.")
        return f"http://{self.host}:{self.port}/mcp"

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def headers(self, session: str, date_limit: str | None = None) -> dict[str, str]:
        """What a session's host sends with every request: its name and,
        if it has one, its date limit."""
        sent = {SESSION_HEADER: session}
        if date_limit:
            sent[LIMIT_HEADER] = date_limit
        return sent

    def record_of(self, session: str) -> Path:
        """Where the server writes a session's record."""
        assert self.record_dir is not None
        return self.record_dir / session / RECORD_FILE

    def copy_record(self, session: str, destination: Path) -> bool:
        """Copy a session's record to ``destination``; ``False`` if the
        session made no PubMed call."""
        source = self.record_of(session)
        if not source.is_file():
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        return True

    def start(self) -> PubMedServer:
        if self.running:
            return self
        if self.record_dir is None:
            self.record_dir = Path(tempfile.mkdtemp(prefix="mmqc-pubmed-records-"))
        self.record_dir.mkdir(parents=True, exist_ok=True)
        if self.port is None:
            self.port = _free_port(self.host)
        command = [sys.executable, "-m", "mmqc_harness.mcp_servers.pubmed.server",
                   "--transport", "streamable-http", "--host", self.host, "--port", str(self.port),
                   "--record-dir", str(self.record_dir)]
        if self.cache_dir is not None:
            command += ["--cache-dir", str(self.cache_dir)]
        if self.offline:
            command.append("--offline")
        if self.date_limit:
            command += ["--date-limit", self.date_limit]
        # The server's own output, kept for a failure report.
        self._log = tempfile.TemporaryFile(mode="w+", encoding="utf-8")
        self._process = subprocess.Popen(command, stdout=self._log, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, env=os.environ.copy())
        try:
            self._wait_until_answering()
        except BaseException:
            self.stop()
            raise
        return self

    def _wait_until_answering(self) -> None:
        deadline = time.monotonic() + self.startup_timeout
        last: str = "no answer"
        with httpx.Client(timeout=2.0) as client:
            while time.monotonic() < deadline:
                if self._process is not None and self._process.poll() is not None:
                    raise RuntimeError(f"The PubMed server exited ({self._process.returncode}): {self._output()}")
                try:
                    answer = client.post(self.url, json=_INITIALIZE,
                                         headers={"Accept": "application/json, text/event-stream"})
                    if answer.status_code == 200 and '"pubmed"' in answer.text:
                        return
                    last = f"HTTP {answer.status_code}"
                except httpx.TransportError as exc:
                    last = type(exc).__name__
                time.sleep(0.1)
        raise RuntimeError(f"The PubMed server did not answer at {self.url} within {self.startup_timeout:g} s "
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

    def __enter__(self) -> PubMedServer:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    async def __aenter__(self) -> PubMedServer:
        return self.start()

    async def __aexit__(self, *exc: Any) -> None:
        self.stop()


def pubmed_server(**kwargs: Any) -> PubMedServer:
    """A :class:`PubMedServer`, to open with ``with``."""
    return PubMedServer(**kwargs)
