"""The PubMed server as a run's local process (pan-provider Milestone 5, step 1).

Started and stopped by `pubmed_server`, answering over Streamable HTTP on
the recorded NCBI responses (offline), one record per session.
"""

import asyncio
import json
import socket
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from mmqc_harness.mcp_servers.pubmed import manager  # noqa: E402
from mmqc_harness.mcp_servers.pubmed.manager import pubmed_server  # noqa: E402

RESPONSES = Path(__file__).parent / "fixtures" / "pubmed" / "responses"
LSD1 = "LSD1 tau neurodegeneration"
LATE = "33139560"


def call(server, session, limit, name, arguments):
    import httpx
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    async def go():
        http = httpx.AsyncClient(headers=server.headers(session, limit))
        async with Client(streamable_http_client(server.url, http_client=http)) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(go())


def test_the_server_starts_answers_each_session_within_its_limit_and_stops(tmp_path):
    with pubmed_server(cache_dir=RESPONSES, offline=True, record_dir=tmp_path / "records") as server:
        assert server.running and server.url.startswith("http://127.0.0.1:")
        free = call(server, "run/one", None, "search_articles", {"query": LSD1, "max_results": 5})
        limited = call(server, "run/two", "2019/08/22", "search_articles", {"query": LSD1, "max_results": 5})
        process = server._process
    assert process.poll() is not None and not server.running
    assert not free.is_error and not limited.is_error
    assert LATE in [a["pmid"] for a in free.structured_content["articles"]]
    assert LATE not in [a["pmid"] for a in limited.structured_content["articles"]]
    one = json.loads((tmp_path / "records" / "run/one" / "pubmed.jsonl").read_text())
    two = json.loads((tmp_path / "records" / "run/two" / "pubmed.jsonl").read_text())
    assert one["date_limit"] is None and two["date_limit"] == "2019/08/22"


def test_a_session_copies_its_record_out_before_temporary_records_go(tmp_path):
    with pubmed_server(cache_dir=RESPONSES, offline=True) as server:
        records = server.record_dir
        call(server, "s1", None, "search_articles", {"query": LSD1, "max_results": 5})
        assert server.copy_record("s1", tmp_path / "out" / "pubmed.jsonl")
        assert not server.copy_record("never-called", tmp_path / "none.jsonl")
    assert json.loads((tmp_path / "out" / "pubmed.jsonl").read_text())["tool"] == "search_articles"
    assert not records.exists(), "a temporary record directory is removed at the end"


def test_a_server_that_cannot_start_says_why(tmp_path):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        server = pubmed_server(cache_dir=RESPONSES, offline=True, port=taken.getsockname()[1], startup_timeout=15)
        with pytest.raises(RuntimeError, match="PubMed server"):
            server.start()
    assert not server.running


def test_a_bad_ceiling_is_refused_before_anything_starts(monkeypatch):
    monkeypatch.setattr(manager.subprocess, "Popen", lambda *a, **k: pytest.fail("started"))
    with pytest.raises(ValueError):
        pubmed_server(date_limit="2019")


def test_the_key_is_never_on_the_command_line(monkeypatch):
    seen = {}

    class Stop(Exception):
        pass

    def popen(command, **kwargs):
        seen["command"], seen["env"] = command, kwargs["env"]
        raise Stop

    monkeypatch.setenv("NCBI_API_KEY", "secret-key")
    monkeypatch.setattr(manager.subprocess, "Popen", popen)
    with pytest.raises(Stop):
        pubmed_server(cache_dir=RESPONSES, offline=True).start()
    assert "secret-key" not in " ".join(seen["command"]) and seen["env"]["NCBI_API_KEY"] == "secret-key"
