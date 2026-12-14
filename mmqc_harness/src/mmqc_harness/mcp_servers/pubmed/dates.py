"""Dates, and the date limit a session's PubMed calls are held to.

A session reviewing a manuscript posted on a given day must not see work
published after it. The limit is held on the date a record entered PubMed
(EDAT), which is always a full date: by publication date, an article dated by
its year alone counts as published on 1 January, so one published in December
of the limit's year came back (dagskill's date check, 2026-12-01). The cost:
an older article whose record was added to PubMed late is left out too.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_DATE = re.compile(r"^\s*(\d{4})(?:[/.-](\d{1,2})(?:[/.-](\d{1,2}))?)?")
#: The earliest date a search can name: before any PubMed record.
EARLIEST = "1800/01/01"


def parse_date(text: str | None) -> date | None:
    """The first date in `text` (YYYY, YYYY/MM or YYYY/MM/DD, with `/`, `-` or
    `.`), a partial date taken at its first day; None if there is none or it is
    not a real date. A trailing time ("2017/10/12 06:00") is ignored."""
    if not text:
        return None
    m = _DATE.match(str(text))
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2] or 1), int(m[3] or 1))
    except ValueError:
        return None


def parse_full_date(text: str | None) -> date | None:
    """`parse_date`, but only for a full date (year, month and day)."""
    m = _DATE.match(str(text or ""))
    return parse_date(text) if m and m[3] else None


def pubmed_date(d: date) -> str:
    """`d` as E-utilities write it: YYYY/MM/DD."""
    return f"{d.year:04d}/{d.month:02d}/{d.day:02d}"


@dataclass(frozen=True)
class DateLimit:
    """The latest date a record may have entered PubMed, inclusive."""

    latest: date

    @classmethod
    def parse(cls, text: str) -> DateLimit:
        d = parse_full_date(text)
        if d is None:
            raise ValueError(f"a date limit must be a full date, YYYY/MM/DD: {text!r}")
        return cls(d)

    def __str__(self) -> str:
        return pubmed_date(self.latest)

    def term(self) -> str:
        """The clause a search is held to, ANDed with the model's query."""
        return f'("{EARLIEST}"[edat] : "{self}"[edat])'

    def allows(self, entry_date: date | None) -> bool:
        """Whether a record that entered PubMed on `entry_date` may be shown.
        A record without an entry date is withheld: it cannot be checked."""
        return entry_date is not None and entry_date <= self.latest

    def note(self) -> str:
        return (f"Limited to records that entered PubMed on or before {self}; anything later is left out of "
                "this session.")


def earlier(a: DateLimit | None, b: DateLimit | None) -> DateLimit | None:
    """The stricter of two limits; None only if both are."""
    if a is None or b is None:
        return a or b
    return a if a.latest <= b.latest else b
