"""PDF size reduction with Ghostscript."""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .exceptions import PdfShrinkError
from .images import PathLikeOrFile, _read_bytes

logger = logging.getLogger(__name__)

#: Ghostscript ``-dPDFSETTINGS`` presets tried by :func:`compress_to_bounded_pdf`, in order:
#: images downsampled to 300 dpi, then 150 dpi, then 72 dpi. Text and vector graphics are kept as they are.
#: A rewrite also drops duplicated and unused objects, which for bloated PDFs is most of the saving, so the
#: 300 dpi preset often suffices.
PDF_PRESETS = ("/printer", "/ebook", "/screen")

#: Resolution at which ``verify`` renders both PDFs, and the largest mean absolute grayscale difference
#: (0-255) a page may show. Measured on six merged manuscript PDFs (2026-12-15): harmless rewrites reached
#: 15.0 (colour and antialiasing shifts); a rewrite that dropped figure content showed 67.9.
VERIFY_DPI = 40
MAX_PAGE_DIFF = 30.0


def shrink_pdf(source: PathLikeOrFile, *, preset: str = "/ebook", timeout: float = 600) -> bytes:
    """Rewrite a PDF with Ghostscript's ``pdfwrite`` device at ``preset``.

    Rewriting also drops duplicated and unused objects, so a bloated PDF can shrink far more than its images alone
    would explain. The result may be larger than the input; callers that need a smaller file should compare sizes
    (as :func:`compress_to_bounded_pdf` does). Pages keep their orientation.

    Ghostscript can silently drop content from PDFs that break the specification; use
    ``compress_to_bounded_pdf(..., verify=True)`` to catch that.

    Parameters
    ----------
    source : PathLikeOrFile
        The PDF, as a file path, bytes or a file-like object.
    preset : str, optional
        A Ghostscript ``-dPDFSETTINGS`` value: ``/screen`` (72 dpi), ``/ebook`` (150 dpi), ``/printer`` (300 dpi),
        ``/prepress`` or ``/default``. Default is ``/ebook``.
    timeout : float, optional
        Seconds before Ghostscript is stopped. Default is 600.

    Raises
    ------
    PdfShrinkError
        If Ghostscript (``gs``) is not installed, fails, or times out.
    """
    data = _read_bytes(source)
    with tempfile.TemporaryDirectory(prefix="mmqc-shrink-") as tmp:
        src = Path(tmp) / "in.pdf"
        dest = Path(tmp) / "out.pdf"
        src.write_bytes(data)
        command = [
            "gs",
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.5",
            f"-dPDFSETTINGS={preset}",
            # /screen otherwise turns pages it guesses are landscape on their side.
            "-dAutoRotatePages=/None",
            "-dNOPAUSE",
            "-dBATCH",
            "-dQUIET",
            f"-sOutputFile={dest}",
            str(src),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=timeout)
        except FileNotFoundError as exc:
            raise PdfShrinkError("Ghostscript (gs) is not installed") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or b"").decode("utf-8", "replace").strip()
            raise PdfShrinkError(f"Ghostscript failed with {preset}: {detail[:500]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise PdfShrinkError(f"Ghostscript timed out after {timeout} s with {preset}") from exc
        if not dest.is_file():
            raise PdfShrinkError(f"Ghostscript wrote no output with {preset}")
        return dest.read_bytes()


def _render_gray(data: bytes) -> list[np.ndarray]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        return [
            np.asarray(pdf[i].render(scale=VERIFY_DPI / 72, grayscale=True).to_pil().convert("L"), dtype=float)
            for i in range(len(pdf))
        ]
    finally:
        pdf.close()


def _renders_match(original: bytes, candidate: bytes, *, max_page_diff: float = MAX_PAGE_DIFF) -> bool:
    """Whether ``candidate`` renders like ``original``: same pages, same sizes, each page within ``max_page_diff``.

    Both are rendered with PDFium, not Ghostscript: Ghostscript 10.0 draws some of its own rewrites wrongly
    (black backgrounds) although other renderers show them correctly. A PDF that PDFium cannot open never matches.
    """
    import pypdfium2 as pdfium

    try:
        before, after = _render_gray(original), _render_gray(candidate)
    except pdfium.PdfiumError as exc:
        logger.warning("Cannot render PDF to compare: %s", exc)
        return False
    if len(before) != len(after):
        logger.warning("Rewritten PDF has %d pages, original %d", len(after), len(before))
        return False
    for number, (a, b) in enumerate(zip(before, after, strict=True), 1):
        if a.shape != b.shape:
            logger.warning("Rewritten PDF page %d changed size", number)
            return False
        diff = float(np.abs(a - b).mean())
        if diff > max_page_diff:
            logger.warning("Rewritten PDF page %d differs from the original (%.1f > %.1f)", number, diff, max_page_diff)
            return False
    return True


def compress_to_bounded_pdf(
    source: PathLikeOrFile,
    max_bytes: int,
    *,
    presets: tuple[str, ...] = PDF_PRESETS,
    verify: bool = False,
    max_page_diff: float = MAX_PAGE_DIFF,
) -> bytes:
    """Return the PDF, shrunk with Ghostscript if needed, until it is at most ``max_bytes``.

    A PDF already within ``max_bytes`` is returned unchanged, without running Ghostscript. Otherwise each preset in
    ``presets`` is tried in turn on the original. Returns the smallest result achieved (possibly the original) even if
    ``max_bytes`` cannot be met, like :func:`mmqc_utils.compress_to_bounded_jpeg`.

    With ``verify``, a rewrite is used only if it renders like the original: same page count and sizes, and no page
    with a mean grayscale difference over ``max_page_diff`` at :data:`VERIFY_DPI`. Ghostscript can drop content from
    PDFs that break the specification without reporting an error (seen with 10.07 on figure pages written by iText).
    Verifying renders both PDFs with PDFium, a few seconds for a 50-page manuscript.

    Raises
    ------
    PdfShrinkError
        If Ghostscript is not installed, fails, or times out.
    """
    data = _read_bytes(source)
    if len(data) <= max_bytes:
        return data
    best = data
    for preset in presets:
        result = shrink_pdf(data, preset=preset)
        if len(result) >= len(best):
            continue
        if verify and not _renders_match(data, result, max_page_diff=max_page_diff):
            logger.warning("Ghostscript %s rewrite rejected: it does not render like the original", preset)
            continue
        best = result
        if len(best) <= max_bytes:
            break
    return best
