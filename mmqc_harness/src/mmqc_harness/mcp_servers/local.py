"""One server of ours for a run: a local process the sessions share.

What every server of ours does the same way (grounding plan, Milestone 3):
start on a free loopback port over Streamable HTTP, wait until it answers
MCP's ``initialize`` under its own name, keep each session's record under
``<record_dir>/<session>/<record file>`` and copy it out, and stop. A
subclass names its module, its record file and the arguments of its own;
:meth:`LocalServer.headers` is what a session's host sends.

Keys and other secrets come from the environment, which the process
inherits; they are never put on its command line.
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
from typing import Any, ClassVar, TypeVar

import httpx

__all__ = ["LocalServer"]

_INITIALIZE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "mmqc-harness", "version": "0"}},
}

#: The header naming the session, on every server of ours.
SESSION_HEADER = "mmqc-session"

Self = TypeVar("Self", bound="LocalServer")


def _free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


class LocalServer:
    """A server of ours as a local process, started and stopped by its owner.

    Args:
        cache_dir: Cache the server's answers here (none if not given).
        record_dir: Where each session's record goes, as
            ``<record_dir>/<session>/<record file>``. A temporary directory,
            removed at the end, if not given: the session copies its own
            record out first (:meth:`copy_record`).
        offline: Serve only from the cache.
        host: The interface to listen on; loopback only, by default.
        port: The port; a free one if not given.
        startup_timeout: Seconds to wait for the server to answer.
    """

    #: The server's name: its grant name, and the name it answers
    #: ``initialize`` with.
    name: ClassVar[str] = ""
    #: How messages name it ("PubMed").
    title: ClassVar[str] = ""
    #: The module run with ``python -m``.
    module: ClassVar[str] = ""
    #: The file each session's record is written to.
    record_file: ClassVar[str] = ""

    def __init__(self, *, cache_dir: Path | None = None, record_dir: Path | None = None, offline: bool = False,
                 host: str = "127.0.0.1", port: int | None = None, startup_timeout: float = 30.0):
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._own_records = record_dir is None
        self.record_dir = Path(record_dir) if record_dir is not None else None
        self.offline = offline
        self.host = host
        self.port = port
        self.startup_timeout = startup_timeout
        self._process: subprocess.Popen | None = None
        self._log: Any = None

    @property
    def url(self) -> str:
        if self.port is None:
            raise RuntimeError(f"The {self.title} server is not started.")
        return f"http://{self.host}:{self.port}/mcp"

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def headers(self, session: str) -> dict[str, str]:
        """What a session's host sends with every request: at least its
        name. A subclass adds the session's controls."""
        return {SESSION_HEADER: session}

    def record_of(self, session: str) -> Path:
        """Where the server writes a session's record."""
        assert self.record_dir is not None
        return self.record_dir / session / self.record_file

    def copy_record(self, session: str, destination: Path) -> bool:
        """Copy a session's record to ``destination``; ``False`` if the
        session made no call."""
        source = self.record_of(session)
        if not source.is_file():
            return False
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        return True

    def server_args(self) -> list[str]:
        """The arguments of this server's own, after the shared ones."""
        return []

    def command(self) -> list[str]:
        """The command that runs the server, once it has a port and a
        record directory."""
        assert self.record_dir is not None and self.port is not None
        command = [sys.executable, "-m", self.module,
                   "--transport", "streamable-http", "--host", self.host, "--port", str(self.port),
                   "--record-dir", str(self.record_dir), *self.server_args()]
        if self.cache_dir is not None:
            command += ["--cache-dir", str(self.cache_dir)]
        if self.offline:
            command.append("--offline")
        return command

    def start(self: Self) -> Self:
        if self.running:
            return self
        if self.record_dir is None:
            self.record_dir = Path(tempfile.mkdtemp(prefix=f"mmqc-{self.name}-records-"))
        self.record_dir.mkdir(parents=True, exist_ok=True)
        if self.port is None:
            self.port = _free_port(self.host)
        # The server's own output, kept for a failure report.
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
                    raise RuntimeError(
                        f"The {self.title} server exited ({self._process.returncode}): {self._output()}")
                try:
                    answer = client.post(self.url, json=_INITIALIZE,
                                         headers={"Accept": "application/json, text/event-stream"})
                    if answer.status_code == 200 and f'"{self.name}"' in answer.text:
                        return
                    last = f"HTTP {answer.status_code}"
                except httpx.TransportError as exc:
                    last = type(exc).__name__
                time.sleep(0.1)
        raise RuntimeError(f"The {self.title} server did not answer at {self.url} within "
                           f"{self.startup_timeout:g} s ({last}): {self._output()}")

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

    def __enter__(self: Self) -> Self:
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    async def __aenter__(self: Self) -> Self:
        return self.start()

    async def __aexit__(self, *exc: Any) -> None:
        self.stop()
