import json
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path

import numpy as np
import pikepdf
import pytest
from shrink_viewer import cli, jobs, server
from test_pdfs import _gradient, _pdf, needs_gs, needs_pymupdf

from mmqc_utils import pdfs
from mmqc_utils.exceptions import PdfShrinkError

# --- finding PDFs ---


def test_find_pdfs_top_level_or_recursive(tmp_path) -> None:
    (tmp_path / "sub").mkdir()
    for path in (tmp_path / "a.pdf", tmp_path / "B.PDF", tmp_path / "sub" / "c.pdf"):
        path.write_bytes(_pdf())
    (tmp_path / "notes.txt").write_text("not a PDF")
    single = tmp_path / "sub" / "c.pdf"

    top = jobs.find_pdfs([tmp_path], recursive=False)
    deep = jobs.find_pdfs([tmp_path], recursive=True)

    assert [p.name for _, p in top] == ["B.PDF", "a.pdf"]
    assert {(g, p.name) for g, p in deep} == {
        (str(tmp_path), "a.pdf"),
        (str(tmp_path), "B.PDF"),
        (str(tmp_path / "sub"), "c.pdf"),
    }
    assert jobs.find_pdfs([single], recursive=False) == [(str(single.parent), single)]


def test_cache_key_follows_the_content_not_the_name(tmp_path) -> None:
    a, b, c = tmp_path / "a.pdf", tmp_path / "renamed.pdf", tmp_path / "other.pdf"
    a.write_bytes(_pdf(("one",)))
    b.write_bytes(a.read_bytes())
    c.write_bytes(_pdf(("two",)))

    assert jobs.cache_key(a) == jobs.cache_key(b) != jobs.cache_key(c)


def test_content_digest_ignores_the_file_identifier() -> None:
    a = b"%PDF-1.7 ... trailer <</Root 1 0 R /ID [<0a1b2c><0a1b2c>]>>"
    b = b"%PDF-1.7 ... trailer <</Root 1 0 R /ID[ <ffee> <ddcc> ]>>"

    assert jobs.content_digest(a) == jobs.content_digest(b) != jobs.content_digest(a.replace(b"Root", b"Rooz"))


# --- the copies ---


def test_plan_names_the_presets_then_the_candidates(monkeypatch) -> None:
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    plan = jobs.Plan(max_bytes=0, ghostscripts=(("gs10.07", "gs"),))

    assert plan.copies() == [
        "LOSSLESS",
        "DEFAULT",
        "IMAGES_THEN_RASTER",
        "lossless",
        "images-130",
        "images-100",
        "images-75",
        "raster-gs10.07",
    ]
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: False)
    assert plan.copies() == [
        "LOSSLESS",
        "DEFAULT",
        "IMAGES_THEN_RASTER",
        "lossless",
    ]  # rasterising needs PyMuPDF too
    assert plan.renderers() == ("pdfium",)


def _big_pdf(path: Path) -> Path:
    path.write_bytes(_pdf(("One", "Two"), piece_info=50_000, image=_gradient(600), image_box=(72, 300, 300, 300)))
    return path


@needs_pymupdf
def test_process_makes_and_measures_every_copy_once(tmp_path, monkeypatch) -> None:
    pdf, folder = _big_pdf(tmp_path / "in.pdf"), tmp_path / "cache" / "key"
    monkeypatch.setattr(pdfs, "_rasterise_graphics", lambda source, **kwargs: pdfs._strip_private_data(source))
    plan = jobs.Plan(max_bytes=0)

    result = jobs.process(pdf, folder, plan)

    copies = result["copies"]
    assert list(copies) == plan.copies()
    assert result["bytes"] == pdf.stat().st_size
    assert copies["LOSSLESS"]["step"] == "lossless" and copies["LOSSLESS"]["preset_check"] is None
    # the fake rasteriser returns the lossless copy: the same bytes are stored once, the later copy points to it
    same = copies["lossless"]["same_as"]
    assert same in plan.presets and (folder / f"preset-{same}.pdf").is_file() and not (folder / "lossless.pdf").exists()
    assert "measures" not in copies["lossless"]
    measured = [v["measures"] for v in copies.values() if "measures" in v]
    assert len(measured) + sum("same_as" in v for v in copies.values()) == len(copies)
    measures = measured[-1]
    assert set(measures) == {"pdfium", "mupdf"}
    assert measures["pdfium"]["pages"] == [2, 2] and len(measures["pdfium"]["changed"]) == 2
    assert set(measures["pdfium"]) == {"pages", "changed", "ssim", "text_nfkc", "text_words", "text_chars"}
    assert json.loads((folder / "result.json").read_text()) == result
    # bytes per page: the original's, and each stored copy's (a same_as copy has its twin's)
    assert len(result["page_bytes"]) == 2
    assert all(len(v["page_bytes"]) == 2 for v in copies.values() if "same_as" not in v)
    assert "page_bytes" not in copies["lossless"]

    monkeypatch.setattr(pdfs, "shrink_pdf", lambda *a, **k: pytest.fail("made again"))
    assert jobs.process(pdf, folder, plan) == result


@needs_pymupdf
def test_process_adds_page_bytes_to_an_earlier_result(tmp_path) -> None:
    pdf, folder = _big_pdf(tmp_path / "in.pdf"), tmp_path / "key"
    plan = jobs.Plan(max_bytes=0, presets=())
    first = jobs.process(pdf, folder, plan)
    del first["page_bytes"]
    for info in first["copies"].values():
        info.pop("page_bytes", None)
    (folder / "result.json").write_text(json.dumps(first))  # as an earlier viewer left it

    again = jobs.process(pdf, folder, plan)

    assert len(again["page_bytes"]) == 2 and len(again["copies"]["lossless"]["page_bytes"]) == 2


@needs_pymupdf
def test_process_records_a_failed_copy_and_tries_it_again_next_time(tmp_path, monkeypatch) -> None:
    pdf, folder = _big_pdf(tmp_path / "in.pdf"), tmp_path / "key"
    plan = jobs.Plan(max_bytes=0, presets=())

    def broken(*args, **kwargs):
        raise RuntimeError("broken image")

    with monkeypatch.context() as patch:
        patch.setattr(pdfs, "_downsample_images", broken)
        first = jobs.process(pdf, folder, plan)
    assert first["copies"]["images-130"]["error"] == "RuntimeError: broken image"
    assert "measures" in first["copies"]["lossless"]

    second = jobs.process(pdf, folder, plan)
    assert "error" not in second["copies"]["images-130"]


def test_process_passes_each_ghostscript_to_its_candidates(tmp_path, monkeypatch) -> None:
    pdf, calls = tmp_path / "in.pdf", []
    pdf.write_bytes(_pdf(("Text",)))
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    monkeypatch.setattr(pdfs, "_downsample_images", lambda data, **kwargs: data)

    def fake_raster(gs, data):
        calls.append(gs)
        return _pdf((f"Text {gs}",))

    monkeypatch.setattr(jobs, "rasterise_with", fake_raster)
    plan = jobs.Plan(max_bytes=10**9, ghostscripts=(("gs9.1", "/opt/a/gs"), ("gs9.2", "/opt/b/gs")), presets=())

    copies = jobs.process(pdf, tmp_path / "key", plan)["copies"]

    assert calls == ["/opt/a/gs", "/opt/b/gs"]
    assert copies["raster-gs9.2"]["measures"]["pdfium"]["text_nfkc"] == [1]


def test_measure_tells_reading_order_from_changed_text() -> None:
    original, reordered = _pdf(("ab cd",)), _pdf(("cd ab",))

    row = jobs.measure(original, reordered, ("pdfium",))["pdfium"]

    assert row["text_nfkc"] == [1] and row["text_words"] == [1] and row["text_chars"] == []


# --- MuPDF's messages ---


def _broken_pdf() -> bytes:
    """One page whose content stream is cut short: MuPDF draws it, with a warning about the flate data."""
    import zlib

    data = zlib.compress(b"0 0 m 100 100 l S\n" * 200)[:40]
    return (
        b"%PDF-1.4\n1 0 obj <</Type/Catalog/Pages 2 0 R>> endobj\n"
        b"2 0 obj <</Type/Pages/Kids[3 0 R]/Count 1>> endobj\n"
        b"3 0 obj <</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R>> endobj\n"
        + f"4 0 obj <</Length {len(data)}/Filter/FlateDecode>> stream\n".encode()
        + data
        + b"\nendstream endobj\n"
        b"trailer <</Root 1 0 R/Size 5>>\n%EOF\n"
    )


@needs_pymupdf
def test_mupdf_messages_are_collected_not_printed(capfd) -> None:
    import pymupdf

    jobs.quiet_mupdf()
    jobs.mupdf_messages()
    with pymupdf.open(stream=_broken_pdf(), filetype="pdf") as doc:
        doc[0].get_pixmap(dpi=20)
        doc[0].get_pixmap(dpi=20)

    messages = jobs.mupdf_messages()

    assert messages and len(messages) == len(set(messages))
    assert "MuPDF" not in capfd.readouterr().err
    assert jobs.mupdf_messages() == []


@needs_pymupdf
def test_measure_and_process_keep_mupdf_messages_where_they_arose(tmp_path, monkeypatch) -> None:
    import pymupdf

    row = jobs.measure(_pdf(("A",)), _broken_pdf(), ("pdfium", "mupdf"))
    assert list(row["mupdf"]["mupdf_messages"]) == ["1"] and "mupdf_messages" not in row["pdfium"]

    def noisy(data, **kwargs):  # a step that makes MuPDF complain, as rewriting images sometimes does
        with pymupdf.open(stream=_broken_pdf(), filetype="pdf") as doc:
            doc[0].get_pixmap(dpi=20)
        return data

    monkeypatch.setattr(pdfs, "_downsample_images", noisy)
    pdf = tmp_path / "in.pdf"
    pdf.write_bytes(_pdf(("A",)))
    copies = jobs.process(pdf, tmp_path / "key", jobs.Plan(max_bytes=0, presets=()))["copies"]

    assert copies["images-130"]["mupdf_messages"] and "mupdf_messages" not in copies["lossless"]


# --- Ghostscript ---


def test_ghostscript_label_refuses_a_missing_executable(tmp_path) -> None:
    with pytest.raises(ValueError, match="no Ghostscript"):
        jobs.ghostscript_label(str(tmp_path / "gs"))


@needs_gs
def test_ghostscript_label_names_the_version() -> None:
    gs = shutil.which("gs")
    assert gs is not None

    label = jobs.ghostscript_label(gs)

    assert label.startswith("gs") and label[2].isdigit()


@needs_gs
@needs_pymupdf
def test_rasterise_with_a_given_ghostscript() -> None:
    gs = shutil.which("gs")
    assert gs is not None

    out = jobs.rasterise_with(gs, _pdf(("Hello",)))

    with pikepdf.open(BytesIO(out)) as pdf:
        assert len(pdf.pages) == 1


def test_a_missing_ghostscript_raises(tmp_path) -> None:
    with pytest.raises(PdfShrinkError, match="not installed"), jobs.ghostscript_on_path(str(tmp_path / "gs")):
        pass


def test_ghostscript_on_path_puts_the_given_executable_first_for_the_package(tmp_path, monkeypatch) -> None:
    fake = tmp_path / "bin" / "gs-10.99"  # any name: the package looks for "gs"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\necho 10.99.0\n")
    fake.chmod(0o755)
    before = os.environ["PATH"]

    with jobs.ghostscript_on_path(str(fake)):
        found = shutil.which("gs")
        assert found is not None and Path(found).resolve() == fake.resolve()
        assert subprocess.run([found, "--version"], capture_output=True, text=True).stdout.strip() == "10.99.0"
    assert os.environ["PATH"] == before


def test_raster_candidates_use_the_given_ghostscript(tmp_path, monkeypatch) -> None:
    fake = tmp_path / "gs"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    seen = []
    # resolved during the call: the link is gone afterwards
    monkeypatch.setattr(
        pdfs, "_rasterise_graphics", lambda data: seen.append(os.path.realpath(shutil.which("gs") or "")) or data
    )

    assert jobs.rasterise_with(str(fake), b"%PDF") == b"%PDF"
    assert seen == [os.path.realpath(fake)]


# --- the server ---


@pytest.fixture
def running(tmp_path, monkeypatch):
    """A library with one PDF and two copies (one identical to the original), served on a free port."""
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: False)  # PDFium only: no PyMuPDF needed
    original = tmp_path / "in" / "doc.pdf"
    original.parent.mkdir()
    original.write_bytes(_pdf(("Hello", "World"), image=np.full((50, 50, 3), 200), image_box=(72, 72, 200, 200)))
    lib = server.Library(tmp_path / "cache", jobs.Plan(max_bytes=0, presets=()))
    folder = lib.folder("k1")
    folder.mkdir(parents=True)
    (folder / "lossless.pdf").write_bytes(_pdf(("Hello", "Wor1d")))
    (folder / "result.json").write_text(
        json.dumps(
            {
                "bytes": 1,
                "copies": {  # lossless.pdf is made above
                    "lossless": {"bytes": 1},
                    "raster-x": {"same_as": "original"},
                    "images-75": {"error": "boom"},
                },
            }
        )
    )
    lib.docs["k1"] = server.Doc("k1", "doc.pdf", str(original.parent), original)
    httpd = server.serve(lib, 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", lib, original
    httpd.shutdown()
    httpd.server_close()


def _get(url: str) -> tuple[int, bytes, str]:
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read(), r.headers["Content-Type"]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers["Content-Type"]


def test_server_serves_the_page_manifest_and_pdfs(running) -> None:
    base, _, original = running

    status, page, kind = _get(base + "/")
    assert status == 200 and kind.startswith("text/html") and b"pdf.js" not in page
    manifest = json.loads(_get(base + "/manifest.json")[1])
    assert manifest["renderers"] == ["pdfium"] and manifest["presets"] == []
    assert [d["name"] for d in manifest["docs"]] == ["doc.pdf"]
    assert _get(base + "/pdf/k1/original")[1] == original.read_bytes()
    assert _get(base + "/pdf/k1/raster-x")[1] == original.read_bytes()  # same_as the original


def test_server_renders_measures_and_sizes_pages(running) -> None:
    base, _, original = running

    status, png, kind = _get(base + "/render/k1/original/1/pdfium/72")
    assert status == 200 and kind == "image/png" and png.startswith(b"\x89PNG")
    assert json.loads(_get(base + "/pagesizes/k1/original")[1]) == [[612.0, 792.0], [612.0, 792.0]]
    sizes = json.loads(_get(base + "/pagebytes/k1/original")[1])
    assert sizes["file"] == original.stat().st_size
    assert 0.5 * sizes["file"] < sum(sizes["pages"]) <= sizes["file"]
    details = json.loads(_get(base + "/details/k1/lossless/2/pdfium")[1])
    assert details["text_edits"] and details["text_edits"][0]["before"] == "l"


def test_page_bytes_handle_indirect_numbers(tmp_path) -> None:
    path = tmp_path / "doc.pdf"  # the content stream's /Length is its own object, as some PDF writers do it
    path.write_bytes(
        b"%PDF-1.4\n1 0 obj <</Type/Catalog/Pages 2 0 R>> endobj\n"
        b"2 0 obj <</Type/Pages/Kids[3 0 R]/Count 1>> endobj\n"
        b"3 0 obj <</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R>> endobj\n"
        b"4 0 obj <</Length 5 0 R>> stream\n0 0 m 10 10 l S\nendstream endobj\n"
        b"5 0 obj 16 endobj\ntrailer <</Root 1 0 R/Size 6>>\n%%EOF\n"
    )
    with pikepdf.open(path) as pdf:
        assert any(isinstance(o, int) for o in pdf.objects)  # what pikepdf gives for an indirect number

    sizes = jobs.page_bytes(path)

    assert len(sizes["pages"]) == 1 and 0 < sizes["pages"][0] <= sizes["file"]


def test_page_bytes_split_shared_objects_and_count_private_data(tmp_path) -> None:
    pdf = pikepdf.open(BytesIO(_pdf(("A", "B", "C"))))  # one font, shared by the three pages
    pdf.pages[0].obj.PieceInfo = pikepdf.Dictionary(Private=pikepdf.Stream(pdf, bytes(range(256)) * 400))
    path = tmp_path / "doc.pdf"
    pdf.save(path, compress_streams=False)

    sizes = jobs.page_bytes(path)

    first, second, third = sizes["pages"]
    assert first > 100_000 > second and second == third
    assert sizes["file"] * 0.9 < sum(sizes["pages"]) <= sizes["file"]


@pytest.mark.parametrize(
    "path",
    [
        "/pdf/nokey/original",  # an unknown PDF
        "/pdf/k1/nocopy",  # a copy not in the result
        "/pdf/k1/images-75",  # a failed copy
        "/pdf/k1/..%2F..%2Fresult.json",  # a path
        "/pdf/k1/result",
        "/render/k1/original/1/pdfium/9999",  # dpi out of range
        "/render/k1/original/1/mupdf/100",  # a renderer the plan does not use
        "/details/k1/original/1/pdfium",  # no details of the original
        "/pagesizes/k1/original/extra",
    ],
)
def test_server_refuses_anything_else(running, path) -> None:
    base, _, _ = running

    assert _get(base + path)[0] == 404


def test_server_logs_mupdf_messages_with_their_source(running, monkeypatch, caplog) -> None:
    base, _, _ = running
    monkeypatch.setattr(jobs, "mupdf_messages", lambda: ["format error: Bad PatternType"])

    with caplog.at_level("WARNING", logger="shrink_viewer.server"):
        assert _get(base + "/render/k1/lossless/2/pdfium/72")[0] == 200

    assert "doc.pdf, lossless, page 2 (drawing): MuPDF: format error: Bad PatternType" in caplog.text


def test_server_reports_a_page_out_of_range(running) -> None:
    base, _, _ = running

    status, body, _ = _get(base + "/render/k1/original/9/pdfium/72")
    assert status == 400 and b"no page 9" in body


@needs_pymupdf
def test_library_finds_and_processes_pdfs_in_the_background(tmp_path) -> None:
    folder = tmp_path / "pdfs"
    folder.mkdir()
    (folder / "a.pdf").write_bytes(_pdf(("A",)))
    (folder / "copy-of-a.pdf").write_bytes(_pdf(("A",)))  # the same PDF: listed once
    lib = server.Library(tmp_path / "cache", jobs.Plan(max_bytes=10**9))

    lib.start([folder], recursive=False, workers=1).join(timeout=120)

    assert [d.name for d in lib.docs.values()] == ["a.pdf"]
    (key,) = lib.docs
    assert lib.status[key] == "done"
    assert lib.result(key)["copies"]["DEFAULT"]["step"] == "unchanged"


# --- command line ---


def test_cli_refuses_a_missing_folder(tmp_path, capsys) -> None:
    with pytest.raises(SystemExit) as exit_:
        cli.main([str(tmp_path / "nowhere")])

    assert exit_.value.code == 2 and "not found" in capsys.readouterr().err


def test_cli_refuses_folders_without_pdfs_and_suggests_recursive(tmp_path, capsys) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.pdf").write_bytes(_pdf())

    with pytest.raises(SystemExit) as exit_:
        cli.main([str(tmp_path)])

    err = capsys.readouterr().err
    assert exit_.value.code == 2 and "no PDFs" in err and "--recursive" in err


def test_cli_cache_follows_xdg(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    assert cli.default_cache() == tmp_path / "mmqc-utils" / "shrink-viewer"
