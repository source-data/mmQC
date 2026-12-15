import shutil
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from mmqc_utils import PDF_PRESETS, compress_to_bounded_pdf, shrink_pdf
from mmqc_utils import pdfs
from mmqc_utils.exceptions import MMQCUtilsError, PdfShrinkError

needs_gs = pytest.mark.skipif(shutil.which("gs") is None, reason="Ghostscript not installed")


def _image_pdf(size: int = 2400) -> bytes:
    """A one-page PDF holding a noisy RGB image at 300 dpi (hard to compress, so sizes are clear)."""
    noise = np.random.default_rng(0).integers(0, 255, (size, size, 3), np.uint8)
    out = BytesIO()
    Image.fromarray(noise).save(out, format="PDF", resolution=300)
    return out.getvalue()


# --- shrink_pdf ---


@needs_gs
def test_shrink_pdf_downsamples_images() -> None:
    original = _image_pdf()
    result = shrink_pdf(original, preset="/screen")
    assert result.startswith(b"%PDF")
    assert len(result) < len(original) / 2


@needs_gs
def test_shrink_pdf_accepts_path_and_binary_io(tmp_path) -> None:
    original = _image_pdf(600)
    path = tmp_path / "doc.pdf"
    path.write_bytes(original)
    assert shrink_pdf(path).startswith(b"%PDF")
    assert shrink_pdf(str(path)).startswith(b"%PDF")
    assert shrink_pdf(BytesIO(original)).startswith(b"%PDF")


@needs_gs
def test_shrink_pdf_raises_on_a_non_pdf() -> None:
    with pytest.raises(PdfShrinkError):
        shrink_pdf(b"not a pdf at all")


def test_shrink_pdf_raises_when_gs_is_missing(monkeypatch) -> None:
    monkeypatch.setenv("PATH", "")
    with pytest.raises(PdfShrinkError, match="not installed"):
        shrink_pdf(b"%PDF-1.4")


def test_pdf_shrink_error_is_an_mmqc_utils_error() -> None:
    assert issubclass(PdfShrinkError, MMQCUtilsError)


# --- compress_to_bounded_pdf ---


def _fake_shrink(sizes, calls):
    def shrink(source, *, preset="/ebook", timeout=600):
        calls.append(preset)
        return b"%PDF" + b"x" * (sizes[preset] - 4)

    return shrink


def test_compress_returns_a_pdf_within_budget_unchanged(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(pdfs, "shrink_pdf", _fake_shrink({}, calls))
    data = b"%PDF" + b"x" * 96
    assert compress_to_bounded_pdf(data, max_bytes=100) == data
    assert calls == []


def test_compress_stops_at_the_first_preset_that_fits(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(pdfs, "shrink_pdf", _fake_shrink({"/printer": 50, "/ebook": 40, "/screen": 30}, calls))
    result = compress_to_bounded_pdf(b"%PDF" + b"x" * 196, max_bytes=60)
    assert len(result) == 50
    assert calls == ["/printer"]


def test_compress_tries_the_next_preset(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(pdfs, "shrink_pdf", _fake_shrink({"/printer": 95, "/ebook": 90, "/screen": 30}, calls))
    result = compress_to_bounded_pdf(b"%PDF" + b"x" * 196, max_bytes=60)
    assert len(result) == 30
    assert calls == list(PDF_PRESETS)


def test_compress_returns_the_smallest_result_when_the_budget_cannot_be_met(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(pdfs, "shrink_pdf", _fake_shrink({"/printer": 150, "/ebook": 80, "/screen": 120}, calls))
    assert len(compress_to_bounded_pdf(b"%PDF" + b"x" * 196, max_bytes=10)) == 80


def test_compress_keeps_the_original_when_rewriting_grows_it(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(pdfs, "shrink_pdf", _fake_shrink({"/printer": 400, "/ebook": 300, "/screen": 250}, calls))
    data = b"%PDF" + b"x" * 196
    assert compress_to_bounded_pdf(data, max_bytes=10) == data


@needs_gs
def test_compress_meets_a_real_budget() -> None:
    original = _image_pdf()
    limit = len(original) // 2
    result = compress_to_bounded_pdf(original, max_bytes=limit)
    assert result.startswith(b"%PDF")
    assert len(result) <= limit


def test_presets_start_at_300_dpi() -> None:
    assert PDF_PRESETS == ("/printer", "/ebook", "/screen")


# --- verify: compare renders of the original and the rewrite ---


def _page_pdf(*, mark: bool = True, size=(600, 800), pages: int = 1, quality: int = 95) -> bytes:
    """A PDF of ``pages`` white pages of ``size`` points, with a dark block when ``mark``."""
    images = []
    for _ in range(pages):
        image = Image.new("RGB", size, "white")
        if mark:
            image.paste((20, 20, 20), (100, 100, size[0] - 100, size[1] // 2))
        images.append(image)
    out = BytesIO()
    images[0].save(out, format="PDF", resolution=72, quality=quality, save_all=True, append_images=images[1:])
    return out.getvalue()


def test_renders_match_an_identical_pdf() -> None:
    original = _page_pdf()
    assert pdfs._renders_match(original, original)


def test_renders_match_rejects_lost_content() -> None:
    assert not pdfs._renders_match(_page_pdf(), _page_pdf(mark=False))


def test_renders_match_rejects_a_different_page_count() -> None:
    assert not pdfs._renders_match(_page_pdf(pages=2), _page_pdf(pages=1))


def test_renders_match_rejects_a_rotated_page() -> None:
    assert not pdfs._renders_match(_page_pdf(size=(600, 800)), _page_pdf(size=(800, 600)))


def test_renders_match_rejects_an_unreadable_pdf() -> None:
    assert not pdfs._renders_match(b"not a pdf", _page_pdf())


def _fake_shrink_returning(outputs, calls):
    def shrink(source, *, preset="/ebook", timeout=600):
        calls.append(preset)
        return outputs[preset]

    return shrink


def test_compress_with_verify_skips_a_damaged_rewrite(monkeypatch) -> None:
    original = _page_pdf() + b"%" + b"x" * 50_000  # padded: over budget
    damaged = _page_pdf(mark=False)
    good = _page_pdf(quality=30)
    assert len(damaged) < len(good) < len(original)
    outputs = {"/printer": damaged, "/ebook": good, "/screen": damaged}

    calls = []
    monkeypatch.setattr(pdfs, "shrink_pdf", _fake_shrink_returning(outputs, calls))
    assert compress_to_bounded_pdf(original, max_bytes=len(good), verify=True) == good
    assert calls == ["/printer", "/ebook"]

    calls.clear()
    assert compress_to_bounded_pdf(original, max_bytes=len(good)) == damaged


def test_compress_with_verify_returns_the_original_when_no_rewrite_matches(monkeypatch) -> None:
    original = _page_pdf() + b"%" + b"x" * 50_000
    damaged = _page_pdf(mark=False)
    outputs = dict.fromkeys(PDF_PRESETS, damaged)
    monkeypatch.setattr(pdfs, "shrink_pdf", _fake_shrink_returning(outputs, []))
    assert compress_to_bounded_pdf(original, max_bytes=10, verify=True) == original


@needs_gs
def test_compress_with_verify_accepts_a_real_rewrite() -> None:
    original = _image_pdf()
    limit = len(original) // 2
    result = compress_to_bounded_pdf(original, max_bytes=limit, verify=True)
    assert len(result) <= limit
