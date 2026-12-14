"""The PubMed MCP server's tools against NCBI itself. Opt-in: from
mmqc_harness/,

    MMQC_PUBMED_LIVE=1 uv run --group test --all-extras --env-file ../.env pytest -q tests/test_pubmed_live.py

with `NCBI_API_KEY` and `NCBI_EMAIL` in `.env` (without a key the tests run at
3 requests a second, and the key test is skipped). No cache: every call goes
to NCBI. Public queries only: dagskill's date-check case (a preprint posted on
2019/08/22; PMID 28993646 entered PubMed in 2017, 33139560 in 2020) and
Watson and Crick 1953 (in PubMed, not in PubMed Central). PubMed grows, so the
tests check what must hold, not exact counts.
"""

import asyncio
import os
import time

import pytest

pytest.importorskip("mcp")

if os.environ.get("MMQC_PUBMED_LIVE") != "1":
    pytest.skip("live NCBI tests: set MMQC_PUBMED_LIVE=1", allow_module_level=True)

from mmqc_harness.mcp_servers.pubmed import Call, DateLimit, EUtils, Settings, ToolFailure, build_server, models, tools  # noqa: E402
from mmqc_harness.mcp_servers.pubmed.dates import parse_date  # noqa: E402

LIMIT = DateLimit.parse("2019/08/22")
LSD1 = "LSD1 tau neurodegeneration"
EARLY, LATE = "28993646", "33139560"
EARLY_DOI, LATE_DOI = "10.1038/s41467-017-00922-9", "10.1073/pnas.2013552117"
EARLY_PMC, LATE_PMC = "PMC5634471", "PMC7682552"
#: Watson and Crick 1953: in PubMed, not in PubMed Central.
DNA_PMID, DNA_DOI = "13054692", "10.1038/171737a0"


#: Each tool's declared result, which every live result is validated against.
RESULTS = {"search_articles": models.SearchResult, "get_article_metadata": models.MetadataResult,
           "find_related_articles": models.RelatedResult, "convert_article_ids": models.ConvertResult,
           "lookup_article_by_citation": models.CitationResult, "get_full_text_article": models.FullTextResult,
           "lookup_mesh": models.MeshResult}


def live(name, limit=None, **kwargs):
    """One tool, on a fresh client (no cache) with the key and email from the
    environment; its result validated against the tool's declared model."""
    async def go():
        client = EUtils.from_environment()
        try:
            return await tools.guarded(getattr(tools, name)(Call(client, limit), **kwargs))
        finally:
            await client.aclose()
    out = asyncio.run(go())
    RESULTS[name].model_validate(out)
    return out


def within(records, limit=LIMIT):
    """Every record has an entry date, on or before the limit."""
    return all(parse_date(r.get("entry_date")) and parse_date(r["entry_date"]) <= limit.latest for r in records)


# --- search ------------------------------------------------------------------------

def test_search_finds_both_articles_without_a_limit():
    out = live("search_articles", query=LSD1, max_results=20)
    pmids = [a["pmid"] for a in out["articles"]]
    assert {EARLY, LATE} <= set(pmids) and out["count"] >= 3
    assert "lsd1" in out["query_translation"].lower() and "date_limit" not in out


def test_search_under_the_limit_finds_only_the_earlier_article():
    out = live("search_articles", LIMIT, query=LSD1, max_results=20)
    pmids = [a["pmid"] for a in out["articles"]]
    assert EARLY in pmids and LATE not in pmids and within(out["articles"])
    assert "Date - Entry" in out["query_translation"] and "2019/08/22" in out["date_limit"]


def test_a_broad_search_under_the_limit_leaks_nothing():
    free = live("search_articles", query="tau protein", max_results=100, sort="pub_date")
    held = live("search_articles", LIMIT, query="tau protein", max_results=100, sort="pub_date")
    assert held["count"] < free["count"]
    assert held["returned"] == 100 and within(held["articles"])
    assert "withheld" not in held, "the query's own limit should already have kept later records out"


def test_search_dates_and_paging():
    out = live("search_articles", LIMIT, query="tau protein", max_results=10, retstart=10,
               date_from="2015/01/01", date_to="2030/12/31")
    assert out["retstart"] == 10 and out["returned"] == 10 and within(out["articles"])
    assert all(parse_date(a["entry_date"]).year >= 2014 for a in out["articles"])


# --- article records ----------------------------------------------------------------

def test_metadata_gives_the_full_record():
    out = live("get_article_metadata", pmids=[EARLY, LATE])
    early, late = out["articles"]
    assert (early["pmid"], late["pmid"]) == (EARLY, LATE)
    assert early["entry_date"] == "2017/10/11" and early["doi"] == EARLY_DOI and early["pmcid"] == EARLY_PMC
    assert early["authors"][0]["last_name"] == "Christopher" and early["authors"][0]["affiliations"]
    assert early["abstract"] and early["mesh_terms"] and early["journal"]["iso_abbreviation"] == "Nat Commun"


def test_metadata_withholds_the_later_article_under_the_limit():
    out = live("get_article_metadata", LIMIT, pmids=[EARLY, LATE, "999999999"])
    assert [a["pmid"] for a in out["articles"]] == [EARLY]
    assert [w["id"] for w in out["withheld"]] == [LATE] and out["not_found"] == ["999999999"]
    assert "comments_corrections" not in out["articles"][0]


# --- related articles ---------------------------------------------------------------

def test_related_articles_include_the_later_one_only_without_a_limit():
    free = live("find_related_articles", pmids=[EARLY], max_results=10)
    held = live("find_related_articles", LIMIT, pmids=[EARLY], max_results=10)
    assert LATE in [r["pmid"] for r in free["results"][0]["related"]]
    related = held["results"][0]["related"]
    assert len(related) == 10 and LATE not in [r["pmid"] for r in related] and within(related)
    assert all(r["score"] for r in related)


def test_related_articles_of_the_later_article_are_withheld():
    out = live("find_related_articles", LIMIT, pmids=[LATE])
    assert out["results"] == [] and out["withheld"][0]["id"] == LATE


def test_pmc_and_gene_links():
    pmc = live("find_related_articles", pmids=[EARLY], link_type="pubmed_pmc")
    assert pmc["results"][0]["links"] == [EARLY_PMC]
    gene = live("find_related_articles", pmids=[EARLY], link_type="pubmed_gene")
    assert gene["results"][0]["links"], "LSD1 (KDM1A) should be linked to Gene"
    with pytest.raises(ToolFailure, match="not available"):
        live("find_related_articles", LIMIT, pmids=[EARLY], link_type="pubmed_gene")


# --- IDs and citations --------------------------------------------------------------

def test_id_conversion_in_and_out_of_pubmed_central():
    out = live("convert_article_ids", ids=[EARLY_DOI, DNA_DOI], id_type="doi")
    by_id = {r["requested_id"]: r for r in out["records"]}
    assert by_id[EARLY_DOI]["pmid"] == EARLY and by_id[EARLY_DOI]["pmcid"] == EARLY_PMC
    assert by_id[DNA_DOI]["pmid"] == DNA_PMID and "pmcid" not in by_id[DNA_DOI]
    out = live("convert_article_ids", ids=[DNA_PMID, EARLY], id_type="pmid")
    by_id = {r["requested_id"]: r for r in out["records"]}
    assert by_id[DNA_PMID]["doi"].lower() == DNA_DOI and by_id[EARLY]["pmcid"] == EARLY_PMC
    out = live("convert_article_ids", ids=[EARLY_PMC], id_type="pmcid")
    assert out["records"][0]["pmid"] == EARLY


def test_id_conversion_withholds_the_later_article_under_the_limit():
    out = live("convert_article_ids", LIMIT, ids=[EARLY_DOI, LATE_DOI], id_type="doi")
    assert [r["pmid"] for r in out["records"]] == [EARLY] and out["withheld"][0]["id"] == LATE_DOI


def test_citations_found_withheld_and_not_found():
    citations = [
        {"journal": "Nat Commun", "year": "2017", "volume": "8", "first_page": "805", "author": "Christopher MA",
         "key": "early"},
        {"journal": "Proc Natl Acad Sci U S A", "year": "2020", "volume": "117", "first_page": "29133",
         "author": "Engstrom AK", "key": "late"},
        {"journal": "Nature", "year": "1953", "volume": "171", "first_page": "737", "author": "Watson JD",
         "key": "dna"},
        {"journal": "Nat Commun", "year": "2017", "volume": "8", "first_page": "999999", "author": "Nobody X",
         "key": "missing"},
    ]
    free = live("lookup_article_by_citation", citations=citations)
    assert [(r["key"], r["status"], (r.get("article") or {}).get("pmid")) for r in free["results"]] == [
        ("early", "found", EARLY), ("late", "found", LATE), ("dna", "found", DNA_PMID),
        ("missing", "not_found", None)]
    held = live("lookup_article_by_citation", LIMIT, citations=citations)
    assert [r["status"] for r in held["results"]] == ["found", "withheld", "found", "not_found"]


# --- full text and MeSH -------------------------------------------------------------

def test_full_text_from_pubmed_central():
    out = live("get_full_text_article", pmc_ids=[EARLY_PMC])
    a = out["articles"][0]
    assert a["available"] and a["pmid"] == EARLY and "creativecommons.org" in a["license"]["url"]
    assert [s["title"] for s in a["sections"]][0] == "Introduction" and a["figures"]
    assert sum(len(s["text"]) for s in a["sections"]) > 20_000


def test_full_text_under_the_limit_keeps_the_earlier_article_only():
    out = live("get_full_text_article", LIMIT, pmc_ids=[EARLY_PMC, LATE_PMC, "PMC99999999999"])
    assert [a["pmcid"] for a in out["articles"]] == [EARLY_PMC]
    assert out["withheld"][0]["id"] == LATE_PMC and out["not_found"] == ["PMC99999999999"]


def test_mesh_lookup():
    out = live("lookup_mesh", term="tauopathy", max_results=5)
    tauopathies = next(h for h in out["headings"] if h["heading"] == "Tauopathies")
    assert tauopathies["mesh_id"].startswith("D") and tauopathies["tree_numbers"]
    assert tauopathies["scope_note"] and "metabolism" in tauopathies["subheadings"]
    held = live("lookup_mesh", DateLimit.parse("2009/12/31"), term="tauopathy", max_results=5)
    assert "Frontotemporal Dementia" not in [h["heading"] for h in held["headings"]] and held["withheld"]


# --- NCBI's terms, and the server -----------------------------------------------------

@pytest.mark.skipif(not os.environ.get("NCBI_API_KEY"), reason="needs NCBI_API_KEY")
def test_the_key_is_accepted_and_the_rate_holds_under_load():
    """30 requests at once: the limiter spaces them at 10 a second, NCBI
    accepts the key and refuses none."""
    pmids = [EARLY, LATE, DNA_PMID]

    async def go():
        client = EUtils.from_environment()
        assert client.api_key and client.email and client.limiter.interval == pytest.approx(0.1)
        started = time.monotonic()
        try:
            results = await asyncio.gather(*(tools.get_article_metadata(Call(client), [pmids[i % 3]])
                                             for i in range(30)))
        finally:
            await client.aclose()
        return results, time.monotonic() - started

    results, seconds = asyncio.run(go())
    assert all(len(r["articles"]) == 1 for r in results)
    assert seconds >= 2.8, "30 requests at 10 a second take at least 2.9 s"


def test_one_call_through_mcp_over_http(tmp_path):
    import json

    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    server = build_server(Settings(eutils=EUtils.from_environment(), record_root=tmp_path))
    app = server.streamable_http_app()
    url = "http://127.0.0.1:8791"

    async def go():
        async with app.router.lifespan_context(app):
            http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=url,
                                      headers={"Mmqc-Session": "live", "Mmqc-Date-Limit": "2019/08/22"})
            async with Client(streamable_http_client(f"{url}/mcp", http_client=http)) as client:
                return await client.call_tool("search_articles", {"query": LSD1, "max_results": 5})

    found = asyncio.run(go())
    assert not found.is_error and [a["pmid"] for a in found.structured_content["articles"]] == [EARLY]
    assert json.loads(found.content[0].text) == found.structured_content
    record = json.loads((tmp_path / "live" / "pubmed.jsonl").read_text())
    sent = json.dumps(record["requests"])
    assert record["requests"][0]["cached"] is False
    assert os.environ.get("NCBI_EMAIL", "@") not in sent and "api_key" not in sent
