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

import subprocess  # noqa: F401  (the process is started through it: tests patch it here)
from pathlib import Path
from typing import Any

from ..local import LocalServer
from .dates import DateLimit
from .server import LIMIT_HEADER, RECORD_FILE, SESSION_HEADER

__all__ = ["PubMedServer", "pubmed_server"]


class PubMedServer(LocalServer):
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
    title = "PubMed"
    module = "mmqc_harness.mcp_servers.pubmed.server"
    record_file = RECORD_FILE

    def __init__(self, *, cache_dir: Path | None = None, record_dir: Path | None = None, offline: bool = False,
                 date_limit: str | None = None, host: str = "127.0.0.1", port: int | None = None,
                 startup_timeout: float = 30.0):
        if date_limit is not None:
            DateLimit.parse(date_limit)  # refuse a bad ceiling before starting anything
        super().__init__(cache_dir=cache_dir, record_dir=record_dir, offline=offline, host=host, port=port,
                         startup_timeout=startup_timeout)
        self.date_limit = date_limit

    def headers(self, session: str, date_limit: str | None = None) -> dict[str, str]:
        """What a session's host sends with every request: its name and,
        if it has one, its date limit."""
        sent = {SESSION_HEADER: session}
        if date_limit:
            sent[LIMIT_HEADER] = date_limit
        return sent

    def server_args(self) -> list[str]:
        return ["--date-limit", self.date_limit] if self.date_limit else []


def pubmed_server(**kwargs: Any) -> PubMedServer:
    """A :class:`PubMedServer`, to open with ``with``."""
    return PubMedServer(**kwargs)
