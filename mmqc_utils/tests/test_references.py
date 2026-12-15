import hashlib
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from mmqc_utils import GROBID_PARAMS, grobid_process_pdf, normalize_reference, tei_raw_references


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("pp 481–509", "pp 481-509"),
        ("“Title” O’Rourke", '"Title" O\'Rourke'),
        ("lit­erature", "literature"),
        ("Smith &amp; Jones", "Smith & Jones"),
        ("ﬁbroblast", "fibroblast"),
        ("Smith\u200bJ\ufeff (2020)", "SmithJ (2020)"),
        ("  Akira S,\n Maeda   K  ", "Akira S, Maeda K"),
    ],
)
def test_normalize_reference(raw: str, expected: str) -> None:
    assert normalize_reference(raw) == expected


FIXTURE = Path(__file__).parent / "fixtures" / "msb-02.listbibl.tei.xml"
"""msb-02 (10.1038/s44320-026-00243-4) through GROBID 0.8.2, from VerifiCite's
benchmark/output/msb-02/s44320-026-00243-4.grobid.tei.xml (sha256 8093f7cd...76c7),
cut down to TEI > text > back > div > listBibl."""


def test_tei_raw_references_on_recorded_grobid_output() -> None:
    refs = tei_raw_references(FIXTURE.read_bytes())
    assert len(refs) == 56  # GROBID splits one of the 55 printed entries in two
    assert refs[0] == ("American Cancer Society (2025) Cancer facts & figures 2025. American Cancer Society.")
    assert all(r == normalize_reference(r) for r in refs)


def test_tei_raw_references_merges_fragments_on_request() -> None:
    # msb-02: GROBID split Lee et al. 2016 after "Kras(G12D/+) ;"; the second piece
    # has no author and no date.
    raw = tei_raw_references(FIXTURE.read_bytes())
    merged = tei_raw_references(FIXTURE.read_bytes(), merge_fragments=True)
    assert (len(raw), len(merged)) == (56, 55)
    lee = next(r for r in merged if "Komar" in r)
    assert lee.startswith("Lee JW") and lee.endswith("Curr Protoc Pharmacol 73:14 39 11-14 39 20")


def test_tei_raw_references_reads_only_back_matter_entries_with_a_note() -> None:
    tei = """<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader><fileDesc><sourceDesc>
      <biblStruct><note type="raw_reference">the paper itself</note></biblStruct>
    </sourceDesc></fileDesc></teiHeader><text><back><div><listBibl>
      <biblStruct><analytic><title>no note</title></analytic></biblStruct>
      <biblStruct><note type="raw_reference">Smith J (2020) A <hi>title</hi> – x</note></biblStruct>
    </listBibl></div></back></text></TEI>"""
    assert tei_raw_references(tei) == ["Smith J (2020) A title - x"]


def test_tei_raw_references_rejects_a_dtd() -> None:
    tei = '<?xml version="1.0"?><!DOCTYPE TEI [<!ENTITY a "x">]><TEI xmlns="http://www.tei-c.org/ns/1.0"/>'
    with pytest.raises(ValueError, match="DTD"):
        tei_raw_references(tei)


@pytest.fixture
def fake_grobid():
    """A stdlib HTTP server standing in for GROBID; records what it was sent."""
    seen: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"version": "0.8.2", "revision": "test"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            seen["path"] = self.path
            seen["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            status = seen.get("status", 200)
            body = b"<TEI/>"
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


def test_grobid_process_pdf_sends_pinned_parameters_and_records_them(fake_grobid) -> None:
    url, seen = fake_grobid
    pdf = b"%PDF-1.4 fake"
    tei, record = grobid_process_pdf(pdf, url=url)

    assert tei == b"<TEI/>"
    assert seen["path"] == "/api/processFulltextDocument"
    assert pdf in seen["body"]
    for name, value in GROBID_PARAMS.items():
        assert f'name="{name}"\r\n\r\n{value}\r\n'.encode() in seen["body"]
    assert record["grobid"] == {"version": "0.8.2", "revision": "test"}
    assert record["parameters"] == GROBID_PARAMS
    assert record["source_sha256"] == hashlib.sha256(pdf).hexdigest()


def test_grobid_process_pdf_reads_url_from_env(fake_grobid, monkeypatch) -> None:
    url, _ = fake_grobid
    monkeypatch.setenv("GROBID_URL", url + "/")
    _, record = grobid_process_pdf(b"%PDF")
    assert record["grobid_url"] == url


def test_grobid_process_pdf_raises_on_server_error(fake_grobid) -> None:
    url, seen = fake_grobid
    seen["status"] = 500
    with pytest.raises(urllib.error.HTTPError):
        grobid_process_pdf(b"%PDF", url=url)


def test_grobid_process_pdf_raises_on_no_content(fake_grobid) -> None:
    url, seen = fake_grobid
    seen["status"] = 204
    with pytest.raises(RuntimeError, match="204"):
        grobid_process_pdf(b"%PDF", url=url)


@pytest.mark.parametrize(
    "tei",
    [
        "<!--" + "x" * 5000 + '--><!DOCTYPE TEI [<!ENTITY a "x">]><TEI xmlns="http://www.tei-c.org/ns/1.0"/>',
        '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE TEI [<!ENTITY a "x">]>'
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"/>'.encode("utf-16"),
    ],
    ids=["padded", "utf-16"],
)
def test_tei_raw_references_rejects_a_dtd_wherever_it_hides(tei) -> None:
    with pytest.raises(ValueError, match="DTD"):
        tei_raw_references(tei)


def test_grobid_process_pdf_ignores_proxy_settings(fake_grobid, monkeypatch) -> None:
    url, _ = fake_grobid
    for var in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")  # nothing listens there
    for var in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    tei, _ = grobid_process_pdf(b"%PDF", url=url)
    assert tei == b"<TEI/>"


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "ftp://host/x", "http://user:pw@host:8070", "http://host:8070/?token=x", "http://"],
)
def test_grobid_process_pdf_refuses_a_bad_url(url) -> None:
    with pytest.raises(ValueError, match="GROBID URL"):
        grobid_process_pdf(b"%PDF", url=url)


def test_grobid_process_pdf_record_does_not_share_the_parameters(fake_grobid) -> None:
    url, _ = fake_grobid
    _, record = grobid_process_pdf(b"%PDF", url=url)
    record["parameters"]["consolidateCitations"] = "1"
    assert GROBID_PARAMS["consolidateCitations"] == "0"
