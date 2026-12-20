"""Grounding in an mmQC run (grounding plan, Milestone 5, step 1).

A run that grants grounding takes the caller's excluded works, one entry per
example or manuscript, all checked before any session starts; one grounding
server serves the run.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

import mmqc_harness.mcp_servers.grounding as grounding_package
from mmqc_harness import GroundingSettings
from soda_mmqc.agentic import runner

PAPER = {"title": "A published paper", "doi": "10.1038/embor.2009.217"}
EXAMPLES = ["10.1038_embor.2009.217/content/4", "EMBOJ-2024-119572"]


def test_each_example_gets_its_own_works_or_its_manuscript_s():
    works = {"10.1038_embor.2009.217": [PAPER], "EMBOJ-2024-119572": []}
    per = runner._grounding_per_example(("grounding",), GroundingSettings(on_excluded="withhold"), works, EXAMPLES)
    assert per[EXAMPLES[0]].excluded_works == (PAPER,) and per[EXAMPLES[0]].on_excluded == "withhold"
    assert per[EXAMPLES[1]].excluded_works == (), "an empty list: none, on purpose"
    own = {**works, EXAMPLES[0]: [{"doi": "10.1038/other"}]}
    assert runner._grounding_per_example(("grounding",), GroundingSettings(on_excluded="flag"), own, EXAMPLES)[
        EXAMPLES[0]].excluded_works == ({"doi": "10.1038/other"},), "the example's own entry first"


@pytest.mark.parametrize("web, grounding, works, why", [
    (("grounding",), None, None, "needs excluded_works"),
    (("grounding",), GroundingSettings(on_excluded="flag"), {"10.1038_embor.2009.217": [PAPER]},
     "No excluded works for 1 example"),
    (("grounding",), None, {"10.1038_embor.2009.217": [PAPER], "EMBOJ-2024-119572": []}, "need on_excluded"),
    (("grounding",), GroundingSettings(on_excluded="flag"),
     {"10.1038_embor.2009.217": [{"doi": "embor"}], "EMBOJ-2024-119572": []}, "not a DOI"),
    (("grounding",), GroundingSettings(excluded_works=(PAPER,), on_excluded="flag"),
     {"10.1038_embor.2009.217": [], "EMBOJ-2024-119572": []}, "per example"),
    (("pubmed",), GroundingSettings(), None, "need web to grant 'grounding'"),
    ((), None, {"x": []}, "need web to grant 'grounding'"),
])
def test_a_run_that_would_search_unprotected_or_wrongly_is_refused_before_it_starts(web, grounding, works, why):
    with pytest.raises(ValueError, match=why):
        runner._grounding_per_example(web, grounding, works, EXAMPLES)


def test_the_works_file_is_read_and_checked(tmp_path):
    good = tmp_path / "works.yaml"
    good.write_text("10.1038_embor.2009.217:\n  - doi: 10.1038/embor.2009.217\n    title: A published paper\n"
                    "EMBOJ-2024-119572: []\n")
    assert runner.load_excluded_works(good) == {"10.1038_embor.2009.217": [PAPER], "EMBOJ-2024-119572": []}
    bad = tmp_path / "bad.yaml"
    bad.write_text("10.1038_embor.2009.217: 10.1038/embor.2009.217\n")
    with pytest.raises(ValueError, match="map each example to a list"):
        runner.load_excluded_works(bad)


class FakeServer:
    def __init__(self, started, settings):
        self.started, self.settings, self.stopped, self.url = started, settings, False, "http://127.0.0.1:0/mcp"

    def start(self):
        self.started.append(self)
        return self

    def stop(self):
        self.stopped = True


def test_the_run_s_sessions_share_one_grounding_server_started_with_their_settings(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(grounding_package, "grounding_server", lambda **kw: FakeServer(started, kw), raising=False)
    run = runner._RunGrounding(cache_dir=tmp_path / "cache")
    assert run.for_layout(SimpleNamespace(web=("pubmed",))) is None
    layout = SimpleNamespace(web=("grounding",), grounding=GroundingSettings(model="claude-haiku-5-5").resolved())
    got = []
    threads = [threading.Thread(target=lambda: got.append(run.for_layout(layout))) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(started) == 1 and all(server is started[0] for server in got)
    assert started[0].settings == {"cache_dir": tmp_path / "cache", "model": "claude-haiku-5-5", "effort": "medium",
                                   "max_uses": 5, "prompt_version": "2"}
    run.stop()
    assert started[0].stopped


def test_the_run_stops_its_grounding_server_when_a_session_fails(tmp_path, monkeypatch):
    made = []

    class Recorder(runner._RunGrounding):
        def __init__(self):
            super().__init__()
            made.append(self)
            self.stopped = False

        def stop(self):
            self.stopped = True

    def failing_units(*args, **kwargs):
        raise RuntimeError("a session failed")

    monkeypatch.setattr(runner, "_RunGrounding", Recorder)
    monkeypatch.setattr(runner, "_run_units", failing_units)
    monkeypatch.setattr(runner, "session_client", lambda provider: None)
    example = "10.1038_s44321-025-00219-1/content/1"
    with pytest.raises(RuntimeError, match="a session failed"):
        runner.run_check_live(
            "fig-checklist", "micrograph-scale-bar", provider="claude-sdk", output=tmp_path / "preds",
            examples=[example], web=("grounding",), grounding=GroundingSettings(on_excluded="withhold"),
            excluded_works={"10.1038_s44321-025-00219-1": [{"doi": "10.1038/s44321-025-00219-1"}]},
        )
    assert len(made) == 1 and made[0].stopped
