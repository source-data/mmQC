"""The shrink viewer: a development tool, not part of the mmqc-utils package. For the PDFs in some folders, every
preset of :func:`mmqc_utils.shrink_pdf` and every shrinking technique on its own, compared with the original side by
side in the browser.

Run ``just shrink-viewer FOLDER ...`` from ``mmqc_utils/`` (or ``uv run python tools/shrink_viewer FOLDER ...``); see
``--help``. Copies are made in the background and kept in a cache folder; the page fills in as they come. It uses
private helpers of :mod:`mmqc_utils.pdfs`, so it lives in this repository and is tested with it.
"""
