"""Document conversion helpers."""

from __future__ import annotations

import logging
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

import pypandoc
from bs4 import BeautifulSoup
from pypdf import PdfReader

from .exceptions import DocumentConversionError, UnsupportedDocumentFormatError
from .html_cleanup import postprocess_html as _cleanup_html

PathLikeOrFile = str | Path | bytes | bytearray | BinaryIO
_PANDOC_EXTENSIONS = {".docx", ".rtf", ".odt", ".tex"}
_ALLOWED_EXTENSIONS = _PANDOC_EXTENSIONS | {".pdf"}
logger = logging.getLogger(__name__)


def _materialize_source(
    source: PathLikeOrFile,
    input_format: str | None,
) -> tuple[Path, bool, str | None]:
    if isinstance(source, Path):
        return source, False, input_format or source.suffix.lower().lstrip(".")
    if isinstance(source, str):
        path = Path(source)
        return path, False, input_format or path.suffix.lower().lstrip(".")

    raw = bytes(source) if isinstance(source, (bytes, bytearray)) else source.read()
    suffix = f".{input_format.lower().lstrip('.')}" if input_format else ""
    handle = NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        handle.write(raw)
        handle.flush()
    finally:
        handle.close()
    return Path(handle.name), True, input_format


def _pdf_to_html(path: Path) -> str:
    html_content = ["<html><body>"]
    pdfium_doc: list = []  # PDFium's document, opened once, only if a page needs it
    try:
        with path.open("rb") as file_handle:
            reader = PdfReader(file_handle)
            for page_num, page in enumerate(reader.pages, start=1):
                try:
                    text = page.extract_text() or ""
                except Exception as exc:  # one bad page (e.g. pypdf's token limit on a vector figure) must not lose the rest
                    text = _pdfium_page_text(path, pdfium_doc, page_num, exc)
                if not text.strip():
                    continue
                text_html = escape(text).replace("\n", "<br/>")
                html_content.append(f"<div class='page' data-page='{page_num}'>")
                html_content.append(f"<p>{text_html}</p>")
                html_content.append("</div>")
    finally:
        for doc in pdfium_doc:
            if doc is not None:
                doc.close()
    html_content.append("</body></html>")
    return "\n".join(html_content)


def _pdfium_page_text(path: Path, pdfium_doc: list, page_num: int, exc: Exception) -> str:
    """The page's text via PDFium; a visible marker if that fails too. Logged either way.

    No cap on how many pages may fall back: stopping would lose every reference in the document.
    A time and memory bound for untrusted PDFs belongs to the caller, around the whole conversion.
    Logs name the page and the exception class only: manuscript file names can carry author names.
    """
    logger.warning("pypdf failed on page %d (%s); trying PDFium", page_num, type(exc).__name__)
    try:
        import pypdfium2 as pdfium

        if not pdfium_doc:
            pdfium_doc.append(None)  # remembered if the open fails: never retried page after page
            pdfium_doc[0] = pdfium.PdfDocument(str(path))
        if pdfium_doc[0] is None:
            raise RuntimeError("PDFium could not open the document")
        text = pdfium_doc[0][page_num - 1].get_textpage().get_text_range()
        # PDFium writes U+FFFE for a hyphen at a line break (cancer\ufffeassociated).
        return text.replace("\r\n", "\n").replace("\ufffe", "-")
    except Exception as exc2:
        logger.warning("PDFium failed on page %d too (%s)", page_num, type(exc2).__name__)
        return f"[page {page_num}: text could not be extracted]"


def _postprocess_html(html: str, strip_tags_if_empty: frozenset[str] = frozenset({"li", "ol", "ul"})) -> str:
    html = _cleanup_html(html)
    if len(strip_tags_if_empty) == 0:
        return html

    soup = BeautifulSoup(html, "html.parser")

    def do_strip(tag) -> bool:
        return (
            tag.name in strip_tags_if_empty  # only strip if the tag is in the specified set
            and (
                not tag.contents  # completely empty tag
                or len(tag.get_text(strip=True)) <= 0  # tag with only whitespace text
            )
        )

    for tag in soup.find_all(do_strip):
        tag.decompose()
    return str(soup)


def _postprocess_html_decorator(func):
    def wrapper(*args, post_process_html: bool = True, **kwargs) -> str:
        html = func(*args, **kwargs)
        if post_process_html:
            return _postprocess_html(html)
        return html

    return wrapper


@_postprocess_html_decorator
def document_to_html(
    source: PathLikeOrFile,
    *,
    input_format: str | None = None,
    standalone: bool = True,
) -> str:
    """Convert a supported document to HTML."""
    path, is_temporary, detected_format = _materialize_source(source, input_format)
    convert_file_kwargs = {}
    if standalone:
        convert_file_kwargs["extra_args"] = ["--embed-resources", "--standalone"]
    suffix = None
    try:
        suffix = f".{detected_format.lower().lstrip('.')}" if detected_format else path.suffix.lower()
        if suffix not in _ALLOWED_EXTENSIONS:
            raise UnsupportedDocumentFormatError(f"Unsupported document format: {suffix or '[unknown]'}")

        if suffix in _PANDOC_EXTENSIONS:
            result = pypandoc.convert_file(str(path), "html", format=suffix.lstrip("."), **convert_file_kwargs)
            return str(result) if result else ""

        try:
            result = pypandoc.convert_file(str(path), "html", format="pdf", **convert_file_kwargs)
            if result:
                return str(result)
        except Exception:
            pass
        return _pdf_to_html(path)
    except UnsupportedDocumentFormatError:
        raise
    except Exception as exc:
        raise DocumentConversionError(f"Failed to convert a {suffix or 'document'} document to HTML") from exc
    finally:
        if is_temporary:
            path.unlink(missing_ok=True)
