"""What `ask_web` returns: the server's output schema.

As for the PubMed server, the result is validated against `AskResult`, written
out once without the fields left at their defaults, and that same JSON is both
the text the model reads and the structured content.

The answer comes in segments, one per sentence (a list item or heading is
one too): each with the citations behind it (URL, title, and the quoted page
text), or `cited: false` when no source is behind the whole sentence. The
API cuts its answer at each cited phrase; the backend joins the pieces back
into sentences (Thomas, 2026-12-18), and the record keeps the pieces. Quotes are passed on as the backend gives them (Anthropic's
are its index's markdown, up to 150 characters); whether to clean them is
decided at gate 2A.

Bump `SCHEMA_VERSION` with any change a reader of the results would notice.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(_Model):
    url: str
    title: str | None = None
    quote: str = Field(description="The page text the segment rests on, as the search index gives it.")


class Segment(_Model):
    text: str
    cited: bool = Field(description="Whether a source is cited anywhere in this sentence.")
    citations: list[Citation] = []


class Source(_Model):
    url: str
    title: str | None = None
    page_age: str | None = Field(None, description="The page's age or date, as the search gives it, when it does.")


class Match(_Model):
    """A source or quote that is one of the session's excluded works."""

    work: str = Field(description="The excluded work: its DOI, or its title when it has none.")
    by: Literal["doi", "title"]
    found_in: Literal["source url", "source title", "quote"]
    url: str | None = None


class AskResult(_Model):
    question: str
    segments: list[Segment] = Field(description="The answer, in segments; empty when it was withheld.")
    sources: list[Source] = Field(description="Every search result the answer was written from.")
    queries: list[str] = []
    withheld: str | None = Field(None, description="Why the answer was withheld, when it was.")
    excluded_works_found: list[Match] = Field(
        [], description="Excluded works among the sources or quotes, when the session flags rather than withholds.")
    calls_left: int | None = Field(None, description="Questions this session may still ask.")
    backend: str
    model: str
    tool: str
