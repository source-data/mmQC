"""PDF size reduction: lossless clean-up, image downsampling, optional Ghostscript, each lossy step checked.

:func:`shrink_pdf` runs the steps a :class:`ShrinkConfig` names; :class:`Presets` holds the usual ones.

Measured on 199 bioRxiv preprints over 18 MB and six merged manuscript PDFs (2026-12-15):

- Much of the bloat in some PDFs is application private data under ``/PieceInfo`` (Adobe Illustrator keeps its
  own editable copy of a figure there; viewers never draw it). Removing it is lossless and alone brought 52 of the
  199 under 18 MB.
- Downsampling embedded images (PyMuPDF, an optional dependency) brought most of the rest under, but broke
  some pages (stripes, lost ``/Decode`` arrays, palette images). Those pages are put back from the lossless copy.
- Ghostscript ``pdfwrite`` corrupts text layers (version 10.0: ``μ`` → ``¿``, ``–`` → ``3``) and can drop figure
  content (10.07), without reporting an error. It is not used; Ghostscript only rasterises graphics, in
  :attr:`Presets.IMAGES_THEN_RASTER`.

So every lossy result is checked against the original with :func:`compare_pdfs` before it is used.
"""

from __future__ import annotations

import importlib.util
import logging
import re
import shutil
import subprocess
import tempfile
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import numpy as np

from .exceptions import PdfShrinkError
from .images import PathLikeOrFile, _read_bytes

logger = logging.getLogger(__name__)

#: Target resolutions for :func:`_downsample_images`, tried in turn by :func:`shrink_pdf`. Images finer
#: than the target plus 10 dpi are resampled. The providers render an A4 page at up to about 1,568 px on its long
#: side (~134 dpi), so 130 dpi loses little. The 130 dpi / JPEG 75 settings come from dagskill (cc7fc92e7).
IMAGE_DPIS = (130, 100, 75)
IMAGE_QUALITY = 75

#: The check. Pages are rendered in grey at ``COMPARE_DPI``. A page fails when its text changed, when more than
#: ``MAX_CHANGED_PIXELS`` percent of its pixels changed by more than ``PIXEL_TOLERANCE`` (0-255; both from dagskill,
#: cc7fc92e7), or when a tile of ``TILE`` x ``TILE`` px with contrast (grey standard deviation at least
#: ``TILE_MIN_STD`` in the original or the copy) has a structural similarity (SSIM) under ``MIN_TILE_SSIM``.
#: The tile measure catches content lost on a dark background (fluorescence micrographs turned black), which the
#: page-wide share misses. Calibrated on 1,368 pages of image-downsampled preprints (2026-12-16): every damaged page
#: scored -0.002 or less, every harmless page 0.223 or more.
COMPARE_DPI = 100
PIXEL_TOLERANCE = 64
MAX_CHANGED_PIXELS = 2.5
TILE = 32
TILE_MIN_STD = 8.0
MIN_TILE_SSIM = 0.1
_SSIM_C1, _SSIM_C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2

#: Default size limit of :func:`shrink_pdf`: the mmQC harness's ``MAX_DOCUMENT_BYTES``. A session under the Agent SDK
#: drops a PDF over about 19 MB without notice (dagskill, measured 2026-11-26).
MAX_BYTES = 18_000_000

#: :func:`_rasterise_graphics`: everything but the text rendered at ``RASTER_DPI`` and averaged down by
#: ``RASTER_DOWNSCALE`` (300 / 2 = 150 dpi; rendering straight at 150 dpi turns dim micrographs to speckle).
RASTER_DPI, RASTER_DOWNSCALE = 300, 2

#: Text comparison modes of :func:`compare_pdfs`: ``"nfkc"`` ignores all whitespace and Unicode compatibility forms;
#: ``"words"`` (dagskill's) collapses runs of whitespace to one space and nothing else.
TEXT_MODES = ("nfkc", "words")

#: Renderers the check can use. A rewritten PDF can render correctly in one and wrongly in the other, so the
#: chain uses both when PyMuPDF is installed.
RENDERERS = ("pdfium", "mupdf")


# --- lossless ---


def _strip_private_data(source: PathLikeOrFile) -> bytes:
    """Return the PDF without ``/PieceInfo`` application data, saved compressed with object streams.

    ``/PieceInfo`` holds data private to the application that wrote a page or figure (Adobe Illustrator stores its
    own editable copy of the figure there). PDF viewers ignore it, so removing it does not change how any page
    looks or its text. Objects no longer referenced are dropped when saving.
    """
    import pikepdf
    from pikepdf import Dictionary, Stream

    with pikepdf.open(_as_stream(source)) as pdf:
        for obj in [pdf.Root, *pdf.objects]:
            if isinstance(obj, Stream):
                d = obj.stream_dict
            elif isinstance(obj, Dictionary):
                d = obj
            else:
                continue
            if "/PieceInfo" in d:
                del d["/PieceInfo"]
        return _save(pdf)


def _recompress(data: bytes) -> bytes:
    """Return the PDF with every stream decoded and Flate-compressed again at level 9 (lossless).

    Some PDFs store page content weakly compressed: one preprint's 20.7 MB of vector drawing became 11.6 MB.
    pikepdf sets the compression level for the whole process; it is reset to zlib's default afterwards.
    """
    import pikepdf

    with pikepdf.open(BytesIO(data)) as pdf:
        out = BytesIO()
        pikepdf.settings.set_flate_compression_level(9)
        try:
            pdf.save(
                out,
                compress_streams=True,
                recompress_flate=True,
                stream_decode_level=pikepdf.StreamDecodeLevel.generalized,
                object_stream_mode=pikepdf.ObjectStreamMode.generate,
            )
        finally:
            pikepdf.settings.set_flate_compression_level(-1)
        return out.getvalue()


# --- the check ---


@dataclass(frozen=True)
class PdfComparison:
    """How a candidate PDF differs from its original. Page numbers are 1-based; per-page values are the worst over
    the renderers used."""

    pages: int
    candidate_pages: int
    #: Per page, the percentage of pixels changed by more than ``PIXEL_TOLERANCE``; 100 for a page whose size changed.
    changed_pixels: tuple[float, ...]
    #: Per page, the lowest SSIM of a tile with contrast (1.0 if none); -1.0 for a page whose size changed.
    min_tile_ssim: tuple[float, ...]
    #: Pages whose extracted text differs, as compared in the ``text`` mode of :func:`compare_pdfs`.
    text_changed: tuple[int, ...]
    renderers: tuple[str, ...] = ("pdfium",)

    def failing_pages(
        self, max_changed_pixels: float = MAX_CHANGED_PIXELS, min_tile_ssim: float | None = MIN_TILE_SSIM
    ) -> list[int]:
        """Pages with changed text, too many changed pixels, or a tile below ``min_tile_ssim`` (``None``: tiles not
        checked)."""
        looks = {n for n, v in enumerate(self.changed_pixels, 1) if v > max_changed_pixels}
        structure = set()
        if min_tile_ssim is not None:
            structure = {n for n, v in enumerate(self.min_tile_ssim, 1) if v < min_tile_ssim}
        return sorted(looks | structure | set(self.text_changed))

    def faithful(
        self, max_changed_pixels: float = MAX_CHANGED_PIXELS, min_tile_ssim: float | None = MIN_TILE_SSIM
    ) -> bool:
        """Same page count and no failing page."""
        return self.pages == self.candidate_pages and not self.failing_pages(max_changed_pixels, min_tile_ssim)


def _normalised_text(text: str, mode: str = "nfkc") -> str:
    if mode == "words":
        return re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def _tile_ssim(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """SSIM of each ``TILE``-px tile (rows, columns of tiles) of same-shaped grey arrays; NaN where neither has
    contrast (grey standard deviation under ``TILE_MIN_STD``). A partial tile at the right or bottom edge is left out.
    """
    rows, cols = x.shape[0] // TILE, x.shape[1] // TILE
    if not rows or not cols:
        return np.full((rows, cols), np.nan)
    h, w = rows * TILE, cols * TILE
    a = x[:h, :w].reshape(rows, TILE, cols, TILE).swapaxes(1, 2).reshape(-1, TILE * TILE)
    b = y[:h, :w].reshape(rows, TILE, cols, TILE).swapaxes(1, 2).reshape(-1, TILE * TILE)
    ma, mb, va, vb = a.mean(1), b.mean(1), a.var(1), b.var(1)
    cov = ((a - ma[:, None]) * (b - mb[:, None])).mean(1)
    ssim = ((2 * ma * mb + _SSIM_C1) * (2 * cov + _SSIM_C2)) / ((ma**2 + mb**2 + _SSIM_C1) * (va + vb + _SSIM_C2))
    keep = (va >= TILE_MIN_STD**2) | (vb >= TILE_MIN_STD**2)
    return np.where(keep, ssim, np.nan).reshape(rows, cols)


def _min_tile_ssim(grid: np.ndarray) -> float:
    """Lowest tile SSIM, rounded; 1.0 if no tile has contrast."""
    return round(float(np.nanmin(grid)), 3) if np.isfinite(grid).any() else 1.0


@dataclass(frozen=True, eq=False)
class PageDifferences:
    """Where one page of a candidate differs from its original, as one renderer sees it (:func:`page_differences`).
    Pixel and tile arrays are at ``COMPARE_DPI``, row 0 at the top of the page."""

    page: int
    renderer: str
    #: The rendered sizes differ by more than 2 px; ``changed`` and ``tile_ssim`` are then empty.
    size_changed: bool
    #: Per pixel, whether its grey value changed by more than ``PIXEL_TOLERANCE``.
    changed: np.ndarray
    #: SSIM per ``TILE``-px tile (row, column); NaN where the tile has no contrast and is not checked.
    tile_ssim: np.ndarray
    #: Extracted text of both pages, normalised as the check compares it.
    text_before: str
    text_after: str
    #: The stretches that differ, as :class:`difflib.SequenceMatcher` opcodes ``(tag, i1, i2, j1, j2)`` into
    #: ``text_before`` and ``text_after``.
    text_edits: tuple[tuple[str, int, int, int, int], ...]

    @property
    def changed_pixels(self) -> float:
        """Percentage of pixels changed, as in :attr:`PdfComparison.changed_pixels`."""
        return 100.0 if self.size_changed else round(float(self.changed.mean()) * 100, 2) if self.changed.size else 0.0

    @property
    def min_tile_ssim(self) -> float:
        """Lowest tile SSIM, as in :attr:`PdfComparison.min_tile_ssim`."""
        return -1.0 if self.size_changed else _min_tile_ssim(self.tile_ssim)

    def failing_tiles(self, min_tile_ssim: float = MIN_TILE_SSIM) -> list[tuple[int, int, float]]:
        """``(row, column, ssim)`` of the tiles under ``min_tile_ssim``, worst first."""
        rows, cols = np.nonzero(self.tile_ssim < min_tile_ssim)
        return sorted(
            ((int(r), int(c), round(float(self.tile_ssim[r, c]), 3)) for r, c in zip(rows, cols, strict=True)),
            key=lambda t: t[2],
        )


class _Pdfium:
    def __init__(self, data: bytes):
        import pypdfium2 as pdfium

        self.doc = pdfium.PdfDocument(data)

    def __len__(self):
        return len(self.doc)

    def grey(self, i: int) -> np.ndarray:
        image = self.doc[i].render(scale=COMPARE_DPI / 72, grayscale=True).to_pil().convert("L")
        return np.asarray(image, dtype=np.float64)

    def text(self, i: int) -> str:
        return self.doc[i].get_textpage().get_text_range()

    def close(self):
        self.doc.close()


class _Mupdf:
    def __init__(self, data: bytes):
        import pymupdf

        self.pymupdf = pymupdf
        self.doc = pymupdf.open(stream=data, filetype="pdf")

    def __len__(self):
        return len(self.doc)

    def grey(self, i: int) -> np.ndarray:
        pix = self.doc[i].get_pixmap(dpi=COMPARE_DPI, colorspace=self.pymupdf.csGRAY, alpha=False)
        return (
            np.frombuffer(pix.samples, dtype=np.uint8)
            .reshape(pix.height, pix.stride)[:, : pix.width]
            .astype(np.float64)
        )

    def text(self, i: int) -> str:
        return self.doc[i].get_text()

    def close(self):
        self.doc.close()


_ENGINES = {"pdfium": _Pdfium, "mupdf": _Mupdf}


def _measure_page(a, b, i: int, text: str) -> tuple[bool, str, str, np.ndarray | None, np.ndarray | None]:
    """Text before and after (normalised), whether they differ, and the change mask and tile SSIM grid of page ``i``
    (``None`` for both if the rendered sizes differ by more than 2 px)."""
    before, after = _normalised_text(a.text(i), text), _normalised_text(b.text(i), text)
    x, y = a.grey(i), b.grey(i)
    if abs(x.shape[0] - y.shape[0]) > 2 or abs(x.shape[1] - y.shape[1]) > 2:
        return before != after, before, after, None, None
    # a page of fractional size can render a pixel wider or taller: compare the area both cover
    rows, cols = min(x.shape[0], y.shape[0]), min(x.shape[1], y.shape[1])
    x, y = x[:rows, :cols], y[:rows, :cols]
    return before != after, before, after, np.abs(x - y) > PIXEL_TOLERANCE, _tile_ssim(x, y)


def _check_arguments(renderers: tuple[str, ...], text: str) -> None:
    unknown = set(renderers) - set(_ENGINES)
    if unknown or not renderers:
        raise ValueError(f"renderers must be some of {tuple(_ENGINES)}, got {renderers}")
    if text not in TEXT_MODES:
        raise ValueError(f"text must be one of {TEXT_MODES}, got {text!r}")


def compare_pdfs(
    original: PathLikeOrFile,
    candidate: PathLikeOrFile,
    *,
    renderers: tuple[str, ...] = ("pdfium",),
    text: str = "nfkc",
) -> PdfComparison:
    """Compare a candidate PDF with its original, page by page, with each of ``renderers`` (``"pdfium"``, and
    ``"mupdf"`` if PyMuPDF is installed). Per page, the worst value over the renderers counts. Extracted text is
    compared in one of ``TEXT_MODES``: ``"nfkc"`` (default) ignores whitespace and Unicode compatibility forms
    (ligatures and the like); ``"words"`` only collapses runs of whitespace.

    Raises
    ------
    pypdfium2.PdfiumError or a PyMuPDF error
        If a renderer cannot open either PDF.
    """
    _check_arguments(renderers, text)
    a_bytes, b_bytes = _read_bytes(original), _read_bytes(candidate)
    pages = candidate_pages = 0  # set by the first renderer; _check_arguments requires one
    changed: list[float] = []
    ssim: list[float] = []
    text_changed: set[int] = set()
    for name in renderers:
        a, b = _ENGINES[name](a_bytes), _ENGINES[name](b_bytes)
        try:
            pages, candidate_pages = len(a), len(b)
            for i in range(min(pages, candidate_pages)):
                differs, _, _, mask, grid = _measure_page(a, b, i, text)
                if differs:
                    text_changed.add(i + 1)
                if mask is None or grid is None:  # the page sizes differ
                    page_changed, page_ssim = 100.0, -1.0
                else:
                    page_changed = round(float(mask.mean()) * 100, 2)
                    page_ssim = _min_tile_ssim(grid)
                if i < len(changed):
                    changed[i], ssim[i] = max(changed[i], page_changed), min(ssim[i], page_ssim)
                else:
                    changed.append(page_changed)
                    ssim.append(page_ssim)
        finally:
            a.close()
            b.close()
    return PdfComparison(
        pages, candidate_pages, tuple(changed), tuple(ssim), tuple(sorted(text_changed)), tuple(renderers)
    )


def page_differences(
    original: PathLikeOrFile, candidate: PathLikeOrFile, page: int, *, renderer: str = "pdfium", text: str = "nfkc"
) -> PageDifferences:
    """Where page ``page`` (1-based) of ``candidate`` differs from the same page of ``original``, as ``renderer`` sees
    it: which pixels changed, each tile's SSIM, and the text edits. The same measures as :func:`compare_pdfs`, for
    one page and one renderer, with their locations.

    Raises
    ------
    ValueError
        If either PDF has no such page, or ``renderer`` or ``text`` is unknown.
    """
    import difflib

    _check_arguments((renderer,), text)
    a, b = _ENGINES[renderer](_read_bytes(original)), _ENGINES[renderer](_read_bytes(candidate))
    try:
        if not 1 <= page <= min(len(a), len(b)):
            raise ValueError(f"page {page} is not in both PDFs ({len(a)} and {len(b)} pages)")
        _, before, after, mask, grid = _measure_page(a, b, page - 1, text)
    finally:
        a.close()
        b.close()
    edits = difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    size_changed = mask is None or grid is None
    if mask is None or grid is None:
        mask, grid = np.zeros((0, 0), bool), np.full((0, 0), np.nan)
    return PageDifferences(
        page=page,
        renderer=renderer,
        size_changed=size_changed,
        changed=mask,
        tile_ssim=grid,
        text_before=before,
        text_after=after,
        text_edits=tuple(e for e in edits if e[0] != "equal"),
    )


# --- images (optional dependency: PyMuPDF) ---


def _pymupdf_available() -> bool:
    return importlib.util.find_spec("pymupdf") is not None


def _downsample_images(source: PathLikeOrFile, *, dpi: int = IMAGE_DPIS[0], quality: int = IMAGE_QUALITY) -> bytes:
    """Return the PDF with embedded images finer than ``dpi`` + 10 resampled to ``dpi``, as JPEG of ``quality``.

    Text and vector drawings are not touched, but PyMuPDF's image rewriting breaks some pages; check the result
    (:func:`shrink_pdf` does). Needs PyMuPDF (AGPL-3.0): ``pip install mmqc-utils[pymupdf]``.
    """
    try:
        import pymupdf
    except ImportError as exc:
        raise ImportError("_downsample_images needs PyMuPDF: pip install mmqc-utils[pymupdf]") from exc

    with pymupdf.open(stream=_read_bytes(source), filetype="pdf") as doc:
        doc.rewrite_images(dpi_threshold=dpi + 10, dpi_target=dpi, quality=quality)
        return doc.tobytes(garbage=3, deflate=True)


def _restore_pages(candidate: bytes, base: bytes, pages: Iterable[int]) -> bytes:
    """``candidate`` with the given pages (1-based) replaced by the same pages of ``base``."""
    import pymupdf

    with pymupdf.open(stream=candidate, filetype="pdf") as out, pymupdf.open(stream=base, filetype="pdf") as orig:
        for page in sorted(pages):  # replaced in place, so the other page numbers do not move
            out.delete_page(page - 1)
            out.insert_pdf(orig, from_page=page - 1, to_page=page - 1, start_at=page - 1)
        return out.tobytes(garbage=3, deflate=True)


# --- Ghostscript (opt-in) ---


def _run_gs(args: list[str], timeout: float, label: str) -> None:
    gs = shutil.which("gs")
    if not gs:
        raise PdfShrinkError("Ghostscript (gs) is not installed")
    try:
        subprocess.run([gs, *args], check=True, capture_output=True, timeout=timeout)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or b"").decode("utf-8", "replace").strip()
        raise PdfShrinkError(f"Ghostscript failed ({label}): {detail[:500]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise PdfShrinkError(f"Ghostscript timed out after {timeout} s ({label})") from exc


def _rasterise_graphics(
    source: PathLikeOrFile, *, dpi: int = RASTER_DPI, downscale: int = RASTER_DOWNSCALE, timeout: float = 300
) -> bytes:
    """Return the PDF with everything but its text as one bitmap per page, and the text laid back on top as text.

    dagskill's Ghostscript tier (cc7fc92e7), unchanged:

    1. Everything but the text (photos, vector drawings, shading) rendered at ``dpi`` and averaged down by
       ``downscale`` (``pdfimage24 -dFILTERTEXT``).
    2. The text alone, kept as text (``pdfwrite -dFILTERIMAGE -dFILTERVECTOR``).
    3. The text laid over the bitmap, page by page (PyMuPDF ``show_pdf_page(overlay=True)``).

    Shrinks vector-heavy PDFs that image downsampling cannot. Unchecked: on dagskill's 204 PDFs over 18 MB it
    changed the text or the look of 81. Needs Ghostscript and PyMuPDF (``mmqc-utils[pymupdf]``).

    Raises
    ------
    PdfShrinkError
        If Ghostscript is not installed, fails or times out (per step), or the two layers differ in page count.
    """
    try:
        import pymupdf
    except ImportError as exc:
        raise ImportError("_rasterise_graphics needs PyMuPDF: pip install mmqc-utils[pymupdf]") from exc

    with tempfile.TemporaryDirectory(prefix="mmqc-raster-") as tmp:
        src, background, text = Path(tmp) / "in.pdf", Path(tmp) / "background.pdf", Path(tmp) / "text.pdf"
        src.write_bytes(_read_bytes(source))
        steps = (
            (["-sDEVICE=pdfimage24", f"-r{dpi}", f"-dDownScaleFactor={downscale}", "-dFILTERTEXT"], background),
            (["-sDEVICE=pdfwrite", "-dFILTERIMAGE", "-dFILTERVECTOR"], text),
        )
        for switches, out in steps:
            _run_gs(
                ["-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", *switches, "-o", str(out), str(src)], timeout, switches[0]
            )
        with pymupdf.open(background) as doc, pymupdf.open(text) as words:
            if len(doc) != len(words):
                raise PdfShrinkError(f"{len(doc)} background pages but {len(words)} text pages")
            for number, page in enumerate(doc):
                if not words[number].get_contents():
                    continue  # a page without text
                try:
                    page.show_pdf_page(page.rect, words, number, overlay=True)
                except ValueError as error:  # PyMuPDF refuses a source page with nothing to show
                    if "empty" not in str(error).lower():
                        raise
            return doc.tobytes(garbage=3, deflate=True)


# --- the chain ---


@dataclass(frozen=True)
class ShrinkConfig:
    """What :func:`shrink_pdf` does. The steps run in this order, each only while the PDF is over the limit; a
    PDF within the limit is returned unchanged. Change a preset with :func:`dataclasses.replace`.
    """

    #: Step 1, lossless: :func:`_strip_private_data`, then every stream recompressed at Flate level 9.
    lossless: bool = True
    #: Step 2: :func:`_downsample_images` at each resolution in turn (empty: no image step). Needs PyMuPDF.
    image_dpis: tuple[int, ...] = IMAGE_DPIS
    image_quality: int = IMAGE_QUALITY
    #: Put back the pages a downsampled copy damaged (from step 1's copy) instead of rejecting the copy.
    restore_pages: bool = True
    #: Skip the image step when the images are less than half the reduction needed, and stop lowering the
    #: resolution when it saves less than 5% (PyMuPDF can take minutes on a PDF it cannot help).
    skip_hopeless_images: bool = True
    #: Step 3: :func:`_rasterise_graphics`, the last resort. Unchecked: its copy is returned as it comes, whatever
    #: its size. Needs Ghostscript.
    raster: bool = False
    raster_dpi: int = RASTER_DPI
    raster_downscale: int = RASTER_DOWNSCALE
    #: Seconds per Ghostscript run.
    ghostscript_timeout: float = 600
    #: The check (:func:`compare_pdfs`): renderers (MuPDF only if installed), text mode, limits. ``min_tile_ssim``
    #: ``None`` leaves out the tile measure.
    renderers: tuple[str, ...] = RENDERERS
    text: str = "nfkc"
    max_changed_pixels: float = MAX_CHANGED_PIXELS
    min_tile_ssim: float | None = MIN_TILE_SSIM


class Presets:
    """Ready-made :class:`ShrinkConfig` values for :func:`shrink_pdf`."""

    #: Lossless only: application private data removed, streams recompressed.
    LOSSLESS = ShrinkConfig(image_dpis=())
    #: Lossless, then images at 130, 100, 75 dpi with damaged pages put back; checked with PDFium and MuPDF.
    DEFAULT = ShrinkConfig()
    #: dagskill's ``shrink`` (cc7fc92e7): images at 130 dpi, kept only if the copy fits and passes dagskill's check
    #: (MuPDF, words, changed pixels); otherwise :func:`_rasterise_graphics`, unchecked. No lossless step.
    IMAGES_THEN_RASTER = ShrinkConfig(
        lossless=False,
        image_dpis=(130,),
        restore_pages=False,
        skip_hopeless_images=False,
        raster=True,
        ghostscript_timeout=300,
        renderers=("mupdf",),
        text="words",
        min_tile_ssim=None,
    )


@dataclass(frozen=True)
class ShrinkResult:
    """What :func:`shrink_pdf` returns."""

    #: The PDF to use. Check its size: it can still be over the limit.
    data: bytes
    #: The step that made it: ``"unchanged"``, ``"lossless"``, ``"images"`` or ``"raster"``.
    step: str
    #: Its check against the original; ``None`` for an unchanged, lossless or unchecked copy.
    comparison: PdfComparison | None = field(default=None, compare=False)


def _check(original: bytes, candidate: bytes, label: str, config: ShrinkConfig) -> PdfComparison | None:
    """The comparison, or ``None`` if a renderer cannot read one of the two."""
    renderers = tuple(r for r in config.renderers if r != "mupdf" or _pymupdf_available()) or ("pdfium",)
    try:
        return compare_pdfs(original, candidate, renderers=renderers, text=config.text)
    except Exception as exc:  # PDFium and PyMuPDF raise their own error types on unreadable input
        logger.warning("%s: cannot compare with the original: %s", label, exc)
        return None


def _faithful(comparison: PdfComparison | None, config: ShrinkConfig) -> bool:
    return comparison is not None and comparison.faithful(config.max_changed_pixels, config.min_tile_ssim)


def _image_bytes(data: bytes) -> int:
    """Encoded size of the image streams in a PDF."""
    import pikepdf
    from pikepdf import Stream

    with pikepdf.open(BytesIO(data)) as pdf:
        return sum(
            len(obj.read_raw_bytes())
            for obj in pdf.objects
            if isinstance(obj, Stream) and obj.stream_dict.get("/Subtype") == "/Image"
        )


def shrink_pdf(
    source: PathLikeOrFile, max_bytes: int = MAX_BYTES, *, preset: ShrinkConfig = Presets.DEFAULT
) -> ShrinkResult:
    """Reduce a PDF step by step, as ``preset`` says, until it is at most ``max_bytes``.

    1. A PDF within ``max_bytes`` is returned unchanged.
    2. ``lossless``: :func:`_strip_private_data`, then, if still over, every stream recompressed at Flate level 9.
    3. ``image_dpis``: :func:`_downsample_images` of step 2's copy (or of the original) at each resolution in turn,
       if PyMuPDF is installed. With ``restore_pages``, pages that fail the check are put back and the copy is
       checked again; without, a copy with a failing page is not used.
    4. ``raster``: :func:`_rasterise_graphics` of the same input, unchecked, returned as it comes.

    The check is :func:`compare_pdfs` with the preset's renderers, text mode and limits. Returns the first copy
    within ``max_bytes``, else the smallest copy that passed. A failing step (PyMuPDF or Ghostscript error, a copy a
    renderer cannot read) is logged and skipped.

    Examples
    --------
    >>> from mmqc_utils import Presets, shrink_pdf
    >>> result = shrink_pdf("big.pdf", preset=Presets.IMAGES_THEN_RASTER)  # doctest: +SKIP
    >>> result.step, len(result.data)  # doctest: +SKIP
    ('images', 14211025)
    """
    config = preset
    data = _read_bytes(source)
    if len(data) <= max_bytes:
        return ShrinkResult(data, "unchanged")
    base = data
    if config.lossless:
        base = _strip_private_data(data)
        if len(base) > max_bytes:
            recompressed = _recompress(base)
            if len(recompressed) < len(base):
                base = recompressed
        if len(base) >= len(data):
            base = data
    best = ShrinkResult(base, "lossless" if base is not data else "unchanged")
    if len(base) <= max_bytes:
        return best

    image_dpis = config.image_dpis
    if image_dpis and not _pymupdf_available():
        logger.info("Images not downsampled: PyMuPDF is not installed (pip install mmqc-utils[pymupdf])")
        image_dpis = ()
    if image_dpis and config.skip_hopeless_images and _image_bytes(base) < (len(base) - max_bytes) / 2:
        logger.info("Images not downsampled: they are less than half the reduction needed")
        image_dpis = ()
    previous = None
    for dpi in image_dpis:
        label = f"images at {dpi} dpi"
        try:
            candidate = _downsample_images(base, dpi=dpi, quality=config.image_quality)
        except Exception as exc:  # PyMuPDF raises its own error types on malformed input
            logger.warning("%s failed: %s", label, exc)
            break
        if config.skip_hopeless_images and previous is not None and len(candidate) > 0.95 * previous:
            logger.info("%s: saves less than 5%% over the previous resolution; stopping", label)
            break
        previous = len(candidate)
        comparison = _check(data, candidate, label, config)
        if comparison is None or comparison.pages != comparison.candidate_pages:
            continue
        failing = comparison.failing_pages(config.max_changed_pixels, config.min_tile_ssim)
        if failing:
            if not config.restore_pages:
                logger.info("%s: rejected, pages %s differ from the original", label, failing)
                continue
            logger.info("%s: putting back pages %s", label, failing)
            candidate = _restore_pages(candidate, base, failing)
            comparison = _check(data, candidate, label, config)
            if not _faithful(comparison, config):
                logger.warning("%s: rejected, still differs from the original after putting back pages", label)
                continue
        if len(candidate) < len(best.data):
            best = ShrinkResult(candidate, "images", comparison)
        if len(best.data) <= max_bytes:
            return best

    if config.raster:
        label = "rasterised graphics"
        try:
            candidate = _rasterise_graphics(
                base, dpi=config.raster_dpi, downscale=config.raster_downscale, timeout=config.ghostscript_timeout
            )
        except (PdfShrinkError, ImportError) as exc:
            logger.warning("%s failed: %s", label, exc)
            return best
        return ShrinkResult(candidate, "raster")
    return best


# --- helpers ---


def _as_stream(source: PathLikeOrFile):
    from io import BytesIO

    if isinstance(source, (str, Path)):
        return Path(source)
    return BytesIO(_read_bytes(source))


def _save(pdf) -> bytes:
    from io import BytesIO

    import pikepdf

    out = BytesIO()
    pdf.save(out, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()
