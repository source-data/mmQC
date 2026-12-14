"""Reference-list helpers."""

from __future__ import annotations

import html
import unicodedata
import xml.etree.ElementTree as ET

_TEI = {"t": "http://www.tei-c.org/ns/1.0"}

# Port of VerifiCite's src/references.py normalize() at f55698d.
_TRANSLATE = str.maketrans(
    {
        **dict.fromkeys("‐‑‒–—―−﹘﹣－", "-"),
        **dict.fromkeys("’‘‚‛´`ʼʹ′＇", "'"),
        **dict.fromkeys("“”„‟«»″", '"'),
        "­": None,  # soft hyphen
    }
)


def normalize_reference(text: str) -> str:
    """One spelling for dashes, quotes, ligatures and whitespace."""
    # Entities first, and quotes before NFKC (which turns ´ into space + accent).
    text = html.unescape(text or "").translate(_TRANSLATE)
    return " ".join(unicodedata.normalize("NFKC", text).split())


def tei_raw_references(tei: str | bytes) -> list[str]:
    """The printed reference list in a GROBID TEI, normalised, in order.

    One string per ``biblStruct`` of the back matter's ``listBibl``: the text of its
    ``note[@type="raw_reference"]``, which GROBID writes with ``includeRawCitations=1``.
    An entry without that note is skipped. The TEI is expected from our own GROBID
    server; ElementTree resolves no external entities.
    """
    root = ET.fromstring(tei)
    notes = (
        bibl.find("t:note[@type='raw_reference']", _TEI)
        for bibl in root.iterfind(".//t:back//t:listBibl/t:biblStruct", _TEI)
    )
    return [normalize_reference("".join(n.itertext())) for n in notes if n is not None]
