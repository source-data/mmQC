"""What NCBI returns, as the records the tools hand to the model.

The article record (`article`) keeps the fields of Thomas's
`agent_ref/lib/pubmed` parser (authors with affiliations, ORCID and equal
contribution, publication types, the preprint flag, both journal names), with
its bugs fixed: the publication date is the journal issue's (never
`DateRevised`, the record's last modification), every section of a structured
abstract is kept, a record without a date does not stop the process, and the
date the record entered PubMed (`entry_date`), which the date limit is held
to, is read.

Under a date limit, the fields that record later events on an article are left
out (`LATER_EVENTS`): its comments and corrections (a retraction, an erratum,
a comment published since) and the publication types added with them.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

from .dates import parse_date

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
#: Publication types a record gains after the event: shown only without a limit.
LATER_EVENT_TYPES = {"retracted publication", "corrected and republished article"}
#: What is left out of an article record under a date limit.
LATER_EVENTS = ("comments_corrections", "publication types added by a later retraction or correction")
_XLINK = "{http://www.w3.org/1999/xlink}href"


class ParseError(ValueError):
    """NCBI's answer was not what was expected."""


def xml_root(text: str) -> ET.Element:
    try:
        return ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise ParseError(f"NCBI's answer was not the XML expected: {text[:200]!r}") from exc


def text_of(el: ET.Element | None) -> str:
    """All text inside `el`, inline markup (italics, sub/superscripts) joined
    without spaces, whitespace collapsed."""
    if el is None:
        return ""
    return " ".join("".join(el.itertext()).split())


def _date_parts(el: ET.Element | None) -> str:
    """A PubMed date element as YYYY/MM/DD, YYYY/MM or YYYY; `MedlineDate`
    ("2019 Jul-Aug") as written."""
    if el is None:
        return ""
    year = (el.findtext("Year") or "").strip()
    if not year:
        return (el.findtext("MedlineDate") or "").strip()
    month = (el.findtext("Month") or "").strip()
    if month and not month.isdigit():
        month = str(_MONTHS.get(month[:3].lower(), "")) if month[:3].lower() in _MONTHS else ""
    day = (el.findtext("Day") or "").strip()
    parts = [year] + ([f"{int(month):02d}"] if month else []) + ([f"{int(day):02d}"] if month and day.isdigit() else [])
    return "/".join(parts)


def _entry_date(history: ET.Element | None) -> str:
    """When the record entered PubMed (`entrez`, else `pubmed`), YYYY/MM/DD."""
    if history is None:
        return ""
    for status in ("entrez", "pubmed"):
        el = history.find(f"PubMedPubDate[@PubStatus='{status}']")
        if el is not None:
            return _date_parts(el)
    return ""


def _abstract(abstract: ET.Element | None) -> str:
    if abstract is None:
        return ""
    parts = []
    for section in abstract.findall("AbstractText"):
        body = text_of(section)
        label = section.get("Label")
        parts.append(f"{label}: {body}" if label and body else body)
    return "\n\n".join(p for p in parts if p)


def _authors(article: ET.Element) -> list[dict[str, Any]]:
    authors = []
    for au in article.findall("AuthorList/Author"):
        record: dict[str, Any] = {}
        if au.findtext("CollectiveName"):
            record["collective_name"] = text_of(au.find("CollectiveName"))
        for key, tag in (("last_name", "LastName"), ("fore_name", "ForeName"), ("initials", "Initials")):
            value = (au.findtext(tag) or "").strip()
            if value:
                record[key] = value
        for ident in au.findall("Identifier"):
            if (ident.get("Source") or "").upper() == "ORCID" and ident.text:
                record["orcid"] = ident.text.strip().removeprefix("https://orcid.org/").removeprefix("http://orcid.org/")
        affiliations = [text_of(a) for a in au.findall("AffiliationInfo/Affiliation")]
        if affiliations:
            record["affiliations"] = affiliations
        if au.get("EqualContrib") == "Y":
            record["equal_contribution"] = True
        name = record.get("collective_name") or " ".join(
            x for x in (record.get("last_name"), record.get("initials") or record.get("fore_name")) if x)
        authors.append({"name": name, **record})
    return authors


def _article_ids(container: ET.Element | None) -> dict[str, str]:
    """The article's own IDs (direct children only: a reference list nests its
    own `ArticleIdList`s)."""
    ids: dict[str, str] = {}
    if container is not None:
        for el in container.findall("ArticleIdList/ArticleId"):
            kind, value = el.get("IdType"), (el.text or "").strip()
            if kind and value and kind not in ids:
                ids[kind] = value
    return ids


def article(el: ET.Element, *, limited: bool) -> dict[str, Any]:
    """One `PubmedArticle` (or `PubmedBookArticle`) as a record."""
    if el.tag == "PubmedBookArticle":
        return _book(el)
    citation = el.find("MedlineCitation")
    art = citation.find("Article") if citation is not None else None
    if citation is None or art is None:
        raise ParseError("a PubmedArticle without MedlineCitation/Article")
    data = el.find("PubmedData")
    ids = _article_ids(data)
    types = [text_of(t) for t in art.findall("PublicationTypeList/PublicationType")]
    if limited:
        types = [t for t in types if t.lower() not in LATER_EVENT_TYPES]
    journal = art.find("Journal")
    issue = journal.find("JournalIssue") if journal is not None else None
    record: dict[str, Any] = {
        "pmid": (citation.findtext("PMID") or "").strip(),
        "title": text_of(art.find("ArticleTitle")) or text_of(art.find("VernacularTitle")),
        "authors": _authors(art),
        "journal": {k: v for k, v in {
            "title": text_of(journal.find("Title")) if journal is not None else "",
            "iso_abbreviation": (journal.findtext("ISOAbbreviation") or "").strip() if journal is not None else "",
            "volume": (issue.findtext("Volume") or "").strip() if issue is not None else "",
            "issue": (issue.findtext("Issue") or "").strip() if issue is not None else "",
            "pages": (art.findtext("Pagination/MedlinePgn") or "").strip(),
        }.items() if v},
        "publication_date": _date_parts(issue.find("PubDate")) if issue is not None else "",
        "electronic_date": _date_parts(art.find("ArticleDate")),
        "entry_date": _entry_date(data.find("History") if data is not None else None),
        "publication_types": types,
        # Only when true: the record stays short.
        "is_preprint": True if any(t.lower() == "preprint" for t in types) else "",
        "doi": ids.get("doi", "") or _elocation_doi(art),
        "pmcid": ids.get("pmc", ""),
        "abstract": _abstract(art.find("Abstract")),
        "keywords": [text_of(k) for k in citation.findall("KeywordList/Keyword")],
        "mesh_terms": [_mesh_heading(h) for h in citation.findall("MeshHeadingList/MeshHeading")],
        "language": [(x.text or "").strip() for x in art.findall("Language")],
    }
    if not limited:
        record["comments_corrections"] = [
            {"type": c.get("RefType", ""), "citation": text_of(c.find("RefSource")),
             **({"pmid": c.findtext("PMID").strip()} if c.findtext("PMID") else {})}
            for c in citation.findall("CommentsCorrectionsList/CommentsCorrections")]
    return {k: v for k, v in record.items() if v not in ("", [], {})} | {"pmid": record["pmid"]}


def _elocation_doi(art: ET.Element) -> str:
    for el in art.findall("ELocationID"):
        if el.get("EIdType") == "doi" and el.text:
            return el.text.strip()
    return ""


def _mesh_heading(h: ET.Element) -> dict[str, Any]:
    descriptor = h.find("DescriptorName")
    qualifiers = h.findall("QualifierName")
    out: dict[str, Any] = {"descriptor": text_of(descriptor)}
    if qualifiers:
        out["qualifiers"] = [text_of(q) for q in qualifiers]
    if (descriptor is not None and descriptor.get("MajorTopicYN") == "Y") or any(
            q.get("MajorTopicYN") == "Y" for q in qualifiers):
        out["major"] = True
    return out


def _book(el: ET.Element) -> dict[str, Any]:
    doc = el.find("BookDocument")
    if doc is None:
        raise ParseError("a PubmedBookArticle without BookDocument")
    book = doc.find("Book")
    record = {
        "pmid": (doc.findtext("PMID") or "").strip(),
        "title": text_of(doc.find("ArticleTitle")) or text_of(book.find("BookTitle") if book is not None else None),
        "book_title": text_of(book.find("BookTitle")) if book is not None else "",
        "authors": _authors(doc),
        "publication_date": _date_parts(book.find("PubDate")) if book is not None else "",
        "entry_date": _entry_date(el.find("PubmedBookData/History")),
        "publication_types": [text_of(t) for t in doc.findall("PublicationType")],
        "abstract": _abstract(doc.find("Abstract")),
    }
    return {k: v for k, v in record.items() if v not in ("", [], {})} | {"pmid": record["pmid"]}


def efetch_articles(text: str, *, limited: bool) -> list[dict[str, Any]]:
    root = xml_root(text)
    return [article(el, limited=limited) for el in root if el.tag in ("PubmedArticle", "PubmedBookArticle")]


# --- ESummary ---------------------------------------------------------------

def summary_entry_date(summary: dict[str, Any]) -> str:
    """When a summarised record entered PubMed, YYYY/MM/DD."""
    history = {h.get("pubstatus"): h.get("date", "") for h in summary.get("history") or [] if isinstance(h, dict)}
    when = history.get("entrez") or history.get("pubmed") or ""
    return when.split(" ")[0]


_TEXT_DATE = re.compile(r"^(\d{4})(?: ([A-Za-z]{3})(?: (\d{1,2}))?)?$")


def text_date(text: str) -> str:
    """ESummary's "2017 Oct 9" as YYYY/MM/DD ("2017 Oct" as YYYY/MM); a season
    or a range ("2019 Jul-Aug") as written."""
    m = _TEXT_DATE.match((text or "").strip())
    if not m or (m[2] and m[2].lower() not in _MONTHS):
        return (text or "").strip()
    parts = [m[1]] + ([f"{_MONTHS[m[2].lower()]:02d}"] if m[2] else []) + ([f"{int(m[3]):02d}"] if m[3] else [])
    return "/".join(parts)


def summary(summary: dict[str, Any], *, limited: bool, max_authors: int = 10) -> dict[str, Any]:
    """A short record from ESummary: what a search or a related-article list
    shows of each article."""
    ids = {a.get("idtype"): a.get("value", "") for a in summary.get("articleids") or [] if isinstance(a, dict)}
    names = [a.get("name", "") for a in summary.get("authors") or [] if isinstance(a, dict) and a.get("name")]
    types = list(summary.get("pubtype") or [])
    if limited:
        types = [t for t in types if t.lower() not in LATER_EVENT_TYPES]
    journal = {k: v for k, v in {
        "title": summary.get("fulljournalname", ""), "iso_abbreviation": summary.get("source", ""),
        "volume": summary.get("volume", ""), "issue": summary.get("issue", ""), "pages": summary.get("pages", ""),
    }.items() if v}
    record = {
        "pmid": str(summary.get("uid", "")),
        "title": summary.get("title", ""),
        "authors": [{"name": n} for n in names[:max_authors]],
        "author_count": len(names) if len(names) > max_authors else "",
        "journal": journal,
        "publication_date": text_date(summary.get("pubdate", "")),
        "entry_date": summary_entry_date(summary),
        "doi": ids.get("doi", ""),
        "pmcid": ids.get("pmc", ""),
        "publication_types": types,
    }
    return {k: v for k, v in record.items() if v not in ("", [])} | {"pmid": record["pmid"]}


def esummary_records(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """uid -> raw summary, for the uids that came back without an error."""
    result = payload.get("result") or {}
    return {uid: result[uid] for uid in result.get("uids", [])
            if isinstance(result.get(uid), dict) and not result[uid].get("error")}


# --- ECitMatch --------------------------------------------------------------

def ecitmatch(text: str) -> dict[str, str]:
    """key -> what PubMed matched: a PMID, or NOT_FOUND / AMBIGUOUS (...)."""
    found = {}
    for line in text.splitlines():
        fields = line.strip().split("|")
        if len(fields) >= 7:
            found[fields[5]] = fields[6].strip()
    return found


# --- MeSH -------------------------------------------------------------------

def mesh_record(summary: dict[str, Any]) -> dict[str, Any]:
    terms = list(summary.get("ds_meshterms") or [])
    trees = sorted({link.get("treenum", "") for link in summary.get("ds_idxlinks") or []
                    if isinstance(link, dict) and link.get("treenum")})
    record = {
        "heading": terms[0] if terms else "",
        "mesh_id": summary.get("ds_meshui", ""),
        "scope_note": (summary.get("ds_scopenote") or "").strip(),
        "entry_terms": terms[1:],
        "tree_numbers": trees,
        "year_introduced": summary.get("ds_yearintroduced", ""),
        "subheadings": list(summary.get("ds_subheading") or []),
    }
    return {k: v for k, v in record.items() if v not in ("", [])}


# --- PubMed Central full text (JATS) ------------------------------------------

def _jats_date(el: ET.Element) -> str:
    year = (el.findtext("year") or "").strip()
    month = (el.findtext("month") or "").strip()
    day = (el.findtext("day") or "").strip()
    if not year:
        return ""
    parts = [year] + ([f"{int(month):02d}"] if month.isdigit() else [])
    if month.isdigit() and day.isdigit():
        parts.append(f"{int(day):02d}")
    return "/".join(parts)


def _sections(parent: ET.Element, prefix: str = "") -> list[dict[str, str]]:
    """Each section's own paragraphs, under its title path; nested sections
    after their parent."""
    out = []
    loose = [text_of(p) for p in parent if p.tag in ("p", "disp-quote", "list")]
    if loose:
        out.append({"title": prefix, "text": "\n\n".join(t for t in loose if t)})
    for sec in parent.findall("sec"):
        title = text_of(sec.find("title"))
        path = f"{prefix} > {title}" if prefix and title else (title or prefix)
        out.extend(_sections(sec, path))
    return out


def jats_article(el: ET.Element, *, max_chars: int) -> dict[str, Any]:
    """A PMC article: its identifiers, dates and licence, and, when PMC gives
    it (the open-access subset and author manuscripts), its text."""
    meta = el.find("front/article-meta")
    ids: dict[str, str] = {}
    for a in meta.findall("article-id") if meta is not None else []:
        kind, value = a.get("pub-id-type"), (a.text or "").strip()
        if kind and value and kind not in ids:
            ids[kind] = value
    pmcid = ids.get("pmcid") or ids.get("pmc", "")
    if pmcid and not pmcid.upper().startswith("PMC"):
        pmcid = f"PMC{pmcid}"
    license_el = meta.find("permissions/license") if meta is not None else None
    license_url = ""
    if license_el is not None:
        license_url = license_el.get(_XLINK, "") or next(
            (text_of(x) for x in license_el if x.tag.endswith("license_ref")), "")
    dates = sorted(d for d in (_jats_date(p) for p in (meta.findall("pub-date") if meta is not None else [])) if d)
    record: dict[str, Any] = {
        "pmcid": pmcid,
        "pmid": ids.get("pmid", ""),
        "doi": ids.get("doi", ""),
        "title": text_of(meta.find("title-group/article-title")) if meta is not None else "",
        "journal": text_of(el.find("front/journal-meta/journal-title-group/journal-title")),
        "publication_dates": dates,
        "license": {k: v for k, v in {
            "type": license_el.get("license-type", "") if license_el is not None else "",
            "url": license_url,
            "statement": text_of(meta.find("permissions/copyright-statement")) if meta is not None else "",
        }.items() if v},
    }
    body = el.find("body")
    if body is None:
        record["available"] = False
        record["reason"] = ("PubMed Central does not give this article's full text: it is not in the open-access "
                            "subset. Its abstract is available with get_article_metadata.")
        return {k: v for k, v in record.items() if v not in ("", [], {})}
    record["available"] = True
    record["abstract"] = "\n\n".join(text_of(a) for a in meta.findall("abstract") if a.get("abstract-type") is None) \
        if meta is not None else ""
    sections = _sections(body)
    captions = [{"label": text_of(f.find("label")), "caption": text_of(f.find("caption"))}
                for f in body.iter("fig")]
    sections, truncated = _cap(sections, max_chars)
    record["sections"] = sections
    record["figures"] = [c for c in captions if c["caption"]]
    if truncated:
        record["truncated"] = f"The text was cut at {max_chars} characters."
    return {k: v for k, v in record.items() if v not in ("", [], {})}


def _cap(sections: list[dict[str, str]], max_chars: int) -> tuple[list[dict[str, str]], bool]:
    kept, used = [], 0
    for s in sections:
        room = max_chars - used
        if room <= 0:
            return kept, True
        if len(s["text"]) > room:
            kept.append({"title": s["title"], "text": s["text"][:room] + " …"})
            return kept, True
        kept.append(s)
        used += len(s["text"])
    return kept, False


def pmc_articles(text: str, *, max_chars: int) -> list[dict[str, Any]]:
    root = xml_root(text)
    return [jats_article(a, max_chars=max_chars) for a in root.iter("article")]


def earliest(dates: list[str]) -> date | None:
    parsed = [d for d in (parse_date(x) for x in dates) if d]
    return min(parsed) if parsed else None
