"""Reusable conversion utilities for MMQC projects."""

from .documents import document_to_html
from .html_cleanup import postprocess_html
from .images import compress_to_bounded_jpeg, convert_to_bounded_jpeg
from .pdfs import PDF_PRESETS, compress_to_bounded_pdf, shrink_pdf
from .quote import (
    AlignmentGap,
    AlignmentStatus,
    CharInterval,
    QuoteAlignment,
    align_quote,
    align_quotes,
    render_alignment_view,
    render_coverage_view,
)
from .references import (
    GROBID_PARAMS,
    grobid_process_pdf,
    normalize_reference,
    tei_raw_references,
)
from .text import compute_plain_text, html_to_text

__all__ = [
    "GROBID_PARAMS",
    "PDF_PRESETS",
    "AlignmentGap",
    "AlignmentStatus",
    "CharInterval",
    "QuoteAlignment",
    "align_quote",
    "align_quotes",
    "compress_to_bounded_jpeg",
    "compress_to_bounded_pdf",
    "compute_plain_text",
    "convert_to_bounded_jpeg",
    "grobid_process_pdf",
    "document_to_html",
    "html_to_text",
    "normalize_reference",
    "postprocess_html",
    "render_alignment_view",
    "render_coverage_view",
    "tei_raw_references",
    "shrink_pdf",
]
