"""The PubMed MCP server (`mmqc_harness.mcp_servers.pubmed`), offline.

The tools run on NCBI responses recorded under `fixtures/pubmed/responses` by
`fixtures/pubmed/record_fixtures.py` (dagskill's date-check case: a preprint
posted on 2019/08/22; PMID 28993646 entered PubMed in 2017, 33139560 in
2020). The client's retries, rate and identification run on httpx's mock
transport. The same tools against NCBI itself: `test_pubmed_live.py`, opt-in.
"""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

pytest.importorskip("mcp")

from mmqc_harness.mcp_servers.pubmed import (  # noqa: E402
    Cache, Call, DateLimit, EUtils, EUtilsError, Settings, ToolFailure, build_server, parse, tools)
from mmqc_harness.mcp_servers.pubmed.dates import earlier, parse_date  # noqa: E402
from mmqc_harness.mcp_servers.pubmed.eutils import REQUESTS, RateLimiter, redacted  # noqa: E402
from mmqc_harness.mcp_servers.pubmed.server import session_of  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "pubmed"
LIMIT = DateLimit.parse("2019/08/22")
LSD1 = "LSD1 tau neurodegeneration"
EARLY, LATE = "28993646", "33139560"


def offline() -> EUtils:
    return EUtils(cache=Cache(FIXTURES / "responses"), offline=True)


def run(name, limit=None, **kwargs):
    """A tool on the recorded responses, with the requests it made."""
    async def go():
        log = []
        token = REQUESTS.set(log)
        try:
            return await tools.guarded(getattr(tools, name)(Call(offline(), limit), **kwargs)), log
        finally:
            REQUESTS.reset(token)
    return asyncio.run(go())


def params(request) -> dict:
    return dict(request["params"])


# --- the date limit -----------------------------------------------------------

def test_a_search_is_held_to_the_limit_on_the_entry_date():
    free, _ = run("search_articles", query=LSD1, max_results=5)
    held, log = run("search_articles", LIMIT, query=LSD1, max_results=5)
    assert {EARLY, LATE} <= {a["pmid"] for a in free["articles"]}
    assert [a["pmid"] for a in held["articles"]] == [EARLY]
    assert params(log[0])["term"] == f'({LSD1}) AND ("1800/01/01"[edat] : "2019/08/22"[edat])'
    assert "Date - Entry" in held["query_translation"]
    assert "2019/08/22" in held["date_limit"] and "date_limit" not in free


def test_a_search_with_one_date_gets_the_other_end_and_still_the_limit():
    held, log = run("search_articles", LIMIT, query=LSD1, max_results=5, date_to="2021/12/31")
    sent = params(log[0])
    assert (sent["datetype"], sent["mindate"], sent["maxdate"]) == ("pdat", "1800/01/01", "2021/12/31")
    assert "[edat]" in sent["term"]
    assert [a["pmid"] for a in held["articles"]] == [EARLY]


def test_metadata_withholds_a_later_article_and_later_events():
    free, _ = run("get_article_metadata", pmids=[EARLY, LATE])
    held, _ = run("get_article_metadata", LIMIT, pmids=[EARLY, LATE])
    assert [a["pmid"] for a in free["articles"]] == [EARLY, LATE]
    assert [a["pmid"] for a in held["articles"]] == [EARLY]
    assert held["withheld"] == [{"id": LATE, "reason": "entered PubMed after this session's date limit (2019/08/22)"}]
    assert "comments_corrections" not in held["articles"][0]
    assert held["left_out_under_the_limit"]


def test_the_article_record_keeps_thomas_s_fields_and_the_entry_date():
    out, _ = run("get_article_metadata", pmids=[EARLY, LATE])  # as recorded
    a = out["articles"][0]
    assert a["entry_date"] == "2017/10/11"
    assert a["publication_date"].startswith("2017/10")
    assert a["doi"] == "10.1038/s41467-017-00922-9" and a["pmcid"] == "PMC5634471"
    assert a["journal"]["iso_abbreviation"] == "Nat Commun"
    assert a["authors"][0]["last_name"] == "Christopher" and a["authors"][0]["affiliations"]
    assert any(au.get("orcid") for au in a["authors"])
    assert a["abstract"] and a["mesh_terms"] and "Journal Article" in a["publication_types"]


def test_related_articles_are_limited_by_elink_and_checked():
    free, _ = run("find_related_articles", pmids=[EARLY], max_results=5)
    held, log = run("find_related_articles", LIMIT, pmids=[EARLY], max_results=5)
    assert LATE in {r["pmid"] for r in free["results"][0]["related"]}
    related = held["results"][0]["related"]
    assert related and all(parse_date(r["entry_date"]) <= LIMIT.latest for r in related)
    assert all(r["score"] for r in related)
    elink = next(params(r) for r in log if r["url"].endswith("elink.fcgi"))
    assert (elink["datetype"], elink["maxdate"]) == ("edat", "2019/08/22")


def test_related_articles_of_a_later_article_are_withheld():
    held, log = run("find_related_articles", LIMIT, pmids=[LATE], max_results=5)
    assert held["results"] == [] and held["withheld"][0]["id"] == LATE
    assert not any(r["url"].endswith("elink.fcgi") for r in log)


def test_undated_link_types_are_not_available_under_a_limit():
    with pytest.raises(ToolFailure, match="pubmed_gene is not available"):
        run("find_related_articles", LIMIT, pmids=[EARLY], link_type="pubmed_gene")


def test_pmc_links():
    out, _ = run("find_related_articles", pmids=[EARLY], link_type="pubmed_pmc")
    assert out["results"] == [{"pmid": EARLY, "links": ["PMC5634471"]}]


def test_id_conversion_withholds_a_later_article():
    dois = ["10.1038/s41467-017-00922-9", "10.1073/pnas.2013552117"]
    free, _ = run("convert_article_ids", ids=dois, id_type="doi")
    held, _ = run("convert_article_ids", LIMIT, ids=dois, id_type="doi")
    assert [r["pmid"] for r in free["records"]] == [EARLY, LATE]
    assert [r["pmid"] for r in held["records"]] == [EARLY]
    assert held["withheld"][0]["id"] == dois[1]
    one, _ = run("convert_article_ids", ids=[EARLY], id_type="pmid")
    assert one["records"] == [{"requested_id": EARLY, "pmid": EARLY, "pmcid": "PMC5634471",
                               "doi": "10.1038/s41467-017-00922-9"}]


def test_citations_found_withheld_and_not_found():
    from fixtures.pubmed.record_fixtures import CITATIONS
    free, _ = run("lookup_article_by_citation", citations=CITATIONS)
    held, _ = run("lookup_article_by_citation", LIMIT, citations=CITATIONS)
    assert [(r["key"], r["status"]) for r in free["results"]] == [
        ("lsd1-2017", "found"), ("lsd1-2020", "found"), ("missing", "not_found")]
    assert [(r["key"], r["status"]) for r in held["results"]] == [
        ("lsd1-2017", "found"), ("lsd1-2020", "withheld"), ("missing", "not_found")]
    assert held["results"][0]["article"]["pmid"] == EARLY and "title" in held["results"][0]["article"]


def test_full_text_with_licence_and_sections():
    out, _ = run("get_full_text_article", pmc_ids=["PMC5634471"])
    a = out["articles"][0]
    assert a["available"] and a["pmid"] == EARLY
    assert a["license"]["url"] == "https://creativecommons.org/licenses/by/4.0/"
    titles = [s["title"] for s in a["sections"]]
    assert titles[0] == "Introduction" and any(t.startswith("Results > ") for t in titles)
    assert a["figures"] and a["abstract"]


def test_a_later_full_text_is_never_fetched():
    held, log = run("get_full_text_article", LIMIT, pmc_ids=["PMC5634471", "PMC7682552"])
    assert [a["pmcid"] for a in held["articles"]] == ["PMC5634471"]
    assert held["withheld"][0]["id"] == "PMC7682552"
    efetch = [params(r) for r in log if r["url"].endswith("efetch.fcgi")]
    assert [e["id"] for e in efetch] == ["5634471"]


def test_mesh_headings_introduced_after_the_limit_are_withheld():
    free, _ = run("lookup_mesh", term="tauopathy", max_results=3)
    held, _ = run("lookup_mesh", DateLimit.parse("2009/12/31"), term="tauopathy", max_results=3)
    assert "Frontotemporal Dementia" in [h["heading"] for h in free["headings"]]
    assert "Frontotemporal Dementia" not in [h["heading"] for h in held["headings"]]
    assert "Tauopathies" in [h["heading"] for h in held["headings"]] and held["withheld"]


@pytest.mark.parametrize("name, kwargs, match", [
    ("search_articles", {"query": "  "}, "empty"),
    ("search_articles", {"query": "x", "sort": "newest"}, "sort must be"),
    ("search_articles", {"query": "x", "date_from": "last year"}, "not a date"),
    ("get_article_metadata", {"pmids": ["PMC5634471"]}, "not a PMID"),
    ("get_full_text_article", {"pmc_ids": ["doi:10.1/x"]}, "not a PMC ID"),
    ("convert_article_ids", {"ids": ["x"], "id_type": "isbn"}, "id_type must be"),
])
def test_bad_input_is_a_failure_the_model_can_read(name, kwargs, match):
    with pytest.raises(ToolFailure, match=match):
        run(name, **kwargs)


def test_a_request_not_in_the_cache_fails_offline():
    with pytest.raises(ToolFailure, match="not in the cache"):
        run("search_articles", query="something never recorded")


# --- the parser, on records built for it ----------------------------------------

_RECORD = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>
<Journal><JournalIssue><Volume>3</Volume><PubDate><MedlineDate>2019 Jul-Aug</MedlineDate></PubDate></JournalIssue>
<Title>J</Title></Journal><ArticleTitle>A <i>tau</i> study</ArticleTitle>
<Abstract><AbstractText Label="BACKGROUND">Why.</AbstractText><AbstractText Label="RESULTS">What.</AbstractText></Abstract>
<AuthorList><Author EqualContrib="Y"><LastName>Doe</LastName><ForeName>Jane</ForeName>
<Identifier Source="ORCID">https://orcid.org/0000-0002-1825-0097</Identifier></Author>
<Author><CollectiveName>The Consortium</CollectiveName></Author></AuthorList>
<PublicationTypeList><PublicationType>Journal Article</PublicationType>
<PublicationType>Retracted Publication</PublicationType></PublicationTypeList></Article>
<CommentsCorrectionsList><CommentsCorrections RefType="RetractionIn"><RefSource>J 2024</RefSource><PMID>9</PMID>
</CommentsCorrections></CommentsCorrectionsList></MedlineCitation>
<PubmedData><History><PubMedPubDate PubStatus="entrez"><Year>2019</Year><Month>7</Month><Day>2</Day></PubMedPubDate>
</History><ArticleIdList><ArticleId IdType="doi">10.1/x</ArticleId></ArticleIdList>
<ReferenceList><Reference><ArticleIdList><ArticleId IdType="pmc">PMC999</ArticleId></ArticleIdList></Reference>
</ReferenceList></PubmedData></PubmedArticle></PubmedArticleSet>"""


def test_the_parser_keeps_every_abstract_section_and_markup_free_titles():
    a = parse.efetch_articles(_RECORD, limited=False)[0]
    assert a["title"] == "A tau study"
    assert a["abstract"] == "BACKGROUND: Why.\n\nRESULTS: What."
    assert a["publication_date"] == "2019 Jul-Aug" and a["entry_date"] == "2019/07/02"
    assert a["authors"][0] == {"name": "Doe Jane", "last_name": "Doe", "fore_name": "Jane",
                               "orcid": "0000-0002-1825-0097", "equal_contribution": True}
    assert a["authors"][1] == {"name": "The Consortium", "collective_name": "The Consortium"}
    assert a["doi"] == "10.1/x" and "pmcid" not in a  # a reference's PMC ID is not the article's


def test_later_events_are_left_out_under_a_limit():
    free = parse.efetch_articles(_RECORD, limited=False)[0]
    held = parse.efetch_articles(_RECORD, limited=True)[0]
    assert "Retracted Publication" in free["publication_types"] and free["comments_corrections"][0]["pmid"] == "9"
    assert held["publication_types"] == ["Journal Article"] and "comments_corrections" not in held


def test_a_record_without_dates_does_not_stop_the_parser():
    bare = "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>2</PMID><Article><ArticleTitle>T</ArticleTitle>" \
           "</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"
    a = parse.efetch_articles(bare, limited=True)[0]
    assert a == {"pmid": "2", "title": "T"}
    assert not LIMIT.allows(parse_date(a.get("entry_date")))


# --- dates ----------------------------------------------------------------------

def test_dates():
    assert str(LIMIT) == "2019/08/22"
    with pytest.raises(ValueError):
        DateLimit.parse("2019")
    assert parse_date("2017/10/11 06:00").isoformat() == "2017-10-11"
    assert parse_date("2019-02-30") is None
    assert LIMIT.allows(parse_date("2019/08/22")) and not LIMIT.allows(parse_date("2019/08/23"))
    assert not LIMIT.allows(None)
    early = DateLimit.parse("2010/01/01")
    assert earlier(LIMIT, early) == early and earlier(None, LIMIT) == LIMIT and earlier(None, None) is None


# --- the client: NCBI's terms, retries, cache ---------------------------------------

class _Sleeps:
    def __init__(self):
        self.calls = []

    async def __call__(self, seconds):
        self.calls.append(seconds)


def _client(handler, **kwargs) -> EUtils:
    return EUtils(transport=httpx.MockTransport(handler), sleep=_Sleeps(), **kwargs)


def test_identification_is_sent_but_never_cached_or_recorded(tmp_path):
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"esearchresult": {"count": "0", "idlist": []}})

    client = _client(handler, api_key="KEY123", email="contact@example.org", cache=Cache(tmp_path))

    async def go():
        log = []
        token = REQUESTS.set(log)
        try:
            await tools.search_articles(Call(client), "x")
            await tools.search_articles(Call(client), "x")
        finally:
            REQUESTS.reset(token)
        return log

    log = asyncio.run(go())
    assert len(seen) == 1, "the second search came from the cache"
    assert seen[0]["tool"] == "mmqc-harness-pubmed"
    assert seen[0]["email"] == "contact@example.org" and seen[0]["api_key"] == "KEY123"
    stored = "".join(p.read_text() for p in tmp_path.rglob("*.json"))
    recorded = json.dumps([redacted(r) for r in log])
    for secret in ("KEY123", "contact@example.org", "mmqc-harness-pubmed"):
        assert secret not in stored and secret not in recorded
    assert [r["cached"] for r in log] == [False, True]


def test_an_echoed_key_and_email_are_scrubbed_before_anything_keeps_them(tmp_path):
    """The PMC ID Converter echoes the request, key and email included."""
    def handler(request):
        echo = str(request.url.query, "ascii")
        return httpx.Response(200, json={"status": "ok", "request": {"echo": echo, "email": "a.b+c@example.org"},
                                         "records": []})

    client = _client(handler, api_key="KEY123", email="a.b+c@example.org", cache=Cache(tmp_path))
    resp = asyncio.run(client.request("https://example.org/idconv", {"ids": "1"}))
    stored = "".join(p.read_text() for p in tmp_path.rglob("*.json"))
    for text in (resp.text, stored):
        assert "KEY123" not in text and "example.org" not in text.replace("https://example.org", "")
        assert "a.b%2Bc%40" not in text and "<api_key>" in text and "<email>" in text


def test_transient_failures_are_retried_with_backoff():
    answers = iter([httpx.Response(503), httpx.Response(429, headers={"Retry-After": "7"}),
                    httpx.Response(200, text='{"error":"API rate limit exceeded","count":"0"}'),
                    httpx.Response(200, json={"ok": 1})])
    client = _client(lambda request: next(answers), backoff=1.0)
    resp = asyncio.run(client.eutil("einfo.fcgi", {"retmode": "json"}))
    assert resp.json() == {"ok": 1}
    waits = client.sleep.calls
    retry_waits = [w for w in waits if w >= 1.0]
    assert len(retry_waits) == 3
    assert 1.0 <= retry_waits[0] < 1.3 and 7.0 <= retry_waits[1] < 7.3 and 4.0 <= retry_waits[2] < 4.3


def test_ncbi_failures_end_as_a_readable_error():
    client = _client(lambda request: httpx.Response(502), max_attempts=3)
    with pytest.raises(EUtilsError, match="did not answer after 3 attempts") as caught:
        asyncio.run(client.eutil("esearch.fcgi", {}))
    assert caught.value.retryable
    refused = _client(lambda request: httpx.Response(400, text="bad query"))
    with pytest.raises(EUtilsError, match="HTTP 400") as caught:
        asyncio.run(refused.eutil("esearch.fcgi", {}))
    assert not caught.value.retryable


def test_the_rate_limiter_spaces_requests():
    now = [0.0]
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(10.0, clock=lambda: now[0], sleep=sleep)

    async def go():
        for _ in range(4):
            await limiter.acquire()
    asyncio.run(go())
    assert waits == pytest.approx([0.1, 0.1, 0.1])
    assert EUtils().limiter.interval == pytest.approx(1 / 3) and EUtils(api_key="k").limiter.interval == 0.1


# --- the server: sessions, records, MCP ----------------------------------------------

def test_a_session_names_itself_and_its_limit_in_headers():
    settings = Settings(eutils=offline(), limit=DateLimit.parse("2020/01/01"))
    assert session_of(None, settings) == ("default", settings.limit)
    assert session_of({"Mmqc-Session": "run/fig1", "Mmqc-Date-Limit": "2019/08/22"}, settings) == ("run/fig1", LIMIT)
    # The server's limit is a ceiling: a session cannot lift it.
    assert session_of({"mmqc-date-limit": "2025/01/01"}, settings)[1] == settings.limit
    from mcp.server.mcpserver.exceptions import ToolError
    for bad in ("../elsewhere", "/abs", "a/../b", "a b"):
        with pytest.raises(ToolError, match="not a safe name"):
            session_of({"Mmqc-Session": bad}, settings)
    with pytest.raises(ToolError, match="not usable"):
        session_of({"Mmqc-Date-Limit": "2019"}, settings)


def test_the_server_offers_the_seven_tools_with_anthropic_s_names():
    server = build_server(Settings(eutils=offline()))
    listed = {t.name: t for t in asyncio.run(server.list_tools())}
    assert sorted(listed) == sorted(["search_articles", "get_article_metadata", "find_related_articles",
                                     "convert_article_ids", "lookup_article_by_citation", "get_full_text_article",
                                     "lookup_mesh"])
    search = listed["search_articles"].input_schema["properties"]
    assert set(search) == {"query", "max_results", "retstart", "sort", "date_from", "date_to", "datetype"}
    assert "ctx" not in search


def test_over_http_each_session_gets_its_limit_and_its_record(tmp_path):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    server = build_server(Settings(eutils=offline(), record_root=tmp_path))
    app = server.streamable_http_app()
    url = "http://127.0.0.1:8791"

    async def go():
        async with app.router.lifespan_context(app):
            http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=url,
                                      headers={"Mmqc-Session": "run/fig1", "Mmqc-Date-Limit": "2019/08/22"})
            async with Client(streamable_http_client(f"{url}/mcp", http_client=http)) as client:
                found = await client.call_tool("search_articles", {"query": LSD1, "max_results": 5})
                failed = await client.call_tool("get_article_metadata", {"pmids": ["not-a-pmid"]})
                return found, failed

    found, failed = asyncio.run(go())
    assert not found.is_error and [a["pmid"] for a in found.structured_content["articles"]] == [EARLY]
    assert failed.is_error and "not a PMID" in failed.content[0].text
    lines = [json.loads(x) for x in (tmp_path / "run" / "fig1" / "pubmed.jsonl").read_text().splitlines()]
    assert [x["tool"] for x in lines] == ["search_articles", "get_article_metadata"]
    assert lines[0]["date_limit"] == "2019/08/22" and lines[0]["requests"][0]["cached"] is True
    assert lines[0]["result"]["articles"][0]["pmid"] == EARLY
    assert "not a PMID" in lines[1]["error"] and lines[1]["requests"] == []



def test_numbers_are_accepted_where_text_is_expected():
    """dagskill's sessions sent a citation's year as a number; PMIDs come as numbers too."""
    from mcp import Client

    from fixtures.pubmed.record_fixtures import CITATIONS

    numeric = [dict(c, year=int(c["year"]), volume=int(c["volume"])) for c in CITATIONS]

    async def go():
        async with Client(build_server(Settings(eutils=offline()))) as client:
            cited = await client.call_tool("lookup_article_by_citation", {"citations": numeric})
            records = await client.call_tool("get_article_metadata", {"pmids": [int(EARLY), int(LATE)]})
            return cited, records

    cited, records = asyncio.run(go())
    assert not cited.is_error and cited.structured_content["results"][0]["article"]["pmid"] == EARLY
    assert not records.is_error and [a["pmid"] for a in records.structured_content["articles"]] == [EARLY, LATE]


# --- output schemas -------------------------------------------------------------------

def test_every_tool_declares_its_result_and_every_recorded_result_validates():
    """Each recorded call through MCP: the SDK validates the result against the
    tool's declared model, and fails the call if it does not match."""
    from mcp import Client

    from fixtures.pubmed.record_fixtures import CALLS

    async def go():
        out = []
        for name, limit, kwargs in CALLS:
            async with Client(build_server(Settings(eutils=offline(), limit=limit))) as client:
                out.append((name, await client.call_tool(name, kwargs)))
        return out

    server = build_server(Settings(eutils=offline()))
    for tool in asyncio.run(server.list_tools()):
        schema = tool.output_schema
        assert schema and schema.get("additionalProperties") is False and schema["properties"], tool.name
    def empties(value, top=True):
        """Paths to nulls and empty lists, below the result's own keys."""
        if isinstance(value, dict):
            for key, item in value.items():
                if item is None or (item == [] and not top):
                    yield key
                yield from empties(item, top=False)
        elif isinstance(value, list):
            for item in value:
                yield from empties(item, top=False)

    for name, result in asyncio.run(go()):
        assert not result.is_error, (name, result.content[0].text[:300])
        assert result.structured_content, name
        # The two copies are one: the text the model reads is the structured content.
        assert len(result.content) == 1 and json.loads(result.content[0].text) == result.structured_content, name
        # Compact: no nulls anywhere, no empty lists inside records.
        assert not list(empties(result.structured_content)), (name, list(empties(result.structured_content)))


def test_an_empty_answer_keeps_the_list_it_is_about():
    from mmqc_harness.mcp_servers.pubmed import models
    from mmqc_harness.mcp_servers.pubmed.server import as_result

    data = as_result(models.SearchResult, {"count": 0, "retstart": 0, "returned": 0, "articles": [],
                                           "query_translation": None, "warnings": []})
    assert data == {"count": 0, "retstart": 0, "returned": 0, "articles": []}


def test_a_result_off_its_schema_fails_the_call_and_is_recorded(tmp_path, monkeypatch):
    from mcp import Client

    from mmqc_harness.mcp_servers.pubmed import tools

    async def off_schema(call, **inputs):
        return {"count": 1, "retstart": 0, "returned": 1, "articles": [], "unexpected": True}

    monkeypatch.setattr(tools, "search_articles", off_schema)

    async def go():
        async with Client(build_server(Settings(eutils=offline(), record_root=tmp_path))) as client:
            return await client.call_tool("search_articles", {"query": LSD1})

    result = asyncio.run(go())
    assert result.is_error and "did not match its schema" in result.content[0].text
    entry = json.loads((tmp_path / "default" / "pubmed.jsonl").read_text())
    assert "result" not in entry and entry["schema_errors"][0]["loc"] == ["unexpected"]


def test_a_result_that_does_not_match_its_model_is_refused():
    from pydantic import ValidationError

    from mmqc_harness.mcp_servers.pubmed import models

    with pytest.raises(ValidationError):
        models.SearchResult.model_validate({"count": 1, "retstart": 0, "returned": 1, "unexpected": True})
    with pytest.raises(ValidationError):
        models.ShortRecord.model_validate({"pmid": "1", "authors": ["Christopher MA"]})


def test_short_records_share_the_full_record_s_shapes():
    out, _ = run("search_articles", query=LSD1, max_results=5)
    early = next(a for a in out["articles"] if a["pmid"] == EARLY)
    assert early["authors"][0] == {"name": "Christopher MA"}
    assert early["journal"]["iso_abbreviation"] == "Nat Commun" and early["publication_date"] == "2017/10/09"
    full, _ = run("get_article_metadata", pmids=[EARLY, LATE])
    assert full["articles"][0]["authors"][0]["name"] == "Christopher MA"
