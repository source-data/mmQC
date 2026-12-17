import dataclasses
import logging
import os
import shutil
import zlib
from io import BytesIO

import numpy as np
import pikepdf
import pytest
from pikepdf import Dictionary, Name

from mmqc_utils import (
    Presets,
    ShrinkConfig,
    compare_pdfs,
    page_differences,
    pdfs,
    shrink_pdf,
)
from mmqc_utils.exceptions import MMQCUtilsError, PdfShrinkError

needs_gs = pytest.mark.skipif(shutil.which("gs") is None, reason="Ghostscript not installed")
needs_pymupdf = pytest.mark.skipif(not pdfs._pymupdf_available(), reason="PyMuPDF not installed")


def _image_stream(pdf, pixels: np.ndarray):
    stream = pikepdf.Stream(pdf, zlib.compress(np.ascontiguousarray(pixels, dtype=np.uint8).tobytes()))
    stream.Type, stream.Subtype = Name.XObject, Name.Image
    stream.Width, stream.Height = pixels.shape[1], pixels.shape[0]
    stream.ColorSpace, stream.BitsPerComponent, stream.Filter = Name.DeviceRGB, 8, Name.FlateDecode
    return stream


def _pdf(texts=("Hello world",), *, size=(612, 792), mark=True, piece_info=0, image=None, image_box=None) -> bytes:
    """One page per text: the text, a black block when ``mark``, an image when given, /PieceInfo data when asked."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for text in texts:
        page = pdf.add_blank_page(page_size=size)
        ops = f"BT /F1 24 Tf 72 {size[1] - 100} Td ({text}) Tj ET\n"
        if mark:
            ops += "0 0 0 rg 100 100 300 200 re f\n"
        resources = Dictionary(Font=Dictionary(F1=font))
        if image is not None:
            resources.XObject = Dictionary(Im0=_image_stream(pdf, image))
            assert image_box is not None, "an image needs an image_box"
            x, y, w, h = image_box
            ops += f"q {w} 0 0 {h} {x} {y} cm /Im0 Do Q\n"
        page.obj.Resources = resources
        page.obj.Contents = pikepdf.Stream(pdf, ops.encode())
        if piece_info:
            private = pikepdf.Stream(pdf, os.urandom(piece_info))
            page.obj.PieceInfo = Dictionary(Illustrator=Dictionary(Private=Dictionary(AIPrivateData1=private)))
    out = BytesIO()
    pdf.save(out)
    return out.getvalue()


def _gradient(size: int = 2000) -> np.ndarray:
    ramp = np.linspace(0, 255, size, dtype=np.float64)
    return np.stack([np.add.outer(ramp, ramp) / 2, np.tile(ramp, (size, 1)), np.tile(ramp, (size, 1)).T], axis=-1)


# --- pdfs._strip_private_data ---


def test_strip_private_data_removes_piece_info_losslessly() -> None:
    original = _pdf(("Page one", "Page two"), piece_info=500_000)
    stripped = pdfs._strip_private_data(original)

    assert len(stripped) < len(original) - 900_000
    with pikepdf.open(BytesIO(stripped)) as pdf:
        assert all("/PieceInfo" not in page.obj for page in pdf.pages)
    assert compare_pdfs(original, stripped).faithful()


def test_strip_private_data_accepts_path_and_binary_io(tmp_path) -> None:
    original = _pdf(piece_info=10_000)
    path = tmp_path / "doc.pdf"
    path.write_bytes(original)
    assert pdfs._strip_private_data(path).startswith(b"%PDF")
    assert pdfs._strip_private_data(str(path)).startswith(b"%PDF")
    assert pdfs._strip_private_data(BytesIO(original)).startswith(b"%PDF")


def _weakly_compressed_pdf(pages: int = 3) -> bytes:
    """Pages of many vector strokes, their content streams Flate-compressed at level 0 (stored, not compressed)."""
    pdf = pikepdf.open(BytesIO(_pdf(tuple(f"Page {n}" for n in range(1, pages + 1)))))
    rng = np.random.default_rng(0)
    for page in pdf.pages:
        ops = page.obj.Contents.read_bytes() + b"".join(
            b"%d %d m %d %d l S\n" % tuple(rng.integers(50, 550, 4)) for _ in range(20_000)
        )
        stream = pikepdf.Stream(pdf, zlib.compress(ops, 0))
        stream.Filter = Name.FlateDecode
        page.obj.Contents = stream
    out = BytesIO()
    pdf.save(out, compress_streams=False, stream_decode_level=pikepdf.StreamDecodeLevel.none)
    return out.getvalue()


def test_recompress_is_lossless_and_smaller() -> None:
    original = _weakly_compressed_pdf()
    smaller = pdfs._recompress(original)
    assert len(smaller) < len(original) / 2
    assert compare_pdfs(original, smaller).faithful()


def test_compress_recompresses_before_touching_images(monkeypatch) -> None:
    monkeypatch.setattr(pdfs, "_downsample_images", _forbidden("_downsample_images"))
    original = _weakly_compressed_pdf()
    result = shrink_pdf(original, len(original) // 2).data
    assert len(result) <= len(original) // 2
    assert compare_pdfs(original, result).faithful()


# --- compare_pdfs ---


def test_compare_identical_pdfs() -> None:
    original = _pdf(("One", "Two"))
    comparison = compare_pdfs(original, original)
    assert comparison.faithful()
    assert comparison.failing_pages() == []
    assert comparison.changed_pixels == (0.0, 0.0)


def test_compare_finds_lost_content() -> None:
    comparison = compare_pdfs(_pdf(("One", "Two")), _pdf(("One", "Two"), mark=False))
    assert not comparison.faithful()
    assert comparison.failing_pages() == [1, 2]
    assert min(comparison.changed_pixels) > pdfs.MAX_CHANGED_PIXELS


def test_compare_finds_changed_text() -> None:
    comparison = compare_pdfs(_pdf(("10 uM", "p < 0.05")), _pdf(("10 uM", "p f 0.05")))
    assert comparison.text_changed == (2,)
    assert comparison.failing_pages() == [2]


def test_compare_ignores_whitespace_and_compatibility_forms() -> None:
    assert pdfs._normalised_text("ﬁgure  1,\n µM") == pdfs._normalised_text("figure 1, μM")
    comparison = compare_pdfs(_pdf(("Hello world",)), _pdf(("Hello  world",)))
    assert comparison.text_changed == ()


def test_compare_finds_a_page_count_change() -> None:
    comparison = compare_pdfs(_pdf(("One", "Two")), _pdf(("One",)))
    assert (comparison.pages, comparison.candidate_pages) == (2, 1)
    assert not comparison.faithful()


def test_compare_finds_a_page_size_change() -> None:
    comparison = compare_pdfs(_pdf(size=(612, 792)), _pdf(size=(792, 612)))
    assert comparison.changed_pixels == (100.0,)
    assert not comparison.faithful()


def _micrograph(cells: bool) -> np.ndarray:
    """A black fluorescence-like panel, with dim grey cells when ``cells``."""
    image = np.zeros((300, 300, 3), np.uint8)
    if cells:
        yy, xx = np.mgrid[:300, :300]
        for cy, cx in ((60, 80), (150, 200), (230, 90), (120, 140)):
            image[(yy - cy) ** 2 + (xx - cx) ** 2 < 18**2] = (70, 110, 70)
    return image


def test_compare_finds_a_lost_dark_micrograph() -> None:
    """Content lost on a dark background changes few pixels page-wide; the tile measure catches it."""
    original = _pdf(image=_micrograph(cells=True), image_box=(100, 400, 150, 150))
    lost = _pdf(image=_micrograph(cells=False), image_box=(100, 400, 150, 150))
    comparison = compare_pdfs(original, lost)
    assert comparison.changed_pixels[0] <= pdfs.MAX_CHANGED_PIXELS
    assert comparison.min_tile_ssim[0] < pdfs.MIN_TILE_SSIM
    assert comparison.failing_pages() == [1]


@needs_pymupdf
def test_compare_with_both_renderers() -> None:
    original = _pdf(("One", "Two"))
    comparison = compare_pdfs(original, _pdf(("One", "Two"), mark=False), renderers=pdfs.RENDERERS)
    assert comparison.renderers == ("pdfium", "mupdf")
    assert comparison.failing_pages() == [1, 2]
    assert compare_pdfs(original, original, renderers=pdfs.RENDERERS).faithful()


def test_compare_takes_the_worst_renderer_per_page(monkeypatch) -> None:
    """A rewrite can look right in one renderer and broken in another; the page must fail."""
    original = _pdf(("One", "Two"))
    candidate = _pdf(("One", "Two")) + b"\n% the same pages, different bytes\n"

    class BrokenOnCandidate(pdfs._Pdfium):
        def __init__(self, data):
            super().__init__(data)
            self.is_candidate = data == candidate

        def grey(self, i):
            page = super().grey(i)
            return np.zeros_like(page) if self.is_candidate and i == 1 else page

    monkeypatch.setitem(pdfs._ENGINES, "broken", BrokenOnCandidate)
    assert compare_pdfs(original, candidate).faithful()
    comparison = compare_pdfs(original, candidate, renderers=("pdfium", "broken"))
    assert comparison.failing_pages() == [2]


def test_page_differences_locates_lost_content() -> None:
    """The block (100-400 pt across, 100-300 pt up from the bottom) is missing: the changed pixels are there."""
    original, lost = _pdf(("One", "Two")), _pdf(("One", "Two"), mark=False)
    d = page_differences(original, lost, 2)
    assert d.changed.shape == (1100, 850)  # 11 x 8.5 in at 100 dpi
    rows, cols = np.nonzero(d.changed)
    scale = pdfs.COMPARE_DPI / 72
    assert cols.min() >= 100 * scale - 1 and cols.max() <= 400 * scale + 1
    assert rows.min() >= (792 - 300) * scale - 1 and rows.max() <= (792 - 100) * scale + 1
    assert d.changed_pixels == compare_pdfs(original, lost).changed_pixels[1]
    assert d.text_edits == ()


def test_page_differences_locates_the_failing_tiles() -> None:
    original = _pdf(image=_micrograph(cells=True), image_box=(100, 400, 150, 150))
    lost = _pdf(image=_micrograph(cells=False), image_box=(100, 400, 150, 150))
    d = page_differences(original, lost, 1)
    assert d.min_tile_ssim == compare_pdfs(original, lost).min_tile_ssim[0]
    tiles = d.failing_tiles()
    assert tiles and tiles[0][2] == d.min_tile_ssim
    scale, t = pdfs.COMPARE_DPI / 72, pdfs.TILE
    for row, col, _ in tiles:  # every failing tile overlaps the micrograph (x 100-250 pt, y 400-550 pt up)
        assert (col + 1) * t > 100 * scale and col * t < 250 * scale
        assert (row + 1) * t > (792 - 550) * scale and row * t < (792 - 400) * scale
    assert np.isnan(d.tile_ssim).any()  # blank tiles are not checked


def test_page_differences_shows_the_text_edit() -> None:
    original, edited = _pdf(("10 uM", "p < 0.05")), _pdf(("10 uM", "p f 0.05"))
    assert page_differences(original, edited, 1).text_edits == ()
    d = page_differences(original, edited, 2)
    assert [(tag, d.text_before[i1:i2], d.text_after[j1:j2]) for tag, i1, i2, j1, j2 in d.text_edits] == [
        ("replace", "<", "f")
    ]


def test_page_differences_of_identical_pages_and_a_resized_page() -> None:
    same = page_differences(_pdf(), _pdf(), 1)
    assert (same.changed_pixels, same.text_edits, same.failing_tiles()) == (0.0, (), [])
    resized = page_differences(_pdf(size=(612, 792)), _pdf(size=(792, 612)), 1)
    assert resized.size_changed and resized.changed_pixels == 100.0 and resized.min_tile_ssim == -1.0


def test_page_differences_rejects_a_missing_page() -> None:
    with pytest.raises(ValueError, match="page 3"):
        page_differences(_pdf(("One", "Two")), _pdf(("One", "Two")), 3)


@needs_pymupdf
def test_page_differences_with_mupdf_matches_the_comparison() -> None:
    original, lost = _pdf(("One", "Two")), _pdf(("One", "Two"), mark=False)
    d = page_differences(original, lost, 1, renderer="mupdf")
    c = compare_pdfs(original, lost, renderers=("mupdf",))
    assert (d.renderer, d.changed_pixels, d.min_tile_ssim) == ("mupdf", c.changed_pixels[0], c.min_tile_ssim[0])


def test_compare_rejects_an_unknown_renderer() -> None:
    with pytest.raises(ValueError, match="renderers"):
        compare_pdfs(_pdf(), _pdf(), renderers=("ghostscript",))


def test_pdf_shrink_error_is_an_mmqc_utils_error() -> None:
    assert issubclass(PdfShrinkError, MMQCUtilsError)


# --- pdfs._downsample_images ---


@needs_pymupdf
def test_downsample_images_shrinks_a_fine_image_faithfully() -> None:
    original = _pdf(image=_gradient(), image_box=(100, 300, 400, 400))  # 2000 px over 400 pt: 360 dpi
    smaller = pdfs._downsample_images(original, dpi=130)
    assert len(smaller) < len(original) / 4
    assert compare_pdfs(original, smaller).faithful()


def test_downsample_images_needs_pymupdf(monkeypatch) -> None:
    monkeypatch.setitem(__import__("sys").modules, "pymupdf", None)
    with pytest.raises(ImportError, match=r"mmqc-utils\[pymupdf\]"):
        pdfs._downsample_images(_pdf())


# --- shrink_pdf, the DEFAULT preset ---


def _forbidden(name):
    def fail(*args, **kwargs):
        raise AssertionError(f"{name} should not be called")

    return fail


def test_compress_returns_a_pdf_within_budget_unchanged(monkeypatch) -> None:
    monkeypatch.setattr(pdfs, "_strip_private_data", _forbidden("_strip_private_data"))
    original = _pdf()
    assert shrink_pdf(original, len(original)).data == original


def test_compress_stops_after_the_lossless_step_when_it_suffices(monkeypatch) -> None:
    monkeypatch.setattr(pdfs, "_downsample_images", _forbidden("_downsample_images"))
    original = _pdf(piece_info=200_000)
    result = shrink_pdf(original, 100_000).data
    assert len(result) < 100_000
    assert compare_pdfs(original, result).faithful()


def _big_image_pdf(texts=("One", "Two")) -> bytes:
    """Page 1 carries a large, hard-to-compress, low-contrast image (a grey square, 20 pt); every page has its text
    and block."""
    noise = np.random.default_rng(0).integers(120, 136, (400, 400, 3), np.uint8)
    pdf = pikepdf.open(BytesIO(_pdf(texts)))
    page = pdf.pages[0]
    page.obj.Resources.XObject = Dictionary(Im0=_image_stream(pdf, noise))
    page.obj.Contents = pikepdf.Stream(pdf, page.obj.Contents.read_bytes() + b"q 20 0 0 20 500 700 cm /Im0 Do Q\n")
    out = BytesIO()
    pdf.save(out)
    return out.getvalue()


def _small_image(source: bytes, *, blank_page_2: bool = False) -> bytes:
    """``source`` with page 1's image replaced by a small flat grey one (looks the same), optionally page 2's block
    removed (damage)."""
    pdf = pikepdf.open(BytesIO(source))
    pdf.pages[0].obj.Resources.XObject.Im0 = _image_stream(pdf, np.full((8, 8, 3), 128, np.uint8))
    if blank_page_2:
        pdf.pages[1].obj.Contents = pikepdf.Stream(pdf, b"BT /F1 24 Tf 72 692 Td (Two) Tj ET\n")
    out = BytesIO()
    pdf.save(out)
    return out.getvalue()


def _damaging_downsample(calls):
    """Stands in for PyMuPDF: shrinks page 1's image (looks the same) and blanks page 2's block."""

    def downsample(source, *, dpi, quality):
        calls.append(dpi)
        return _small_image(source, blank_page_2=True)

    return downsample


def test_compress_puts_back_pages_the_image_step_damaged(monkeypatch) -> None:
    original = _big_image_pdf()
    stripped = pdfs._strip_private_data(original)
    calls = []
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    monkeypatch.setattr(pdfs, "_downsample_images", _damaging_downsample(calls))

    result = shrink_pdf(original, len(stripped) // 2).data

    assert calls == [130]
    assert len(result) < len(stripped) // 2
    assert compare_pdfs(original, result).faithful()


def test_compress_stops_lowering_the_resolution_when_it_no_longer_helps(monkeypatch) -> None:
    original = _big_image_pdf()
    calls = []

    def same_size(source, *, dpi, quality):
        calls.append(dpi)
        return _pdf(("One",))  # unusable (a page lost), and the same size at every resolution

    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    monkeypatch.setattr(pdfs, "_downsample_images", same_size)
    stripped = pdfs._strip_private_data(original)
    shrink_pdf(original, len(stripped) - pdfs._image_bytes(stripped) // 2)
    assert calls == [130, 100]


def test_compress_skips_images_that_cannot_reach_the_limit(monkeypatch, caplog) -> None:
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    monkeypatch.setattr(pdfs, "_downsample_images", _forbidden("_downsample_images"))
    original = _pdf(("One", "Two"))  # no images at all
    with caplog.at_level(logging.INFO, logger="mmqc_utils.pdfs"):
        assert shrink_pdf(original, 10).data == pdfs._strip_private_data(original)
    assert "less than half the reduction needed" in caplog.text


def test_compress_rejects_an_image_step_that_changes_the_page_count(monkeypatch) -> None:
    original = _big_image_pdf()
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    monkeypatch.setattr(pdfs, "_downsample_images", lambda source, *, dpi, quality: _pdf(("One",)))
    assert shrink_pdf(original, 10).data == pdfs._strip_private_data(original)


def test_compress_skips_images_without_pymupdf(monkeypatch, caplog) -> None:
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: False)
    monkeypatch.setattr(pdfs, "_downsample_images", _forbidden("_downsample_images"))
    original = _big_image_pdf()
    with caplog.at_level(logging.INFO, logger="mmqc_utils.pdfs"):
        result = shrink_pdf(original, 10).data
    assert result == pdfs._strip_private_data(original)
    assert "mmqc-utils[pymupdf]" in caplog.text


def test_compress_does_not_use_ghostscript_by_default(monkeypatch) -> None:
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: False)
    monkeypatch.setattr(pdfs, "_rasterise_graphics", _forbidden("_rasterise_graphics"))
    shrink_pdf(_big_image_pdf(), 10)


@needs_pymupdf
def test_compress_real_chain_shrinks_an_image_heavy_pdf() -> None:
    original = _pdf(("One", "Two"), image=_gradient(), image_box=(100, 300, 400, 400), piece_info=100_000)
    result = shrink_pdf(original, len(original) // 4).data
    assert len(result) <= len(original) // 4
    assert compare_pdfs(original, result).faithful()


# --- Ghostscript ---


def test_ghostscript_raises_when_gs_is_missing(monkeypatch) -> None:
    monkeypatch.setenv("PATH", "")
    with pytest.raises(PdfShrinkError, match="not installed"):
        pdfs._rasterise_graphics(b"%PDF-1.4")


@needs_gs
@needs_pymupdf
def test_rasterise_graphics_keeps_the_text_and_shrinks_vector_drawing() -> None:
    original = _weakly_compressed_pdf(pages=2)
    result = pdfs._rasterise_graphics(original)
    assert len(result) < len(original) / 2
    comparison = compare_pdfs(original, result, renderers=("mupdf",), text="words")
    assert (comparison.pages, comparison.candidate_pages) == (2, 2)
    assert comparison.text_changed == ()


# --- shrink_pdf and its presets ---


def test_presets_are_configs_and_default_is_the_documented_chain() -> None:
    for name in ("LOSSLESS", "DEFAULT", "IMAGES_THEN_RASTER"):
        assert isinstance(getattr(Presets, name), ShrinkConfig)
    assert Presets.DEFAULT == ShrinkConfig()
    assert Presets.LOSSLESS.image_dpis == ()
    assert not hasattr(Presets, "MAX")  # left out of 0.4.0
    custom = dataclasses.replace(Presets.DEFAULT, image_dpis=(100,))
    assert custom.image_dpis == (100,) and custom.lossless


def test_shrink_pdf_reports_the_step(monkeypatch) -> None:
    small = _pdf()
    assert shrink_pdf(small).step == "unchanged"  # default limit: 18 MB
    assert shrink_pdf(small).data == small
    monkeypatch.setattr(pdfs, "_downsample_images", _forbidden("_downsample_images"))
    original = _pdf(piece_info=200_000)
    result = shrink_pdf(original, 100_000)
    assert result.step == "lossless"
    assert len(result.data) < 100_000


def test_lossless_preset_never_touches_images(monkeypatch) -> None:
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    monkeypatch.setattr(pdfs, "_downsample_images", _forbidden("_downsample_images"))
    original = _big_image_pdf()
    result = shrink_pdf(original, 10, preset=Presets.LOSSLESS)
    assert result.step == "lossless"
    assert result.data == pdfs._strip_private_data(original)


def test_compare_text_modes() -> None:
    assert pdfs._normalised_text(" Hello \n  world ", "words") == "Hello world"
    assert pdfs._normalised_text("ﬁgure", "words") != pdfs._normalised_text("figure", "words")
    spaced, joined = _pdf(("Hello world",)), _pdf(("Helloworld",))
    assert compare_pdfs(spaced, joined).text_changed == ()
    assert compare_pdfs(spaced, joined, text="words").text_changed == (1,)
    with pytest.raises(ValueError, match="text"):
        compare_pdfs(spaced, joined, text="exact")


def test_failing_pages_without_the_tile_measure() -> None:
    original = _pdf(image=_micrograph(cells=True), image_box=(100, 400, 150, 150))
    lost = _pdf(image=_micrograph(cells=False), image_box=(100, 400, 150, 150))
    comparison = compare_pdfs(original, lost)
    assert comparison.failing_pages() == [1]
    assert comparison.failing_pages(min_tile_ssim=None) == []
    assert comparison.faithful(min_tile_ssim=None)


@needs_pymupdf
def test_images_then_raster_keeps_a_good_image_copy_without_a_lossless_step(monkeypatch) -> None:
    original = _big_image_pdf()
    good = _small_image(original)
    seen = []

    def downsample(source, *, dpi, quality):
        seen.append((source, dpi, quality))
        return good

    monkeypatch.setattr(pdfs, "_strip_private_data", _forbidden("_strip_private_data"))
    monkeypatch.setattr(pdfs, "_downsample_images", downsample)
    monkeypatch.setattr(pdfs, "_rasterise_graphics", _forbidden("_rasterise_graphics"))
    result = shrink_pdf(original, len(good), preset=Presets.IMAGES_THEN_RASTER)
    assert (result.step, result.data) == ("images", good)
    assert seen == [(original, 130, 75)]
    assert result.comparison is not None
    assert result.comparison.renderers == ("mupdf",)


@needs_pymupdf
def test_images_then_raster_falls_back_to_an_unchecked_raster_copy(monkeypatch) -> None:
    """dagskill's recipe: a damaged image copy is not repaired; the rasterised copy is returned unchecked, whatever
    its size."""
    original = _big_image_pdf()
    damaged_raster = _pdf(("One",))  # lost a page: would fail any check
    raster_inputs = []

    def raster(source, *, dpi, downscale, timeout):
        raster_inputs.append((source, dpi, downscale, timeout))
        return damaged_raster

    monkeypatch.setattr(pdfs, "_downsample_images", _damaging_downsample([]))
    monkeypatch.setattr(pdfs, "_restore_pages", _forbidden("_restore_pages"))
    monkeypatch.setattr(pdfs, "_rasterise_graphics", raster)
    result = shrink_pdf(original, 10, preset=Presets.IMAGES_THEN_RASTER)
    assert (result.step, result.data, result.comparison) == ("raster", damaged_raster, None)
    assert raster_inputs == [(original, 300, 2, 300)]


def test_images_then_raster_falls_back_when_the_image_copy_is_too_big(monkeypatch) -> None:
    original = _big_image_pdf()
    monkeypatch.setattr(pdfs, "_pymupdf_available", lambda: True)
    monkeypatch.setattr(pdfs, "_downsample_images", lambda source, *, dpi, quality: _small_image(source))
    monkeypatch.setattr(pdfs, "_rasterise_graphics", lambda source, **kwargs: b"%PDF raster")
    config = dataclasses.replace(Presets.IMAGES_THEN_RASTER, renderers=("pdfium",))
    assert shrink_pdf(original, 10, preset=config).step == "raster"
