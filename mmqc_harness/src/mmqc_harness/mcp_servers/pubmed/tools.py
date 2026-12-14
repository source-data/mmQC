"""The seven tools, as plain async functions over an `EUtils` client.

Names and parameters are those of Anthropic's PubMed server where the function
is the same, so dagskill's skills carry over (gate 4A, 2026-12-14);
`lookup_mesh` is ours. Anthropic's `get_copyright_status` is not offered (the
licence comes with the full text), nor a spelling check (NCBI's ESpell answers
nothing but an error, 2026-12-14).

Searches sort by publication date, most recent first, unless the model asks
for relevance (Thomas, 2026-12-14): Anthropic's server sorts by relevance by
default, and PubMed's relevance order changes from one identical request to
the next, while its date order does not.

Under a date limit (`Call.limit`) the server enforces it rather than refusing
calls:

- `search_articles`: the query is ANDed with the limit on the date records
  entered PubMed, whatever dates the model sets, and each result's entry date
  is checked again;
- `find_related_articles`: PubMed's own neighbours are limited by ELink's date
  parameters and checked on what comes back; links to Gene, Protein and
  Nucleotide, whose records carry no such date, are not available;
- the tools that take IDs or citations: an article that entered PubMed after
  the limit is withheld, with a note;
- `lookup_mesh`: headings introduced after the limit's year are withheld.

What cannot be done comes back as `ToolFailure`, whose message is for the
model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import parse
from .dates import EARLIEST, DateLimit, parse_date
from .eutils import IDCONV, EUtils, EUtilsError

MAX_SEARCH_RESULTS = 100
MAX_IDS = 200
MAX_FULL_TEXTS = 10
#: Characters of body text returned per full-text article.
FULL_TEXT_CHARS = 80_000
_LATEST = "3000/12/31"
SORTS = {"relevance": "relevance", "pub_date": "pub_date", "author": "Author", "journal_name": "JournalName",
         "title": "title"}
DATETYPES = ("pdat", "edat", "mdat")
LINK_TYPES = ("pubmed_pubmed", "pubmed_pmc", "pubmed_gene", "pubmed_protein", "pubmed_nucleotide")
#: Link types whose targets carry no PubMed entry date to check.
_UNDATED_LINKS = ("pubmed_gene", "pubmed_protein", "pubmed_nucleotide")


class ToolFailure(Exception):
    """A call that cannot be answered; the message is written for the model."""


@dataclass(frozen=True)
class Call:
    eutils: EUtils
    limit: DateLimit | None = None


def _withheld(pmid: str, limit: DateLimit) -> dict[str, str]:
    return {"id": pmid, "reason": f"entered PubMed after this session's date limit ({limit})"}


def _pmids(values: list[str], what: str = "pmids") -> list[str]:
    out = []
    for v in values or []:
        s = str(v).strip().upper().removeprefix("PMID:").strip()
        if not s.isdigit():
            raise ToolFailure(f"{v!r} is not a PMID (digits only).")
        if s not in out:
            out.append(s)
    if not out:
        raise ToolFailure(f"Give at least one PMID in {what}.")
    if len(out) > MAX_IDS:
        raise ToolFailure(f"At most {MAX_IDS} IDs per call; {len(out)} given.")
    return out


def _pmc_number(value: str) -> str:
    s = str(value).strip().upper()
    s = s.removeprefix("PMCID:").strip().removeprefix("PMC")
    if not s.isdigit():
        raise ToolFailure(f"{value!r} is not a PMC ID (PMC followed by digits).")
    return s


async def _summaries(call: Call, pmids: list[str]) -> dict[str, dict[str, Any]]:
    """uid -> raw ESummary record."""
    if not pmids:
        return {}
    resp = await call.eutils.eutil("esummary.fcgi", {"db": "pubmed", "id": ",".join(pmids), "retmode": "json"},
                                   post=len(pmids) > 50)
    return parse.esummary_records(resp.json())


def _allowed(call: Call, raw: dict[str, Any] | None) -> bool:
    if call.limit is None:
        return True
    return raw is not None and call.limit.allows(parse_date(parse.summary_entry_date(raw)))


def _with_limit(call: Call, result: dict[str, Any]) -> dict[str, Any]:
    if call.limit is not None:
        result["date_limit"] = call.limit.note()
    return result


def _date_arg(value: str | None, name: str) -> str | None:
    if value is None or not str(value).strip():
        return None
    if parse_date(value) is None:
        raise ToolFailure(f"{name} {value!r} is not a date: use YYYY/MM/DD (or YYYY/MM, YYYY).")
    return str(value).strip().replace("-", "/").replace(".", "/")


async def search_articles(call: Call, query: str, max_results: int = 20, retstart: int = 0,
                          sort: str = "pub_date", date_from: str | None = None, date_to: str | None = None,
                          datetype: str = "pdat") -> dict[str, Any]:
    query = (query or "").strip()
    if not query:
        raise ToolFailure("The query is empty.")
    if sort not in SORTS:
        raise ToolFailure(f"sort must be one of {', '.join(SORTS)}.")
    datetype = (datetype or "pdat").lower()
    if datetype not in DATETYPES:
        raise ToolFailure(f"datetype must be one of {', '.join(DATETYPES)}.")
    max_results = max(1, min(int(max_results), MAX_SEARCH_RESULTS))
    retstart = max(0, int(retstart))
    since, until = _date_arg(date_from, "date_from"), _date_arg(date_to, "date_to")
    term = f"({query}) AND {call.limit.term()}" if call.limit else query
    params: dict[str, Any] = {"db": "pubmed", "term": term, "retmax": max_results, "retstart": retstart,
                              "sort": SORTS[sort], "retmode": "json"}
    if since or until:
        # PubMed ignores one date without the other; the missing end is open.
        params |= {"datetype": datetype, "mindate": since or EARLIEST, "maxdate": until or _LATEST}
    resp = await call.eutils.eutil("esearch.fcgi", params, post=len(term) > 1500)
    found = resp.json().get("esearchresult") or {}
    if found.get("ERROR"):
        raise ToolFailure(f"PubMed could not run the search: {found['ERROR']}")
    ids = [str(i) for i in found.get("idlist") or []]
    raw = await _summaries(call, ids)
    articles, withheld = [], 0
    for pmid in ids:
        if not _allowed(call, raw.get(pmid)):
            withheld += 1
            continue
        if pmid in raw:
            articles.append(parse.summary(raw[pmid], limited=call.limit is not None))
    result: dict[str, Any] = {
        "count": int(found.get("count") or 0),
        "retstart": retstart,
        "returned": len(articles),
        "articles": articles,
        "query_translation": found.get("querytranslation", ""),
    }
    notes = _search_notes(found)
    if notes:
        result["warnings"] = notes
    if withheld:
        result["withheld"] = f"{withheld} result(s) entered PubMed after this session's date limit."
    return _with_limit(call, result)


def _search_notes(found: dict[str, Any]) -> list[str]:
    notes = []
    for block in ("errorlist", "warninglist"):
        for kind, values in (found.get(block) or {}).items():
            values = [v for v in values or [] if v]
            if values:
                notes.append(f"{kind}: {', '.join(values)}")
    return notes


async def get_article_metadata(call: Call, pmids: list[str]) -> dict[str, Any]:
    pmids = _pmids(pmids)
    resp = await call.eutils.eutil("efetch.fcgi", {"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"},
                                   post=len(pmids) > 50)
    try:
        records = parse.efetch_articles(resp.text, limited=call.limit is not None)
    except parse.ParseError as exc:
        raise ToolFailure(str(exc)) from exc
    by_pmid = {r["pmid"]: r for r in records}
    articles, withheld = [], []
    for pmid in pmids:
        record = by_pmid.get(pmid)
        if record is None:
            continue
        if call.limit and not call.limit.allows(parse_date(record.get("entry_date"))):
            withheld.append(_withheld(pmid, call.limit))
            continue
        articles.append(record)
    result: dict[str, Any] = {"articles": articles}
    missing = [p for p in pmids if p not in by_pmid]
    if missing:
        result["not_found"] = missing
    if withheld:
        result["withheld"] = withheld
    if call.limit is not None:
        result["left_out_under_the_limit"] = list(parse.LATER_EVENTS)
    return _with_limit(call, result)


async def find_related_articles(call: Call, pmids: list[str], link_type: str = "pubmed_pubmed",
                                max_results: int = 20) -> dict[str, Any]:
    pmids = _pmids(pmids)
    if link_type not in LINK_TYPES:
        raise ToolFailure(f"link_type must be one of {', '.join(LINK_TYPES)}.")
    if call.limit and link_type in _UNDATED_LINKS:
        raise ToolFailure(f"{link_type} is not available in this session: its records cannot be checked against "
                          f"the date limit ({call.limit}). pubmed_pubmed and pubmed_pmc are.")
    max_results = max(1, min(int(max_results), MAX_SEARCH_RESULTS))
    withheld: list[dict[str, str]] = []
    if call.limit:
        given = await _summaries(call, pmids)
        allowed = [p for p in pmids if _allowed(call, given.get(p))]
        withheld = [_withheld(p, call.limit) for p in pmids if p not in allowed]
        pmids = allowed
    results: list[dict[str, Any]] = []
    if pmids:
        db = link_type.removeprefix("pubmed_")
        scored = link_type == "pubmed_pubmed"
        params: list[tuple[str, str]] = [("dbfrom", "pubmed"), ("db", db), ("linkname", link_type),
                                         ("cmd", "neighbor_score" if scored else "neighbor"), ("retmode", "json")]
        if call.limit and scored:
            params += [("datetype", "edat"), ("mindate", EARLIEST), ("maxdate", str(call.limit))]
        params += [("id", p) for p in pmids]
        resp = await call.eutils.eutil("elink.fcgi", params)
        links = _elink(resp.json(), link_type)
        if scored:
            shown = {p: [x for x in links.get(p, []) if x["id"] != p][:max_results] for p in pmids}
            raw = await _summaries(call, sorted({x["id"] for xs in shown.values() for x in xs}))
            for p in pmids:
                related, dropped = [], 0
                for x in shown[p]:
                    if not _allowed(call, raw.get(x["id"])):
                        dropped += 1
                        continue
                    if x["id"] in raw:
                        related.append(parse.summary(raw[x["id"]], limited=call.limit is not None)
                                       | {"score": x["score"]})
                entry: dict[str, Any] = {"pmid": p, "related": related}
                if dropped:
                    entry["withheld"] = f"{dropped} related article(s) entered PubMed after the date limit."
                results.append(entry)
        else:
            prefix = "PMC" if link_type == "pubmed_pmc" else ""
            results = [{"pmid": p, "links": [prefix + x["id"] for x in links.get(p, [])][:max_results]}
                       for p in pmids]
    result: dict[str, Any] = {"link_type": link_type, "results": results}
    if withheld:
        result["withheld"] = withheld
    return _with_limit(call, result)


def _elink(payload: dict[str, Any], linkname: str) -> dict[str, list[dict[str, Any]]]:
    """PMID -> its links, each {"id", "score"} (score only from neighbor_score)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for linkset in payload.get("linksets") or []:
        ids = [str(i) for i in linkset.get("ids") or []]
        if not ids:
            continue
        links: list[dict[str, Any]] = []
        for db in linkset.get("linksetdbs") or []:
            if db.get("linkname") != linkname:
                continue
            for link in db.get("links") or []:
                links.append({"id": str(link["id"]), "score": link.get("score")} if isinstance(link, dict)
                             else {"id": str(link), "score": None})
        out[ids[0]] = links
    if "ERROR" in payload:
        raise ToolFailure(f"PubMed could not find links: {payload['ERROR']}")
    return out


async def convert_article_ids(call: Call, ids: list[str], id_type: str = "pmid") -> dict[str, Any]:
    if id_type not in ("pmid", "pmcid", "doi"):
        raise ToolFailure("id_type must be pmid, pmcid or doi.")
    wanted = [str(i).strip() for i in ids or [] if str(i).strip()]
    if not wanted:
        raise ToolFailure("Give at least one ID.")
    if len(wanted) > MAX_IDS:
        raise ToolFailure(f"At most {MAX_IDS} IDs per call; {len(wanted)} given.")
    if id_type == "pmid":
        wanted = _pmids(wanted, "ids")
    elif id_type == "pmcid":
        wanted = ["PMC" + _pmc_number(i) for i in wanted]
    resp = await call.eutils.request(IDCONV, {"ids": ",".join(wanted), "idtype": id_type, "format": "json"})
    payload = resp.json()
    if payload.get("status") not in (None, "ok"):
        raise ToolFailure(f"The PMC ID Converter refused the request: {payload.get('message') or payload}")
    records: dict[str, dict[str, str]] = {}
    for r in payload.get("records") or []:
        asked = str(r.get("requested-id", ""))
        if r.get("status") == "error" and not r.get("pmid"):
            continue
        records[asked] = {k: str(r[k]) for k in ("pmid", "pmcid", "doi") if r.get(k)}
    # Articles outside PubMed Central: PubMed itself knows their PMID and DOI.
    for asked in wanted:
        if asked in records and records[asked].get("pmid"):
            continue
        if id_type == "pmid":
            records[asked] = {"pmid": asked}
        elif id_type == "doi":
            found = await call.eutils.eutil("esearch.fcgi", {"db": "pubmed", "term": f'"{asked}"[aid]',
                                                             "retmode": "json", "retmax": 2})
            idlist = (found.json().get("esearchresult") or {}).get("idlist") or []
            if len(idlist) == 1:
                records[asked] = {"pmid": str(idlist[0]), "doi": asked}
    pmids = sorted({r["pmid"] for r in records.values() if r.get("pmid")})
    raw = await _summaries(call, pmids) if (call.limit or any(len(r) < 3 for r in records.values())) else {}
    out, not_found, withheld = [], [], []
    for asked in wanted:
        record = records.get(asked)
        if not record or (id_type == "pmid" and record.get("pmid") not in raw and len(record) == 1):
            not_found.append(asked)
            continue
        summary = raw.get(record.get("pmid", ""))
        if call.limit and not _allowed(call, summary):
            withheld.append(_withheld(asked, call.limit))
            continue
        if summary:
            short = parse.summary(summary, limited=True)
            record = {"pmid": short["pmid"], **{k: short[k] for k in ("pmcid", "doi") if short.get(k)}} | record
        out.append({"requested_id": asked, **record})
    result: dict[str, Any] = {"records": out}
    if not_found:
        result["not_found"] = not_found
    if withheld:
        result["withheld"] = withheld
    return _with_limit(call, result)


_BAR = re.compile(r"[|\r\n]")


async def lookup_article_by_citation(call: Call, citations: list[dict[str, Any]]) -> dict[str, Any]:
    if not citations:
        raise ToolFailure("Give at least one citation.")
    if len(citations) > MAX_IDS:
        raise ToolFailure(f"At most {MAX_IDS} citations per call; {len(citations)} given.")
    lines, keys = [], []
    for i, c in enumerate(citations, 1):
        key = _BAR.sub(" ", str(c.get("key") or f"citation{i}"))
        keys.append(key)
        fields = [_BAR.sub(" ", str(c.get(f) or "")).strip()
                  for f in ("journal", "year", "volume", "first_page", "author")]
        lines.append("|".join(fields + [key]) + "|")
    resp = await call.eutils.eutil("ecitmatch.cgi", {"db": "pubmed", "retmode": "xml", "bdata": "\r".join(lines)})
    matched = parse.ecitmatch(resp.text)
    pmids = sorted({v for v in matched.values() if v.isdigit()})
    raw = await _summaries(call, pmids)
    out = []
    for key in keys:
        value = matched.get(key, "NOT_FOUND")
        if not value.isdigit():
            status = "ambiguous" if value.upper().startswith("AMBIGUOUS") else "not_found"
            out.append({"key": key, "status": status, "detail": value})
        elif not _allowed(call, raw.get(value)):
            out.append({"key": key, "status": "withheld",
                        "detail": f"the match entered PubMed after this session's date limit ({call.limit})"})
        else:
            short = parse.summary(raw[value], limited=call.limit is not None) if value in raw else {"pmid": value}
            out.append({"key": key, "status": "found", "article": short})
    return _with_limit(call, {"results": out})


async def get_full_text_article(call: Call, pmc_ids: list[str]) -> dict[str, Any]:
    numbers = []
    for v in pmc_ids or []:
        n = _pmc_number(v)
        if n not in numbers:
            numbers.append(n)
    if not numbers:
        raise ToolFailure("Give at least one PMC ID.")
    if len(numbers) > MAX_FULL_TEXTS:
        raise ToolFailure(f"At most {MAX_FULL_TEXTS} full texts per call; {len(numbers)} given.")
    withheld: list[dict[str, str]] = []
    unknown: list[str] = []
    if call.limit:
        # Checked before anything is fetched: a later article's text is never
        # requested, so it is in no record or cache.
        numbers, withheld, unknown = await _pmc_within(call, numbers)
    articles: list[dict[str, Any]] = []
    if numbers:
        resp = await call.eutils.eutil("efetch.fcgi", {"db": "pmc", "id": ",".join(numbers)})
        try:
            articles = parse.pmc_articles(resp.text, max_chars=FULL_TEXT_CHARS)
        except parse.ParseError as exc:
            raise ToolFailure(str(exc)) from exc
    got = {a.get("pmcid", "").upper() for a in articles}
    result: dict[str, Any] = {"articles": articles}
    missing = unknown + [f"PMC{n}" for n in numbers if f"PMC{n}" not in got]
    if missing:
        result["not_found"] = missing
    if withheld:
        result["withheld"] = withheld
    return _with_limit(call, result)


async def _pmc_within(call: Call, numbers: list[str]) -> tuple[list[str], list[dict[str, str]], list[str]]:
    """The PMC articles that entered PubMed by the limit (an article without a
    PubMed record: its earliest PMC date stands in), those withheld, and those
    PMC does not know."""
    resp = await call.eutils.eutil("esummary.fcgi", {"db": "pmc", "id": ",".join(numbers), "retmode": "json"})
    pmc = parse.esummary_records(resp.json())
    pmid_of = {n: next((str(a.get("value")) for a in pmc[n].get("articleids") or []
                        if isinstance(a, dict) and a.get("idtype") == "pmid" and str(a.get("value", "")).isdigit()),
                       "") for n in numbers if n in pmc}
    raw = await _summaries(call, sorted({p for p in pmid_of.values() if p}))
    kept, withheld, unknown = [], [], []
    for n in numbers:
        if n not in pmc:
            unknown.append(f"PMC{n}")
        elif pmid_of[n]:
            (kept if _allowed(call, raw.get(pmid_of[n])) else withheld).append(n)
        else:
            dates = [pmc[n].get(k, "") for k in ("epubdate", "printpubdate", "pubdate")]
            (kept if call.limit.allows(parse.earliest(dates)) else withheld).append(n)
    return kept, [_withheld(f"PMC{n}", call.limit) for n in withheld], unknown


async def lookup_mesh(call: Call, term: str, max_results: int = 10) -> dict[str, Any]:
    term = (term or "").strip()
    if not term:
        raise ToolFailure("The term is empty.")
    max_results = max(1, min(int(max_results), 50))
    found = (await call.eutils.eutil("esearch.fcgi", {"db": "mesh", "term": term, "retmax": max_results,
                                                       "retmode": "json"})).json().get("esearchresult") or {}
    ids = [str(i) for i in found.get("idlist") or []]
    headings, withheld = [], 0
    if ids:
        payload = (await call.eutils.eutil("esummary.fcgi", {"db": "mesh", "id": ",".join(ids),
                                                              "retmode": "json"})).json()
        raw = parse.esummary_records(payload)
        for uid in ids:
            if uid not in raw:
                continue
            record = parse.mesh_record(raw[uid])
            year = str(record.get("year_introduced", ""))
            if call.limit and year.isdigit() and int(year) > call.limit.latest.year:
                withheld += 1
                continue
            headings.append(record)
    result: dict[str, Any] = {"headings": headings, "query_translation": found.get("querytranslation", "")}
    if withheld:
        result["withheld"] = f"{withheld} heading(s) introduced after this session's date limit."
    return _with_limit(call, result)


async def guarded(coro) -> dict[str, Any]:
    """Run a tool, turning NCBI's failures into `ToolFailure`."""
    try:
        return await coro
    except EUtilsError as exc:
        raise ToolFailure(str(exc)) from exc
    except parse.ParseError as exc:
        raise ToolFailure(str(exc)) from exc
