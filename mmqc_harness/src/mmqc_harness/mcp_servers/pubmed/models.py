"""What each tool returns: the server's output schemas (Thomas, 2026-12-14).

Every tool declares one of the `*Result` models below. The MCP SDK publishes
it as the tool's `outputSchema`; the server validates every result against
it, so a parser change that alters a result fails instead of reaching a
model. The validated result is written out once, without the fields left at
their defaults (no nulls, no empty lists), and that same JSON is both the
text the model reads and the structured content (Thomas, 2026-12-14: "make
both copies identical"). The list a result is about (`articles`, `results`,
`records`, `headings`) has no default, so an empty answer still says so.

Shared pieces have one name and one form in every tool: an `Author` always
has a `name` ("Christopher MA"); a `Journal` is always an object; dates are
YYYY/MM/DD (or YYYY/MM, YYYY, or PubMed's own text when it gives a season
such as "2019 Jul-Aug"); `entry_date` is when the record entered PubMed, the
date a session's limit is held to.

Bump `SCHEMA_VERSION` with any change a reader of the results would notice.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Author(_Model):
    name: str = Field(description="Last name and initials, or a group's name, e.g. 'Christopher MA'.")
    last_name: str | None = None
    fore_name: str | None = None
    initials: str | None = None
    collective_name: str | None = None
    orcid: str | None = None
    affiliations: list[str] = []
    equal_contribution: bool | None = None


class Journal(_Model):
    title: str | None = None
    iso_abbreviation: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None


class Withheld(_Model):
    id: str
    reason: str


class ShortRecord(_Model):
    """What a search, a related-article list or a citation match shows of an article."""

    pmid: str
    title: str | None = None
    authors: list[Author] = Field([], description="The first ten; author_count gives how many there are.")
    author_count: int | None = None
    journal: Journal | None = None
    publication_date: str | None = None
    entry_date: str | None = None
    doi: str | None = None
    pmcid: str | None = None
    publication_types: list[str] = []


class RelatedRecord(ShortRecord):
    score: int | None = Field(None, description="PubMed's similarity score; higher is closer.")


class MeshTerm(_Model):
    descriptor: str
    qualifiers: list[str] = []
    major: bool | None = None


class CommentCorrection(_Model):
    type: str
    citation: str | None = None
    pmid: str | None = None


class Article(_Model):
    """A full PubMed record."""

    pmid: str
    title: str | None = None
    book_title: str | None = None
    authors: list[Author] = []
    journal: Journal | None = None
    publication_date: str | None = None
    electronic_date: str | None = None
    entry_date: str | None = None
    publication_types: list[str] = []
    is_preprint: bool | None = None
    doi: str | None = None
    pmcid: str | None = None
    abstract: str | None = None
    keywords: list[str] = []
    mesh_terms: list[MeshTerm] = []
    language: list[str] = []
    comments_corrections: list[CommentCorrection] = Field(
        [], description="Comments, errata, retractions; left out under a date limit.")


class SearchResult(_Model):
    count: int = Field(description="Every record the query matches, not only this page.")
    retstart: int
    returned: int
    articles: list[ShortRecord]
    query_translation: str | None = None
    warnings: list[str] = []
    withheld: str | None = None
    date_limit: str | None = None


class MetadataResult(_Model):
    articles: list[Article]
    not_found: list[str] = []
    withheld: list[Withheld] = []
    left_out_under_the_limit: list[str] = []
    date_limit: str | None = None


class RelatedSet(_Model):
    pmid: str
    related: list[RelatedRecord] = Field([], description="pubmed_pubmed: similar articles, closest first.")
    links: list[str] = Field([], description="Other link types: the linked IDs.")
    withheld: str | None = None


class RelatedResult(_Model):
    link_type: str
    results: list[RelatedSet]
    withheld: list[Withheld] = []
    date_limit: str | None = None


class IdRecord(_Model):
    requested_id: str
    pmid: str | None = None
    pmcid: str | None = None
    doi: str | None = None


class ConvertResult(_Model):
    records: list[IdRecord]
    not_found: list[str] = []
    withheld: list[Withheld] = []
    date_limit: str | None = None


class CitationMatch(_Model):
    key: str
    status: Literal["found", "not_found", "ambiguous", "withheld"]
    detail: str | None = None
    article: ShortRecord | None = None


class CitationResult(_Model):
    results: list[CitationMatch]
    date_limit: str | None = None


class License(_Model):
    type: str | None = None
    url: str | None = None
    statement: str | None = None


class Section(_Model):
    title: str = Field(description="The section's title path, e.g. 'Results > LSD1 is required'.")
    text: str


class Figure(_Model):
    label: str | None = None
    caption: str


class FullText(_Model):
    pmcid: str | None = None
    pmid: str | None = None
    doi: str | None = None
    title: str | None = None
    journal: str | None = None
    publication_dates: list[str] = []
    license: License | None = None
    available: bool
    reason: str | None = None
    abstract: str | None = None
    sections: list[Section] = []
    figures: list[Figure] = []
    truncated: str | None = None


class FullTextResult(_Model):
    articles: list[FullText]
    not_found: list[str] = []
    withheld: list[Withheld] = []
    date_limit: str | None = None


class MeshHeading(_Model):
    heading: str | None = None
    mesh_id: str | None = None
    scope_note: str | None = None
    entry_terms: list[str] = []
    tree_numbers: list[str] = []
    year_introduced: str | None = None
    subheadings: list[str] = []


class MeshResult(_Model):
    headings: list[MeshHeading]
    query_translation: str | None = None
    withheld: str | None = None
    date_limit: str | None = None
