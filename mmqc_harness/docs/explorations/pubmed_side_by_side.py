"""Gate 4C: real PubMed calls from dagskill's sessions, sent to our server and
to Anthropic's, side by side. Not scored.

Each case is one call as a dagskill session made it (input verbatim from its
`tool_audit.json`). Both servers get the same input over MCP. Our server also
gets the preprint's posting date (from its DOI) as the session's date limit,
as Milestone 5 will send it; Anthropic's server gets only the input's own
dates. The raw results go to `pubmed-side-by-side/`, and the page for reading
them to `pubmed-side-by-side.md` (the observations at its end are written by
hand). From mmqc_harness/:

    uv run --all-extras --env-file ../.env python docs/explorations/pubmed_side_by_side.py
"""

import asyncio
import json
import re
import tempfile
from pathlib import Path

from mcp import Client

from mmqc_harness.mcp_servers.pubmed import DateLimit, EUtils, Settings, build_server

HERE = Path(__file__).parent
RAW = HERE / "pubmed-side-by-side"
PAGE = HERE / "pubmed-side-by-side.md"
ANTHROPIC = "https://pubmed.mcp.claude.com/mcp"
DAGSKILL = "/Users/lemberge/code/dagskill"

#: (preprint DOI, tool, input): verbatim from dagskill's audits.
CASES = [
    ("10.1101/2022.01.04.474903", "search_articles",
     {"query": "RapZ glucosamine-6-phosphate sensing", "date_from": "2019/01/01", "date_to": "2022/01/04",
      "datetype": "edat", "max_results": 5}),
    ("10.1101/2023.08.18.553816", "search_articles",
     {"query": "Acetyl-CoA Derived from Hepatic Peroxisomal beta-Oxidation Inhibits Autophagy mTORC1",
      "datetype": "edat", "date_from": "2019/01/01", "date_to": "2023/08/18", "max_results": 3}),
    ("10.1101/2022.10.06.511141", "search_articles",
     {"query": "NEAT1 MALAT1 half-life", "date_from": "1990", "date_to": "2022/10/05", "datetype": "edat",
      "max_results": 8}),
    ("10.1101/2023.08.24.554606", "search_articles",
     {"query": "dabrafenib endothelial", "datetype": "edat", "date_from": "2000", "date_to": "2023/08/23",
      "max_results": 15}),
    ("10.1101/2024.12.18.628900", "search_articles",
     {"query": "DHCR7 cancer", "datetype": "edat", "date_from": "2000/01/01", "date_to": "2024/12/18",
      "max_results": 10}),
    ("10.1101/2024.12.22.629998", "search_articles",
     {"query": "Maniatis[Author] interferon-beta enhanceosome", "date_from": "2000/01/01", "date_to": "2024/12/22",
      "datetype": "edat", "max_results": 10}),
    ("10.1101/2024.05.29.595146", "get_article_metadata", {"pmids": ["32794627", "16397237", "30104248"]}),
    ("10.1101/2021.03.11.434953", "lookup_article_by_citation", {"citations": [
        {"journal": "PLoS One", "year": 2017, "volume": "12", "first_page": "e0181656", "author": "Charnaud",
         "key": "charnaud"},
        {"journal": "PLoS One", "year": 2016, "volume": "11", "first_page": "e0148517", "author": "Daniyan",
         "key": "daniyan"},
        {"journal": "Cell", "year": 2008, "volume": "134", "first_page": "48", "author": "Maier", "key": "maier"},
        {"journal": "J Biol Chem", "year": 2002, "volume": "277", "first_page": "3902", "author": "Banumathy",
         "key": "banu"},
        {"journal": "PLoS Pathog", "year": 2019, "volume": "15", "first_page": "e1007761", "author": "Looker",
         "key": "looker"}]}),
    ("10.1101/2025.02.21.639491", "convert_article_ids", {"ids": ["37922900", "38453481"], "id_type": "pmid"}),
    ("10.1101/2023.07.12.548712", "get_full_text_article", {"pmc_ids": ["PMC6338385"]}),
    # dagskill's only allowed related-articles call: its tool-access check, the LSD1 case (posted 2019/08/22).
    ("10.1101/745133", "find_related_articles", {"pmids": ["28993646"], "max_results": 20}),
]
#: Posting dates the DOI does not carry (old-style bioRxiv DOIs).
POSTED = {"10.1101/745133": "2019/08/22"}


def posted(doi: str) -> str:
    m = re.match(r"10\.1101/(\d{4})\.(\d{2})\.(\d{2})\.", doi)
    return POSTED[doi] if doi in POSTED else f"{m[1]}/{m[2]}/{m[3]}"


def text_of(result) -> str:
    return "\n".join(getattr(c, "text", "") for c in result.content)


async def call_ours(limit: str, tool: str, args: dict, records: Path):
    settings = Settings(eutils=EUtils.from_environment(), limit=DateLimit.parse(limit), record_root=records,
                        session="side-by-side")
    async with Client(build_server(settings)) as client:
        result = await client.call_tool(tool, args)
    await settings.eutils.aclose()
    return result


async def call_anthropic(tool: str, args: dict):
    async with Client(ANTHROPIC) as client:
        return await client.call_tool(tool, args)


def parsed(result) -> dict:
    if result.structured_content:
        return result.structured_content
    try:
        return json.loads(text_of(result))
    except json.JSONDecodeError:
        return {"text": text_of(result)}


async def titles(pmids: list[str]) -> dict[str, str]:
    """Titles and years for display (no date limit: the page is for reading)."""
    if not pmids:
        return {}
    client = EUtils.from_environment()
    try:
        resp = await client.eutil("esummary.fcgi", {"db": "pubmed", "id": ",".join(pmids), "retmode": "json"})
    finally:
        await client.aclose()
    result = resp.json().get("result", {})
    return {p: f"{result[p].get('title', '')} ({result[p].get('pubdate', '')[:4]}; entered "
               f"{next((h['date'][:10] for h in result[p].get('history', []) if h.get('pubstatus') == 'entrez'), '?')})"
            for p in pmids if p in result}


def search_pmids(tool: str, out: dict) -> list[str]:
    if tool == "search_articles":
        return [a["pmid"] for a in out.get("articles", [])] if "articles" in out else [str(p) for p in out.get("pmids", [])]
    if tool == "find_related_articles":
        if "results" in out:  # ours
            return [r["pmid"] for x in out["results"] for r in x.get("related", [])]
        found = []
        for linkset in out.get("linksets", []) or []:  # Anthropic's: NCBI's raw link sets, every link
            for db in linkset.get("linksetdbs", []) or []:
                found += [str(x.get("id") if isinstance(x, dict) else x) for x in db.get("links", [])]
        if found:
            return found
        for key in ("related_articles", "articles", "results", "links"):
            for x in out.get(key, []) or []:
                found.append(str(x.get("pmid") if isinstance(x, dict) else x))
        return found or [str(p) for p in out.get("pmids", [])]
    return []


def section(i: int, doi: str, tool: str, args: dict, ours, theirs, names: dict[str, str]) -> str:
    o, t = parsed(ours), parsed(theirs)
    lines = [f"## {i}. `{tool}`, from the review of {doi} (posted {posted(doi)})", "",
             f"Input: `{json.dumps(args, ensure_ascii=False)}`", "",
             f"Our date limit: {posted(doi)}. Raw: `pubmed-side-by-side/{i:02d}-ours.json`, "
             f"`{i:02d}-anthropic.json`.", ""]
    if ours.is_error or theirs.is_error:
        lines += [f"- ours: {'error: ' + text_of(ours)[:300] if ours.is_error else 'answered'}",
                  f"- Anthropic's: {'error: ' + text_of(theirs)[:300] if theirs.is_error else 'answered'}", ""]
    if tool in ("search_articles", "find_related_articles"):
        a, b = search_pmids(tool, o), search_pmids(tool, t)
        if tool == "search_articles":
            lines += [f"Count: ours {o.get('count')}, Anthropic's {t.get('total_count', t.get('count'))}.", ""]
            if o.get("query_translation") != t.get("query_translation"):
                lines += ["Query translations differ:", "",
                          f"- ours: `{o.get('query_translation', '')}`",
                          f"- Anthropic's: `{t.get('query_translation', '')}`", ""]
        if len(b) > 25:
            lines += [f"Anthropic's returned {len(b)} links; the first 25 are shown.", ""]
            b = b[:25]
        lines += ["| # | ours | Anthropic's | article |", "|---|---|---|---|"]
        for p in dict.fromkeys(a + b):
            lines.append(f"| {p} | {a.index(p) + 1 if p in a else '–'} | {b.index(p) + 1 if p in b else '–'} "
                         f"| {names.get(p, '')} |")
        lines += ["", f"Same PMIDs in the same order: {a == b}. Shared: {len(set(a) & set(b))} of "
                      f"{len(set(a) | set(b))}.", ""]
    else:
        lines += ["Ours (abridged):", "", "```json", _abridged(o), "```", "",
                  "Anthropic's (abridged):", "", "```json", _abridged(t), "```", ""]
    return "\n".join(lines)


def _abridged(out: dict, width: int = 160) -> str:
    def cut(x, depth=0):
        if isinstance(x, str):
            return x if len(x) <= width else x[:width] + f" … [{len(x)} chars]"
        if isinstance(x, list):
            kept = [cut(v, depth + 1) for v in x[:6]]
            return kept + ([f"… [{len(x)} items]"] if len(x) > 6 else [])
        if isinstance(x, dict):
            return {k: cut(v, depth + 1) for k, v in x.items()}
        return x
    return json.dumps(cut(out), indent=1, ensure_ascii=False)[:6000]


async def main() -> None:
    RAW.mkdir(exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (doi, tool, args) in enumerate(CASES, 1):
            ours = await call_ours(posted(doi), tool, args, Path(tmp))
            theirs = await call_anthropic(tool, args)
            for who, r in (("ours", ours), ("anthropic", theirs)):
                (RAW / f"{i:02d}-{who}.json").write_text(json.dumps(
                    {"is_error": r.is_error, "result": parsed(r)}, indent=1, ensure_ascii=False) + "\n")
            results.append((i, doi, tool, args, ours, theirs))
            print(i, tool, "ours error" if ours.is_error else "ours ok",
                  "theirs error" if theirs.is_error else "theirs ok")
    shown = sorted({p for _, _, tool, _, o, t in results for p in search_pmids(tool, parsed(o)) +
                    search_pmids(tool, parsed(t))})
    names = await titles(shown)
    header = ["# PubMed: our server and Anthropic's, side by side (gate 4C)", "",
              "Eleven calls from dagskill's review sessions, verbatim, sent on 2026-12-14 to our server "
              "(`mmqc_harness.mcp_servers.pubmed`, with the preprint's posting date as the session's date limit) "
              "and to Anthropic's (`https://pubmed.mcp.claude.com/mcp`, the input's own dates only). Not scored. "
              "Generated by `pubmed_side_by_side.py`; the observations at the end are written by hand.", ""]
    PAGE.write_text("\n".join(header + [section(*r, names) for r in results]) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
