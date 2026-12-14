"""Re-record the NCBI responses the PubMed server's tests replay.

Runs every call in `CALLS` against NCBI, caching each response under `responses/`
next to this file; the tests then run the same calls offline from that cache.
Public queries only (dagskill's date-check case: a preprint posted on
2019/08/22). From mmqc_harness/, with the key and contact email, if any, from
the environment:

    uv run --all-extras --env-file ../.env python tests/fixtures/pubmed/record_fixtures.py
"""

import asyncio
import json
import sys
from pathlib import Path

from mmqc_harness.mcp_servers.pubmed import Cache, Call, DateLimit, EUtils, tools

HERE = Path(__file__).parent
LIMIT = DateLimit.parse("2019/08/22")
EARLY = DateLimit.parse("2009/12/31")
LSD1 = "LSD1 tau neurodegeneration"
CITATIONS = [
    {"journal": "Nat Commun", "year": "2017", "volume": "8", "first_page": "805", "author": "Christopher MA",
     "key": "lsd1-2017"},
    {"journal": "Proc Natl Acad Sci U S A", "year": "2020", "volume": "117", "first_page": "29133",
     "author": "Engstrom AK", "key": "lsd1-2020"},
    {"journal": "Nat Commun", "year": "2017", "volume": "8", "first_page": "999999", "author": "Nobody X",
     "key": "missing"},
]
#: (tool, limit, kwargs): what the tests call.
CALLS = [
    ("search_articles", None, {"query": LSD1, "max_results": 5}),
    ("search_articles", LIMIT, {"query": LSD1, "max_results": 5}),
    ("search_articles", LIMIT, {"query": LSD1, "max_results": 5, "date_to": "2021/12/31"}),
    ("get_article_metadata", None, {"pmids": ["28993646", "33139560"]}),
    ("get_article_metadata", LIMIT, {"pmids": ["28993646", "33139560"]}),
    ("find_related_articles", None, {"pmids": ["28993646"], "max_results": 5}),
    ("find_related_articles", LIMIT, {"pmids": ["28993646"], "max_results": 5}),
    ("find_related_articles", LIMIT, {"pmids": ["33139560"], "max_results": 5}),
    ("find_related_articles", None, {"pmids": ["28993646"], "link_type": "pubmed_pmc"}),
    ("convert_article_ids", None, {"ids": ["10.1038/s41467-017-00922-9", "10.1073/pnas.2013552117"],
                                   "id_type": "doi"}),
    ("convert_article_ids", LIMIT, {"ids": ["10.1038/s41467-017-00922-9", "10.1073/pnas.2013552117"],
                                    "id_type": "doi"}),
    ("convert_article_ids", None, {"ids": ["28993646"], "id_type": "pmid"}),
    ("lookup_article_by_citation", None, {"citations": CITATIONS}),
    ("lookup_article_by_citation", LIMIT, {"citations": CITATIONS}),
    ("get_full_text_article", None, {"pmc_ids": ["PMC5634471"]}),
    ("get_full_text_article", LIMIT, {"pmc_ids": ["PMC5634471", "PMC7682552"]}),
    ("lookup_mesh", None, {"term": "tauopathy", "max_results": 3}),
    ("lookup_mesh", EARLY, {"term": "tauopathy", "max_results": 3}),
]


async def record(eutils: EUtils) -> None:
    for name, limit, kwargs in CALLS:
        try:
            out = await tools.guarded(getattr(tools, name)(Call(eutils, limit), **kwargs))
            print(f"== {name} limit={limit} {json.dumps(kwargs)[:80]}\n{json.dumps(out, ensure_ascii=False)[:900]}")
        except tools.ToolFailure as exc:
            print(f"== {name} limit={limit}: FAILURE {exc}")
    await eutils.aclose()


if __name__ == "__main__":
    asyncio.run(record(EUtils.from_environment(cache=Cache(HERE / "responses"))))
    sys.exit(0)
