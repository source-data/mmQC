"""One PubMed server per run (pan-provider plan, Milestone 6).

NCBI's rate limit is per key, so the run's sessions share one server and its
limiter: started by the first session granted PubMed, never for a run without
it, and stopped when the run ends.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

import mmqc_harness.mcp_servers.pubmed as pubmed_package
from soda_mmqc.agentic import runner


class FakeServer:
    def __init__(self, started):
        self.started = started
        self.stopped = False
        self.url = "http://127.0.0.1:0/mcp"

    def start(self):
        self.started.append(self)
        return self

    def stop(self):
        self.stopped = True


def _fake_factory(monkeypatch):
    started = []
    monkeypatch.setattr(
        pubmed_package, "pubmed_server", lambda **kw: FakeServer(started)
    )
    return started


def test_a_run_without_pubmed_starts_no_server(tmp_path, monkeypatch):
    started = _fake_factory(monkeypatch)
    run = runner._RunPubMed(cache_dir=tmp_path / "cache")
    assert run.for_layout(SimpleNamespace(web=())) is None
    assert run.for_layout(SimpleNamespace(web=("WebFetch",))) is None
    run.stop()
    assert started == []


def test_the_sessions_of_a_run_share_one_server(tmp_path, monkeypatch):
    started = _fake_factory(monkeypatch)
    run = runner._RunPubMed(cache_dir=tmp_path / "cache")
    layout = SimpleNamespace(web=("pubmed",))
    servers = []
    threads = [
        threading.Thread(target=lambda: servers.append(run.for_layout(layout)))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(started) == 1
    assert all(server is started[0] for server in servers)
    assert (tmp_path / "cache").is_dir()

    run.stop()
    assert started[0].stopped


def test_the_run_stops_its_server_when_a_session_fails(tmp_path, monkeypatch):
    """`run_check_live` stops the server in a `finally`, whatever the units do."""
    made = []

    class Recorder(runner._RunPubMed):
        def __init__(self):
            super().__init__()
            made.append(self)
            self.stopped = False

        def stop(self):
            self.stopped = True

    def failing_units(*args, **kwargs):
        raise RuntimeError("a session failed")

    monkeypatch.setattr(runner, "_RunPubMed", Recorder)
    monkeypatch.setattr(runner, "_run_units", failing_units)
    monkeypatch.setattr(runner, "session_client", lambda provider: None)
    with pytest.raises(RuntimeError, match="a session failed"):
        runner.run_check_live(
            "fig-checklist", "micrograph-scale-bar", provider="claude-sdk",
            output=tmp_path / "preds",
            examples=["10.1038_s44321-025-00219-1/content/1"],
        )
    assert len(made) == 1 and made[0].stopped
