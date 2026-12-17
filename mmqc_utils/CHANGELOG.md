# Changelog

All notable changes to this project will be documented here.

## [Unreleased]

### Added
- `references.normalize_reference`: one spelling for dashes, quotes, ligatures and whitespace in a reference string (port of VerifiCite's `normalize()`).
- `references.tei_raw_references`: a GROBID TEI's printed reference list (`raw_reference` notes), normalised, in order.
- `references.grobid_process_pdf`: one PDF to GROBID's TEI (`processFulltextDocument`), parameters pinned (`GROBID_PARAMS`: raw citations, no consolidation), server from `GROBID_URL`, with a record of the version, parameters and PDF SHA-256. Never uses a proxy; refuses a URL that is not plain http(s) to a host. No new dependency.
- `tei_raw_references` refuses a TEI that declares a DTD.
- `tei_raw_references(merge_fragments=True)`: an entry with no author and no date is joined to the entry before it (GROBID sometimes splits an entry mid-line, e.g. at `;`). Off by default.
- `normalize_reference` removes zero-width characters (U+200B, U+200C, U+200D, U+2060, U+FEFF), which NFKC keeps.

### Fixed
- `document_to_html` on a PDF no longer fails as a whole when pypdf cannot read one page (e.g. `LimitReachedError` on a dense vector figure): that page is read with PDFium instead, and if PDFium fails too it becomes the marker `[page N: text could not be extracted]`. Both cases are logged. Text on a page that neither reader can read is lost; the marker makes the gap visible.
  PDFium is opened once per document; its line-break hyphen (U+FFFE) becomes `-`. There is no cap on how many pages may fall back, since stopping would lose every reference; callers that convert untrusted uploads should bound time and memory around the whole conversion (e.g. a subprocess with a timeout). Logs name the page and the exception class, not the file.
  If PDFium cannot open the document, that is remembered and not retried for each page.
- `DocumentConversionError` no longer names the file in its message (manuscript file names can carry author names or IDs).

## [0.4.0] - 2026-12-17

### Changed (breaking)

- `shrink_pdf(source, max_bytes=18_000_000, *, preset=Presets.DEFAULT)` is now a chain of checked steps configured by `ShrinkConfig`, with `Presets` `LOSSLESS`, `DEFAULT` and `IMAGES_THEN_RASTER` (dagskill's `shrink`). It returns a `ShrinkResult` (`data`, `step`, `comparison`).
- Removed: `compress_to_bounded_pdf` (use `shrink_pdf(source, max_bytes).data`), the Ghostscript-only `shrink_pdf` of 0.3.6, and `PDF_PRESETS`.

### Added

- `compare_pdfs` / `PdfComparison`: page-by-page check of a shrunk copy against its original (text, changed pixels, tile structure; PDFium, and MuPDF if installed).
- `page_differences` / `PageDifferences`: where one page differs, with one renderer: the changed-pixel mask, the SSIM of every tile, and the text edits.
- Optional extra `mmqc-utils[pymupdf]` (AGPL-3.0) for image downsampling and rasterising.
- New dependency: `pikepdf`.

## [0.3.6] - 2026-12-15

### Added

- `shrink_pdf`: rewrite a PDF with Ghostscript at a `-dPDFSETTINGS` preset (default `/ebook`, images at 150 dpi).
- `compress_to_bounded_pdf`: return a PDF unchanged if it fits `max_bytes`, otherwise try `PDF_PRESETS` (`/printer`, `/ebook`, then `/screen`) and return the first result that fits, or the smallest one. `verify=True` skips rewrites that do not render like the original (PDFium, 40 dpi, `max_page_diff`).
- `PdfShrinkError` (a `MMQCUtilsError`): Ghostscript missing, failed, or timed out.
- Ghostscript is now a system requirement for these two functions.
- New dependencies: `pypdfium2` (rendering for `verify`) and `numpy` (previously only indirect, through `tifffile`).

### Fixed

- `postprocess_html` (and so `document_to_html`, since 0.3.4) turned the doctype into the text `html` at the start of the document, and dropped the delimiters of HTML comments: `str()` of a BeautifulSoup doctype or comment is its bare content. Doctypes and comments are now serialized with `output_ready()`.

## [0.3.5] - 2026-06-12

### Added
- Exception handling for malformed tiff files. These fail with the Wand conversion. A `tifffile` fallback implemented, imagemagick is still the main image reader.

## [0.3.4] - 2026-06-11

### Added

- `html_cleanup` module and `postprocess_html` to clean common pandoc HTML artifacts (br-only placeholders, empty elements, `<li><p>` wrapping, duplicate URL paragraphs); wired into `document_to_html` post-processing.

Related to changes added in 0.3.2.

## [0.3.3] - 2026-06-10

### Added

- `document_to_html`: option to produce standalone HTML for easier readability, correct display of unicode symbols in browser.

## [0.3.2] - 2026-06-10

### Added
- `document_to_html`: option to strip certain empty HTML tags (`li`, `ol`, `ul`) from the output, default `True`. Handles case of empty list items in place of tracked change (deletion) in .docx files.

## [0.3.1] - 2026-06-08

### Added
- match multiple quotes from the same source text: order-aware quote alignment to prevent multiple quotes from matching to the same span in the source text, if that span is repeated later in the source.

## [0.3.0] - 2026-05-11

### Added
- quote matching in & similarity to source text: find the best matching span(s) in the source text for a quote and provide a score for how literal the quote is.
- visualization of quote matching.

### Changed
- use stdlib HTMLParser in `compute_plain_text` instead of regex solution.

## [0.2.1] - 2026-05-11

### Added
- make wand imports lazy to avoid unnecessary ImageMagick dependency for users who don't need image processing features.

## [0.2.0] - 2026-05-08

### Added
- type hinting support: added `py.typed` marker for PEP 561 compliance

## [0.1.0] - 2026-05-07

### Added
- `document_to_html`: convert DOCX, RTF, ODT, TeX, and PDF files to HTML via pandoc (bundled through `pypandoc-binary`); PDF falls back to `pypdf` page-by-page text extraction
- `convert_to_bounded_jpeg`: rasterize and downscale images (TIFF, JPEG, PNG, GIF, WebP, PDF) to a bounded JPEG preview via ImageMagick/Wand
- `compress_to_bounded_jpeg`: wrapper around `convert_to_bounded_jpeg` that steps down JPEG quality and then halves the pixel dimension until the output fits within a byte-size budget
- `html_to_text` / `compute_plain_text`: strip HTML tags and collapse whitespace to plain text
- All public functions accept `Path`, `str`, `bytes`, `bytearray`, or `BinaryIO` as input
