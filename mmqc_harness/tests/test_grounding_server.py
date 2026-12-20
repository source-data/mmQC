"""The grounding MCP server (`mmqc_harness.mcp_servers.grounding`), offline.

The backend runs on hand-made Messages API responses (`fixtures/grounding/
synthetic.json`, shaped after the demo's recorded ones; no live call before
gate 1A). The server's controls, records and cache run in process; one test
starts the server as a run's process and calls it over MCP. The same server
against Anthropic's API: `test_grounding_live.py`, opt-in.
"""

import asyncio
import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from mmqc_harness.mcp_servers.grounding import (  # noqa: E402
    AnthropicBackend,
    Cache,
    ExcludedWork,
    Grounding,
    Settings,
    controls_from,
    find_excluded,
    grounding_server,
    headers_for,
    is_blocked,
)
from mmqc_harness.mcp_servers.grounding import backend as backend_mod  # noqa: E402
from mmqc_harness.mcp_servers.grounding.server import RECORD_FILE  # noqa: E402

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "grounding" / "synthetic.json").read_text())
NATURE_DOI = "10.1038/s41564-023-01469-w"
PREPRINT_DOI = "10.1101/2023.05.31.543061"
RIBOSOME_TITLE = "CryoEM reveals that ribosomes in microsporidian spores are locked in a dimeric hibernating state"


class Replay:
    """The API, as recorded: each question gets its fixture's responses in
    order; the requests sent are kept."""

    def __init__(self, by_question: dict[str, str]):
        self.by_question = by_question
        self.queues: dict[str, list] = {}
        self.requests: list[dict] = []

    async def __call__(self, request: dict) -> dict:
        self.requests.append(copy.deepcopy(request))
        question = request["messages"][0]["content"]
        if len(request["messages"]) == 1:  # a new question, not a paused turn continued
            self.queues[question] = copy.deepcopy(FIXTURES[self.by_question[question]])
        return self.queues[question].pop(0)


QUESTIONS = {"Do HCT-15 and DLD-1 come from one patient?": "hct15",
             "In what state are Spraguea lophii spore ribosomes?": "ribosome",
             "What ipTM threshold does AlphaFold 3 give?": "paused",
             "A question the model declines": "refusal",
             "A question whose search fails": "search_error",
             "What does FibrilSite find?": "blocked_cited"}
HCT, RIBO, IPTM, REFUSE, BROKEN, FIBRIL = QUESTIONS


def make(tmp_path, *, cache=False, offline=False, model="claude-haiku-5-5", **settings):
    replay = Replay(QUESTIONS)
    backend = AnthropicBackend(model=model, send=replay)
    grounding = Grounding(Settings(backend=backend, cache=Cache(tmp_path / "cache") if cache else None,
                                   offline=offline, record_root=tmp_path / "records", **settings))
    return grounding, replay


def ask(grounding, question, session="s1", **controls):
    return asyncio.run(grounding.ask(question, headers_for(session, **controls)))


def records(tmp_path, session="s1"):
    path = tmp_path / "records" / session / RECORD_FILE
    return [json.loads(line) for line in path.read_text().splitlines()]


# --- the answer ---------------------------------------------------------------

def test_the_answer_comes_in_segments_with_their_quotes_or_marked_uncited(tmp_path):
    grounding, _ = make(tmp_path)
    out = ask(grounding, HCT)
    assert [s["cited"] for s in out["segments"]] == [True, False], "blank text is dropped, thinking ignored"
    first = out["segments"][0]
    assert first["text"].startswith("Yes.") and len(first["citations"]) == 2
    assert first["citations"][1]["quote"].startswith("the four lines share an identical **DNA fingerprint**")
    assert "citations" not in out["segments"][1], "an uncited segment has no citations list"
    assert out["sources"][0]["url"] == "https://www.cellosaurus.org/CVCL_0248"
    assert out["sources"][1]["page_age"] == "10180 days ago"
    assert out["queries"] == ["HCT-15 DLD-1 same patient origin"]
    assert (out["backend"], out["model"], out["tool"]) == ("anthropic", "claude-haiku-5-5", "web_search_20250305")
    assert out["calls_left"] == 9


def test_the_request_carries_the_prompt_the_question_and_nothing_else(tmp_path):
    grounding, replay = make(tmp_path)
    ask(grounding, HCT)
    (request,) = replay.requests
    assert request["messages"] == [{"role": "user", "content": HCT}]
    assert request["system"] == backend_mod.prompt_text()
    assert request["tools"] == [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]
    assert request["output_config"] == {"effort": "medium"}, "medium unless another is set (gate 2A)"


def test_no_effort_leaves_the_apis_own(tmp_path):
    replay = Replay(QUESTIONS)
    backend = AnthropicBackend(effort=None, send=replay)
    ask(Grounding(Settings(backend=backend, record_root=tmp_path)), HCT)
    assert "output_config" not in replay.requests[0]
    assert backend.settings()["effort"] is None


def test_a_paused_turn_is_continued_as_it_came(tmp_path):
    grounding, replay = make(tmp_path)
    out = ask(grounding, IPTM)
    _, second = replay.requests
    sent_back = second["messages"][1]
    assert sent_back["role"] == "assistant"
    assert sent_back["content"][1]["content"][0]["encrypted_content"], "the API gets its opaque parts back"
    assert out["segments"][0]["text"].startswith("An ipTM above 0.8")
    (entry,) = records(tmp_path)
    assert entry["usage"]["input_tokens"] == 18500 and entry["usage"]["server_tool_use"]["web_search_requests"] == 1
    assert len(entry["responses"]) == 2


@pytest.mark.parametrize("question, says", [(REFUSE, "declined"), (BROKEN, "too_many_requests")])
def test_a_refusal_or_a_failed_search_is_a_failure_the_model_reads(tmp_path, question, says):
    grounding, _ = make(tmp_path)
    with pytest.raises(ToolError, match=says):
        ask(grounding, question)
    (entry,) = records(tmp_path)
    assert says in entry["error"]
    assert entry["responses"] and entry["usage"]["input_tokens"] and entry["cost_usd"] > 0, \
        "what the API sent back, and what it cost, is kept"


def test_the_record_and_cache_keep_nothing_only_anthropic_can_read(tmp_path):
    grounding, _ = make(tmp_path, cache=True)
    ask(grounding, HCT)
    stored = (tmp_path / "records" / "s1" / RECORD_FILE).read_text()
    stored += "".join(p.read_text() for p in (tmp_path / "cache").rglob("*.json"))
    assert "opaque" not in stored
    assert "encrypted_content" not in stored and "signature" not in stored


def test_the_record_holds_the_question_controls_settings_and_cost(tmp_path):
    grounding, _ = make(tmp_path)
    ask(grounding, HCT, blocked_domains=["pubpeer.com"], call_cap=4)
    (entry,) = records(tmp_path)
    assert entry["input"] == {"question": HCT}
    assert entry["controls"] == {"call_cap": 4, "blocked_domains": ["pubpeer.com"]}
    assert entry["backend"]["model"] == "claude-haiku-5-5" and entry["backend"]["prompt_version"] == backend_mod.PROMPT_VERSION
    assert entry["cost_usd"] == pytest.approx(12000 * 0.10e-6 + 300 * 0.50e-6 + 0.01)
    assert entry["cached"] is False and entry["result"]["question"] == HCT


# --- the excluded works (G3, G8) -------------------------------------------------

def test_without_excluded_works_no_check_runs(tmp_path):
    grounding, _ = make(tmp_path)
    out = ask(grounding, RIBO)
    assert out["segments"] and "withheld" not in out
    assert "excluded_works_found" not in records(tmp_path)[0]


@pytest.mark.parametrize("work", [{"doi": NATURE_DOI}, {"doi": PREPRINT_DOI}, {"title": RIBOSOME_TITLE}])
def test_an_excluded_work_among_the_sources_withholds_the_answer(tmp_path, work):
    grounding, _ = make(tmp_path)
    out = ask(grounding, RIBO, excluded_works=[work], on_excluded="withhold")
    assert out["segments"] == [] and out["sources"] == []
    assert "one of the works this session excludes" in out["withheld"]
    assert records(tmp_path)[0]["excluded_works_found"]


def test_flagging_lets_the_answer_through_with_the_matches(tmp_path):
    grounding, _ = make(tmp_path)
    out = ask(grounding, RIBO, excluded_works=[{"doi": NATURE_DOI}], on_excluded="flag")
    assert out["segments"] and "withheld" not in out
    found = {(m["by"], m["found_in"]) for m in out["excluded_works_found"]}
    assert ("doi", "source url") in found


def test_excluded_works_need_the_caller_to_say_withhold_or_flag():
    with pytest.raises(ValueError, match="withhold or flag"):
        headers_for("s1", excluded_works=[{"doi": NATURE_DOI}])
    with pytest.raises(ValueError, match="not a DOI"):
        headers_for("s1", excluded_works=[{"doi": "nature"}], on_excluded="flag")


def test_dois_and_titles_are_matched_where_they_appear():
    works = [ExcludedWork.parse({"doi": "https://doi.org/10.1101/745133"}),
             ExcludedWork.parse({"title": "The inhibition of LSD1 via sequestration contributes to tau-mediated "
                                          "neurodegeneration"})]
    sources = [{"url": "https://www.biorxiv.org/content/10.1101/745133v2.full"},
               {"url": "https://example.org/745133", "title": "Unrelated page"},
               {"url": "https://www.pnas.org/doi/x", "title": "The inhibition of LSD1 via sequestration contributes "
                                                              "to tau-mediated neurodegeneration | PNAS"}]
    quotes = [{"url": "https://x.org", "quote": "as shown (The inhibition of LSD1 via sequestration contributes to "
                                                "tau-mediated neurodegeneration, 2020)"}]
    found = find_excluded(works, sources, quotes)
    assert {(m["by"], m["found_in"], m["url"]) for m in found} == {
        ("doi", "source url", "https://www.biorxiv.org/content/10.1101/745133v2.full"),
        ("title", "source title", "https://www.pnas.org/doi/x"),
        ("title", "quote", "https://x.org")}, "a short DOI suffix alone (745133) is not a match"


def test_a_distinctive_doi_suffix_matches_a_journal_url_and_a_partial_title_does_not():
    work = ExcludedWork.parse({"doi": NATURE_DOI, "title": RIBOSOME_TITLE})
    assert find_excluded([work], [{"url": "https://www.nature.com/articles/s41564-023-01469-w"}], [])
    assert not find_excluded([work], [{"url": "https://x.org", "title": "Ribosomes in microsporidian spores"}], [])


def test_a_doi_suffix_matches_with_a_version_or_extension_and_not_inside_a_longer_number():
    work = ExcludedWork.parse({"doi": "10.64898/2026.02.25.707901"})
    early = "https://www.biorxiv.org/content/biorxiv/early/2026/06/26/2026.02.25.707901.full.pdf"
    for url in (early, "https://www.biorxiv.org/content/x/2026.02.25.707901v2.full"):
        assert find_excluded([work], [{"url": url}], []), url
    assert not find_excluded([work], [{"url": "https://x.org/2026.02.25.7079012.full"}], [])


# --- blocked domains (G3) ------------------------------------------------------

def test_blocked_domains_go_to_the_search_only_when_given(tmp_path):
    grounding, replay = make(tmp_path)
    ask(grounding, HCT)
    ask(grounding, HCT, session="s2", blocked_domains=["biorxiv.org", "https://www.pubpeer.com/"])
    assert "blocked_domains" not in replay.requests[0]["tools"][0]
    assert replay.requests[1]["tools"][0]["blocked_domains"] == ["biorxiv.org", "www.pubpeer.com"]


def test_a_cited_page_on_a_blocked_domain_withholds_the_answer(tmp_path):
    grounding, _ = make(tmp_path)
    out = ask(grounding, FIBRIL, blocked_domains=["biorxiv.org"])
    assert out["segments"] == [] and "domain this session blocks" in out["withheld"]
    assert records(tmp_path)[0]["blocked_sources_returned"] == [
        "https://www.biorxiv.org/content/10.1101/2025.05.08.652887v1"]


def test_an_uncited_blocked_source_is_dropped_and_recorded(tmp_path):
    grounding, _ = make(tmp_path)
    out = ask(grounding, HCT, blocked_domains=["atcc.org"])
    assert out["segments"] and "withheld" not in out
    assert "https://www.atcc.org/products/ccl-225" not in [s["url"] for s in out["sources"]]
    assert records(tmp_path)[0]["blocked_sources_returned"] == ["https://www.atcc.org/products/ccl-225"]


def test_a_blocked_domain_covers_its_subdomains_and_a_path_only_its_pages():
    assert is_blocked("https://connect.biorxiv.org/x", ["biorxiv.org"])
    assert not is_blocked("https://notbiorxiv.org/x", ["biorxiv.org"])
    assert is_blocked("https://europepmc.org/article/PPR/PPR123", ["europepmc.org/article/PPR"])
    assert not is_blocked("https://europepmc.org/article/MED/1", ["europepmc.org/article/PPR"])


# --- the cap and the budget (G9) ------------------------------------------------

def test_a_session_asks_at_most_its_cap_and_others_are_not_counted_with_it(tmp_path):
    grounding, _ = make(tmp_path, cache=True)
    assert ask(grounding, HCT, call_cap=2)["calls_left"] == 1
    assert ask(grounding, HCT, call_cap=2)["calls_left"] == 0, "a cached answer counts too"
    with pytest.raises(ToolError, match="asked its 2 questions"):
        ask(grounding, HCT, call_cap=2)
    assert ask(grounding, HCT, session="s2")["calls_left"] == 9
    assert records(tmp_path)[-1]["refused"] is True


def test_the_run_budget_stops_new_questions_once_spent(tmp_path):
    grounding, _ = make(tmp_path, run_budget_usd=0.005)
    ask(grounding, HCT)
    with pytest.raises(ToolError, match="budget is spent"):
        ask(grounding, RIBO, session="s2")


def test_a_budget_needs_prices_for_the_model(tmp_path):
    with pytest.raises(ValueError, match="no prices"):
        make(tmp_path, model="claude-unknown-1", run_budget_usd=1.0)


# --- the cache --------------------------------------------------------------------

def test_an_answer_is_cached_and_the_check_runs_on_it_again(tmp_path):
    grounding, replay = make(tmp_path, cache=True)
    ask(grounding, RIBO)
    out = ask(grounding, RIBO, session="s2", excluded_works=[{"doi": NATURE_DOI}], on_excluded="withhold")
    assert len(replay.requests) == 1, "the second answer came from the cache"
    assert "withheld" in out
    second = records(tmp_path, "s2")[0]
    assert second["cached"] is True and "cost_usd" not in second


def test_the_cache_key_changes_with_what_decides_the_answer(tmp_path):
    settings = AnthropicBackend(send=Replay({})).settings()
    base = Cache.key(settings, HCT, [])
    assert Cache.key(settings, HCT, ["biorxiv.org"]) != base
    assert Cache.key({**settings, "model": "claude-opus-5-5"}, HCT, []) != base
    assert Cache.key({**settings, "prompt_sha256": "x"}, HCT, []) != base
    assert Cache.key(settings, f"  {HCT} ", []) == base


def test_offline_serves_only_the_cache(tmp_path):
    grounding, replay = make(tmp_path, cache=True, offline=True)
    with pytest.raises(ToolError, match="offline"):
        ask(grounding, HCT)
    assert replay.requests == []


# --- the session's headers ---------------------------------------------------------

def test_controls_come_from_headers_and_are_checked():
    c = controls_from(headers_for("run/a", blocked_domains=["biorxiv.org"], call_cap=0))
    assert (c.session, c.blocked, c.cap, c.excluded) == ("run/a", ("biorxiv.org",), 0, ())
    for bad in ({"mmqc-session": "../x"}, {"mmqc-call-cap": "many"}, {"mmqc-on-excluded": "maybe"},
                {"mmqc-excluded-works": "{"}, {"mmqc-blocked-domains": "not a domain"}):
        with pytest.raises(ValueError):
            controls_from(bad)


def test_an_unusable_header_is_a_failure_the_session_reads(tmp_path):
    grounding, _ = make(tmp_path)
    with pytest.raises(ToolError, match="cannot serve this session"):
        asyncio.run(grounding.ask(HCT, {"mmqc-session": "s1", "mmqc-call-cap": "-1"}))


# --- the server as a run's process --------------------------------------------------

def test_the_server_answers_over_mcp_with_identical_copies_and_a_record(tmp_path):
    """The answer cached first (the backend's default settings), then served
    offline by the process, as a session's host would call it."""
    import httpx
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    grounding = Grounding(Settings(backend=AnthropicBackend(send=Replay(QUESTIONS)), cache=Cache(tmp_path / "cache")))
    asyncio.run(grounding.ask(RIBO, {}))

    async def call(server, headers):
        http = httpx.AsyncClient(headers=headers)
        async with Client(streamable_http_client(server.url, http_client=http)) as client:
            return await client.call_tool("ask_web", {"question": RIBO})

    with grounding_server(cache_dir=tmp_path / "cache", offline=True, record_dir=tmp_path / "records") as server:
        flagged = asyncio.run(call(server, server.headers("run/one", excluded_works=[{"doi": NATURE_DOI}],
                                                          on_excluded="flag")))
        free = asyncio.run(call(server, server.headers("run/two")))
    assert not flagged.is_error and not free.is_error
    assert json.loads(flagged.content[0].text) == flagged.structured_content
    assert flagged.structured_content["excluded_works_found"]
    assert "excluded_works_found" not in free.structured_content
    entry = json.loads((tmp_path / "records" / "run/one" / RECORD_FILE).read_text())
    assert entry["controls"]["on_excluded"] == "flag" and entry["cached"] is True


def test_the_key_is_never_on_the_command_line(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-secret")
    server = grounding_server(record_dir=Path("/tmp/x"), port=1)
    assert not any("sk-test-secret" in part for part in server.command())


def test_the_server_is_started_with_every_setting_named():
    def flag(command, name):
        return command[command.index(name) + 1]
    pinned = grounding_server(effort=None, prompt_version="1", max_uses=3, record_dir=Path("/tmp/x"), port=1)
    assert [flag(pinned.command(), f) for f in ("--effort", "--prompt-version", "--max-uses")] == ["api", "1", "3"]
    default = grounding_server(record_dir=Path("/tmp/x"), port=1).command()
    assert (flag(default, "--effort"), flag(default, "--prompt-version")) == ("medium", backend_mod.PROMPT_VERSION)


# --- recorded responses (Haiku 5.5, 2026-12-18) -------------------------------------

RECORDED = Path(__file__).parent / "fixtures" / "grounding" / "recorded"


def recorded(name):
    data = json.loads((RECORDED / f"{name}.json").read_text())
    content = [b for r in data["responses"] for b in r["content"]]
    return data, backend_mod.parse_content(content)


@pytest.mark.parametrize("name", ["hct15", "iptm", "ribosome"])
def test_a_recorded_answer_parses_into_cited_segments_with_quotes(name):
    data, (segments, sources, queries, errors) = recorded(name)
    assert data["settings"]["model"] == "claude-haiku-5-5" and data["settings"]["tool"] == "web_search_20250305"
    assert queries and sources and not errors
    cited = [s for s in segments if s["cited"]]
    assert cited and all(c["quote"] and c["url"] for s in cited for c in s["citations"])
    assert {c["url"] for s in cited for c in s["citations"]} <= {s["url"] for s in sources}


def test_the_recorded_leak_is_caught_by_doi_and_by_title_where_the_doi_is_missing():
    _, (segments, sources, _, _) = recorded("ribosome")
    quotes = [c for s in segments for c in s["citations"]]

    def found(work):
        return {m["url"] for m in find_excluded([ExcludedWork.parse(work)], sources, quotes)}

    assert found({"doi": NATURE_DOI}) == {"https://www.nature.com/articles/s41564-023-01469-w"}
    assert "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10522483/" in found({"title": RIBOSOME_TITLE}), \
        "the PMC copy carries the title, not the DOI"
    assert found({"doi": "10.1101/2022.04.29.490036"}) >= {
        "https://www.biorxiv.org/content/10.1101/2022.04.29.490036v1.full"}


# --- sentences, from the pieces the API cuts the answer into ---------------------------

def cite(quote):
    return [{"url": "https://x.org", "quote": quote}]


def test_pieces_cut_at_a_citation_join_back_into_one_cited_sentence():
    pieces = [("Genetic evidence: a 1995 study found ", []), ("the lines identical", cite("q1")),
              (". The authors also reported ", []), ("comparable results", cite("q2")), (" on Y probes.\n", []),
              ("I found no source against it.", [])]
    out = backend_mod.by_sentence(pieces)
    assert [(s["text"], s["cited"]) for s in out] == [
        ("Genetic evidence: a 1995 study found the lines identical. ", True),
        ("The authors also reported comparable results on Y probes.\n", True),
        ("I found no source against it.", False)]
    assert [c["quote"] for c in out[1]["citations"]] == ["q2"]
    assert "".join(s["text"] for s in out) == "".join(t for t, _ in pieces), "joined, the answer as written"


def test_a_sentence_does_not_end_at_an_abbreviation_and_a_bare_yes_joins_the_next():
    out = backend_mod.by_sentence([("Yes. ", []), ("Shown by Smith et al. in 2020, e.g. by STR", cite("q")),
                                   (". Next one here.", [])])
    assert [s["text"] for s in out] == ["Yes. Shown by Smith et al. in 2020, e.g. by STR. ", "Next one here."]
    assert [s["cited"] for s in out] == [True, False]


def test_text_written_between_searches_is_not_the_answer():
    content = [{"type": "text", "text": "Let me search again."},
               {"type": "server_tool_use", "name": "web_search", "input": {"query": "q"}},
               {"type": "text", "text": "The answer.", "citations": [{"url": "https://x.org", "cited_text": "a"}]}]
    segments, *_ = backend_mod.parse_content(content)
    assert [s["text"] for s in segments] == ["The answer."]
