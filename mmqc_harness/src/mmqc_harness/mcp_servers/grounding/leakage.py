"""The leakage check and blocked domains: controls the caller sets, none by
default (decision G3, Thomas, 2026-12-18: "optional, configurable and
explicit").

**Excluded works** (G8) are named by title and DOI, never by authors. A
source or quote is one of them when:

- its URL, title or quote contains the work's DOI (case ignored; a `doi.org`
  link, or a URL such as bioRxiv's that carries the full DOI);
- its URL has the DOI's suffix as a path segment, alone or followed by a
  version and file extensions (bioRxiv's `.../2026.02.25.707901.full.pdf`),
  when the suffix is distinctive (`s41564-023-01469-w`; not `745133`);
- its title covers the work's title: at least `TITLE_COVERAGE` of the work
  title's words, for a title of at least `MIN_TITLE_WORDS` words (a page
  title often adds the site's name: "... | bioRxiv");
- its quote contains the work's whole title.

What happens on a match, `withhold` or `flag`, is the caller's to say; there
is no default.

**Blocked domains** are sent to the search, and the returned sources are
checked again: a host equal to a blocked domain or under it is blocked.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import unquote, urlsplit

#: Preprint servers and review sites a caller may pass as blocked domains.
#: Never applied unless passed.
PREPRINT_AND_REVIEW_DOMAINS: tuple[str, ...] = (
    "biorxiv.org", "medrxiv.org", "arxiv.org", "researchsquare.com", "preprints.org", "ssrn.com",
    "reviewcommons.org", "sciety.org", "pubpeer.com", "prereview.org",
)

#: Share of the work title's words a source title must contain.
TITLE_COVERAGE = 0.85
#: Shorter titles are matched only when contained whole.
MIN_TITLE_WORDS = 5
#: A DOI suffix is looked for alone in a URL only when at least this long.
MIN_SUFFIX = 8

OnExcluded = Literal["withhold", "flag"]
ON_EXCLUDED = ("withhold", "flag")


@dataclass(frozen=True)
class ExcludedWork:
    title: str | None = None
    doi: str | None = None

    @classmethod
    def parse(cls, value: Any) -> ExcludedWork:
        if not isinstance(value, dict) or set(value) - {"title", "doi"}:
            raise ValueError(f"an excluded work is {{'title': ..., 'doi': ...}}; got {value!r}")
        title = (value.get("title") or "").strip() or None
        doi = _doi(value.get("doi"))
        if not (title or doi):
            raise ValueError("an excluded work needs a title or a DOI")
        return cls(title=title, doi=doi)

    def label(self) -> str:
        return self.doi or self.title or ""

    def record(self) -> dict[str, str]:
        return {k: v for k, v in (("title", self.title), ("doi", self.doi)) if v}


def _doi(value: Any) -> str | None:
    if not value:
        return None
    s = str(value).strip().lower()
    s = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", s).removeprefix("doi:").strip()
    if not re.match(r"^10\.\d{4,9}/\S+$", s):
        raise ValueError(f"{value!r} is not a DOI (10.<registrant>/<suffix>)")
    return s


def words(text: str) -> list[str]:
    """Lowercase words, accents and punctuation removed."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.findall(r"[a-z0-9]+", text)


def _title_in_title(work: list[str], page: str) -> bool:
    if len(work) < MIN_TITLE_WORDS:
        return " ".join(work) in " ".join(words(page))
    have = set(words(page))
    return sum(w in have for w in work) / len(work) >= TITLE_COVERAGE


def _title_in_quote(work: list[str], quote: str) -> bool:
    return " ".join(work) in " ".join(words(quote))


def _doi_in(doi: str, text: str) -> bool:
    return doi in unquote(text).lower()


def _suffix_in_url(doi: str, url: str) -> bool:
    suffix = doi.split("/", 1)[1]
    if len(suffix) < MIN_SUFFIX or not re.search(r"\d", suffix):
        return False
    segment = re.compile(re.escape(suffix) + r"(v\d+)?(\.[a-z][a-z-]*)*")
    return any(segment.fullmatch(s.lower()) for s in unquote(urlsplit(url).path).split("/") if s)


def find_excluded(works: Iterable[ExcludedWork], sources: list[dict[str, Any]],
                  quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every excluded work among the sources (url, title) and the quotes
    (url, quote), each match once."""
    found: list[dict[str, Any]] = []
    seen: set[tuple] = set()

    def add(work: ExcludedWork, by: str, where: str, url: str | None) -> None:
        key = (work.label(), by, where, url)
        if key not in seen:
            seen.add(key)
            found.append({"work": work.label(), "by": by, "found_in": where, "url": url})

    for work in works:
        title = words(work.title) if work.title else []
        for s in sources:
            url, page_title = s.get("url") or "", s.get("title") or ""
            if work.doi and (_doi_in(work.doi, url) or _suffix_in_url(work.doi, url)):
                add(work, "doi", "source url", url)
            if work.doi and _doi_in(work.doi, page_title):
                add(work, "doi", "source title", url)
            if title and page_title and _title_in_title(title, page_title):
                add(work, "title", "source title", url)
        for q in quotes:
            text = q.get("quote") or ""
            if work.doi and _doi_in(work.doi, text):
                add(work, "doi", "quote", q.get("url"))
            if title and _title_in_quote(title, text):
                add(work, "title", "quote", q.get("url"))
    return found


def domain(value: str) -> str:
    """A blocked domain as the search takes it: no scheme, lowercase."""
    s = value.strip().lower()
    s = re.sub(r"^https?://", "", s).rstrip("/")
    if not s or " " in s or "." not in s.split("/")[0]:
        raise ValueError(f"{value!r} is not a domain")
    return s


def is_blocked(url: str, blocked: Iterable[str]) -> bool:
    parts = urlsplit(url if "://" in url else f"https://{url}")
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path or "/"
    for b in blocked:
        b_host, _, b_path = b.partition("/")
        b_host = b_host.removeprefix("www.")
        on_host = host == b_host or host.endswith("." + b_host)
        if on_host and (not b_path or path.lstrip("/").startswith(b_path)):
            return True
    return False
