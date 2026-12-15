"""Reference-list helpers."""

from __future__ import annotations

import hashlib
import html
import json
import os
import unicodedata
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime

_TEI = {"t": "http://www.tei-c.org/ns/1.0"}

GROBID_SERVICE = "processFulltextDocument"
# Sent and recorded exactly as written. No consolidation: GROBID calls no Crossref.
GROBID_PARAMS = {
    "includeRawCitations": "1",
    "consolidateHeader": "0",
    "consolidateCitations": "0",
}
GROBID_TIMEOUT = 300  # seconds per PDF, as VerifiCite allows
_MAX_TEI_BYTES = 50 * 1024 * 1024
_MAX_VERSION_BYTES = 64 * 1024
# GROBID is self-hosted: never go through a proxy, whatever HTTP(S)_PROXY says.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# Port of VerifiCite's src/references.py normalize() at f55698d.
_TRANSLATE = str.maketrans(
    {
        **dict.fromkeys("‐‑‒–—―−﹘﹣－", "-"),
        **dict.fromkeys("’‘‚‛´`ʼʹ′＇", "'"),
        **dict.fromkeys("“”„‟«»″", '"'),
        "­": None,  # soft hyphen
        # Zero-width characters, which NFKC keeps: space, non-joiner, joiner, word joiner, BOM.
        **dict.fromkeys("\u200b\u200c\u200d\u2060\ufeff", None),
    }
)


def normalize_reference(text: str) -> str:
    """One spelling for dashes, quotes, ligatures and whitespace.

    For comparison and lookup only: never display or store the output as the reference's text.
    """
    # Entities first, and quotes before NFKC (which turns ´ into space + accent).
    text = html.unescape(text or "").translate(_TRANSLATE)
    return " ".join(unicodedata.normalize("NFKC", text).split())


class _NoDTD(ET.TreeBuilder):
    """Refuses a DTD inside the parser, whatever the encoding or what precedes it."""

    def doctype(self, *args):
        raise ValueError("TEI with a DTD is not accepted")


def tei_raw_references(tei: str | bytes, *, merge_fragments: bool = False) -> list[str]:
    """The printed reference list in a GROBID TEI, normalised, in order.

    One string per ``biblStruct`` of the back matter's ``listBibl``: the text of its
    ``note[@type="raw_reference"]``, which GROBID writes with ``includeRawCitations=1``.
    An entry without that note is skipped. With ``merge_fragments``, an entry with no
    author and no date is taken for a piece of the entry before it, which GROBID split,
    and is joined to it. The TEI is expected from our own GROBID
    server; ElementTree resolves no external entities, and a DTD is refused so that
    entity expansion does not depend on the runtime's expat version.

    Raises:
        ValueError: if the TEI declares a DTD.
    """
    root = ET.fromstring(tei, ET.XMLParser(target=_NoDTD()))
    refs: list[list[str]] = []  # the pieces of each entry, joined once at the end
    for bibl in root.iterfind(".//t:back//t:listBibl/t:biblStruct", _TEI):
        note = bibl.find("t:note[@type='raw_reference']", _TEI)
        if note is None:
            continue
        text = "".join(note.itertext())
        # ponytail: no author and no date = a fragment; a real entry with neither
        # (some web pages, datasets) would be merged too. Judged on the 10 papers at M5.
        fragment = bibl.find(".//t:author", _TEI) is None and bibl.find(".//t:date", _TEI) is None
        if merge_fragments and refs and fragment:
            refs[-1].append(text)
        else:
            refs.append([text])
    return [normalize_reference(" ".join(parts)) for parts in refs]


def _multipart(fields: dict[str, str], name: str, filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()
    ]
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
        "Content-Type: application/pdf\r\n\r\n".encode()
        + data
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _grobid_url(url: str | None) -> str:
    url = (url or os.environ.get("GROBID_URL") or "http://localhost:8070").rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"GROBID URL must be http(s)://host[:port]: {url!r}")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("GROBID URL must carry no credentials, query or fragment")
    return url


def grobid_process_pdf(pdf: bytes, *, url: str | None = None, timeout: float = GROBID_TIMEOUT) -> tuple[bytes, dict]:
    """Send one PDF to GROBID; return its TEI and a record of how it was made.

    The server is ``url``, else ``$GROBID_URL``, else ``http://localhost:8070``.
    The PDF is sent to that server, so it must be our own: PDFs may be confidential.
    No proxy is used. ``timeout`` applies to each socket operation, not to the whole call.
    The record holds GROBID's version, the service, the parameters, the PDF's
    SHA-256 and the time, so a stored TEI says how it was made.

    Raises:
        ValueError: if the URL is not plain http(s) to a host.
        urllib.error.HTTPError: if GROBID answers with a 4xx or 5xx.
        RuntimeError: if GROBID answers another non-200 status, more than 50 MB,
            or a version that is not a JSON object.
    """
    url = _grobid_url(url)
    with _OPENER.open(f"{url}/api/version", timeout=10) as response:
        raw = response.read(_MAX_VERSION_BYTES + 1)
    version = json.loads(raw) if len(raw) <= _MAX_VERSION_BYTES else None
    if not isinstance(version, dict):
        raise RuntimeError("GROBID's /api/version answer is not a JSON object")
    body, content_type = _multipart(GROBID_PARAMS, "input", "input.pdf", pdf)
    request = urllib.request.Request(f"{url}/api/{GROBID_SERVICE}", data=body, headers={"Content-Type": content_type})
    with _OPENER.open(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"GROBID returned {response.status}")
        tei = response.read(_MAX_TEI_BYTES + 1)
    if len(tei) > _MAX_TEI_BYTES:
        raise RuntimeError("GROBID's answer exceeds 50 MB")
    record = {
        "grobid": version,  # {"version": ..., "revision": ...}
        "grobid_url": url,
        "service": GROBID_SERVICE,
        "parameters": dict(GROBID_PARAMS),
        "source_sha256": hashlib.sha256(pdf).hexdigest(),
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    return tei, record
