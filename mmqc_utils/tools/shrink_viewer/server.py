"""The viewer's HTTP server: localhost only. It serves the page, the list of PDFs with their results, and per page
renders, sizes and details. Only the PDFs found at start and their copies in the cache are served: a request names a
PDF by its cache key and a copy by a name listed in its result, never by a path."""

from __future__ import annotations

import base64
import io
import json
import logging
import threading
from collections import OrderedDict
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mmqc_utils import pdfs
from shrink_viewer import jobs

logger = logging.getLogger(__name__)

CONTEXT = 30  # characters of unchanged text shown around a text edit
#: Tiles sent to the page: those scoring under TILES_BELOW, worst first, at most MAX_TILES. The page filters further.
TILES_BELOW, MAX_TILES = 0.95, 400
RENDER_DPIS = range(50, 401)  # the page asks for a dpi matching its zoom
#: PDFium and MuPDF are not thread-safe: every render, size and detail is computed under this lock.
RENDER_LOCK = threading.Lock()


@dataclass(frozen=True)
class Doc:
    key: str
    name: str
    group: str
    path: Path


@dataclass
class Library:
    """The PDFs found, their cache folders, and the background jobs making their copies."""

    cache: Path
    plan: jobs.Plan
    docs: dict[str, Doc] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)  # key -> "queued", "done" or "failed: ..."
    lock: threading.Lock = field(default_factory=threading.Lock)

    def folder(self, key: str) -> Path:
        return self.cache / key

    def result(self, key: str) -> dict:
        try:
            return json.loads((self.folder(key) / "result.json").read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return {"copies": {}}

    def pdf_path(self, key: str, copy: str) -> Path | None:
        """The file of ``copy`` (``"original"`` or a name in the result), following ``same_as``."""
        doc = self.docs.get(key)
        if not doc:
            return None
        copies = self.result(key)["copies"]
        for _ in range(len(copies) + 1):
            if copy == "original":
                return doc.path if doc.path.is_file() else None
            info = copies.get(copy)
            if not info or "error" in info or not jobs.NAME.match(copy):
                return None
            if "same_as" not in info:
                path = jobs.copy_file(self.folder(key), copy)
                return path if path.is_file() else None
            copy = info["same_as"]
        return None

    def start(self, inputs: list[Path], recursive: bool, workers: int) -> threading.Thread:
        """Find the PDFs and queue their copies, in a background thread; returns the thread."""

        def run() -> None:
            pool = ProcessPoolExecutor(max_workers=workers, initializer=jobs.quiet_mupdf)
            for group, path in jobs.find_pdfs(inputs, recursive):
                try:
                    key = jobs.cache_key(path)
                except OSError as exc:
                    logger.warning("%s: cannot read: %s", path, exc)
                    continue
                with self.lock:
                    if key in self.docs:  # the same PDF twice
                        continue
                    self.docs[key] = Doc(key, path.name, group, path.resolve())
                    self.status[key] = "queued"
                future = pool.submit(jobs.process, path, self.folder(key), self.plan)
                future.add_done_callback(lambda f, k=key: self._done(k, f))
            pool.shutdown(wait=True)

        thread = threading.Thread(target=run, name="shrink-viewer-jobs", daemon=True)
        thread.start()
        return thread

    def _done(self, key: str, future: Future) -> None:
        exc = future.exception()
        self.status[key] = "done" if exc is None else f"failed: {type(exc).__name__}: {exc}"
        if exc is not None:
            logger.warning("%s: %s", self.docs[key].path, exc)

    def manifest(self) -> dict:
        names = self.plan.copies()
        out = []
        for doc in list(self.docs.values()):
            r = self.result(doc.key)
            out.append(
                {
                    "key": doc.key,
                    "name": doc.name,
                    "group": doc.group,
                    "bytes": doc.path.stat().st_size,
                    "status": self.status.get(doc.key, "queued"),
                    "page_bytes": r.get("page_bytes"),
                    "copies": r["copies"],
                }
            )
        return {
            "presets": list(self.plan.presets),
            "candidates": [n for n in names if n not in self.plan.presets],
            "renderers": list(self.plan.renderers()),
            "max_bytes": self.plan.max_bytes,
            "limits": {"pixels": pdfs.MAX_CHANGED_PIXELS, "ssim": pdfs.MIN_TILE_SSIM, "tile": pdfs.TILE},
            "docs": out,
        }


# --- per page ---


class _OpenDocs:
    """The last few documents opened per renderer, so a page render does not reopen a large PDF."""

    def __init__(self, size: int = 8):
        self.size, self.docs = size, OrderedDict()

    def get(self, path: Path, renderer: str):
        key = (str(path), path.stat().st_mtime_ns, renderer)
        if key in self.docs:
            self.docs.move_to_end(key)
            return self.docs[key]
        if renderer == "mupdf":
            import pymupdf

            doc = pymupdf.open(path)
        else:
            import pypdfium2 as pdfium

            doc = pdfium.PdfDocument(str(path))
        self.docs[key] = doc
        while len(self.docs) > self.size:
            self.docs.popitem(last=False)[1].close()
        return doc


_open = _OpenDocs()


def render(path: Path, page: int, renderer: str, dpi: int) -> bytes:
    """One page as the renderer draws it, in colour (the check compares grey at 100 dpi), as PNG."""
    doc = _open.get(path, renderer)
    if not 1 <= page <= len(doc):
        raise ValueError(f"no page {page}")
    if renderer == "mupdf":
        return doc[page - 1].get_pixmap(dpi=dpi, alpha=False).tobytes("png")
    buffer = io.BytesIO()
    doc[page - 1].render(scale=dpi / 72).to_pil().save(buffer, "PNG")
    return buffer.getvalue()


def page_sizes(path: Path) -> list[list[float]]:
    """``[width, height]`` of every page, in points."""
    doc = _open.get(path, "pdfium")
    return [[round(w, 1), round(h, 1)] for w, h in (doc.get_page_size(i) for i in range(len(doc)))]


@lru_cache(maxsize=256)
def details(original: Path, copy: Path, page: int, renderer: str) -> bytes:
    """Where the page differs: the changed pixels as a PNG mask, the tiles under ``TILES_BELOW``, the text edits."""
    import numpy as np
    from PIL import Image

    d = pdfs.page_differences(original, copy, page, renderer=renderer)
    out: dict = {
        "renderer": renderer,
        "size_changed": d.size_changed,
        "changed_pixels": d.changed_pixels,
        "min_tile_ssim": d.min_tile_ssim,
        "tile": pdfs.TILE,
    }
    if not d.size_changed:
        height, width = d.changed.shape
        rgba = np.zeros((height, width, 4), np.uint8)
        rgba[d.changed] = (230, 30, 30, 255)  # the page sets the opacity
        buffer = io.BytesIO()
        Image.fromarray(rgba, "RGBA").save(buffer, "PNG", optimize=True)
        grid = d.tile_ssim
        order = np.argsort(np.where(np.isnan(grid), np.inf, grid), axis=None)[:MAX_TILES]  # worst first
        worst = [
            (int(r), int(c), round(float(grid[r, c]), 3))
            for r, c in zip(*np.unravel_index(order, grid.shape), strict=True)
            if grid[r, c] < TILES_BELOW
        ]
        out.update(
            width=width,
            height=height,
            mask="data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode(),
            tiles=[{"row": r, "col": c, "ssim": v, "failing": v < pdfs.MIN_TILE_SSIM} for r, c, v in worst],
        )
    edits = [
        {
            "before": d.text_before[i1:i2],
            "after": d.text_after[j1:j2],
            "left": d.text_before[max(0, i1 - CONTEXT) : i1],
            "right": d.text_before[i2 : i2 + CONTEXT],
        }
        for _, i1, i2, j1, j2 in d.text_edits[:60]
    ]
    out.update(text_edits=edits, more_text_edits=max(0, len(d.text_edits) - 60))
    return json.dumps(out).encode()


@lru_cache(maxsize=64)
def page_bytes(path: Path, mtime: int) -> bytes:
    """:func:`jobs.page_bytes` as JSON, for a copy whose result does not have it yet."""
    return json.dumps(jobs.page_bytes(path)).encode()


# --- HTTP ---


def make_handler(lib: Library) -> type[BaseHTTPRequestHandler]:
    viewer = Path(__file__).with_name("viewer.html")

    class Handler(BaseHTTPRequestHandler):
        def send(self, body: bytes, kind: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 (the name BaseHTTPRequestHandler calls)
            parts = self.path.split("?")[0].strip("/").split("/")
            try:
                body = self.route(parts)
            except ValueError as exc:
                return self.send(json.dumps({"error": str(exc)}).encode(), "application/json", 400)
            if body is None:
                return self.send(b"not found", "text/plain", 404)
            self.send(*body)

        def route(self, parts: list[str]) -> tuple[bytes, str] | None:
            if parts == [""]:
                return viewer.read_bytes(), "text/html; charset=utf-8"
            if parts == ["manifest.json"]:
                return json.dumps(lib.manifest()).encode(), "application/json"
            if len(parts) < 3:
                return None
            kind, key, copy, rest = parts[0], parts[1], parts[2], parts[3:]
            path = lib.pdf_path(key, copy)
            if path is None:
                return None
            if kind == "pdf" and not rest:
                return path.read_bytes(), "application/pdf"
            if kind == "pagesizes" and not rest:
                with RENDER_LOCK:
                    return json.dumps(page_sizes(path)).encode(), "application/json"
            if kind == "pagebytes" and not rest:
                return page_bytes(path, path.stat().st_mtime_ns), "application/json"
            renderers = lib.plan.renderers()
            if (
                kind == "render"
                and len(rest) == 3
                and rest[0].isdigit()
                and rest[1] in renderers
                and rest[2].isdigit()
                and int(rest[2]) in RENDER_DPIS
            ):
                with RENDER_LOCK:
                    png = render(path, int(rest[0]), rest[1], int(rest[2]))
                    self.report(key, copy, rest[0])
                    return png, "image/png"
            if (
                kind == "details"
                and copy != "original"
                and len(rest) == 2
                and rest[0].isdigit()
                and rest[1] in renderers
            ):
                original = lib.pdf_path(key, "original")
                if original is None:
                    return None
                with RENDER_LOCK:
                    body = details(original, path, int(rest[0]), rest[1])
                    self.report(key, copy, rest[0], "comparing with the original")
                    return body, "application/json"
            return None

        def report(self, key: str, copy: str, page: str, doing: str = "drawing") -> None:
            """Log MuPDF's messages from the last render, with where they come from."""
            if messages := jobs.mupdf_messages():
                logger.warning(
                    "%s, %s, page %s (%s): MuPDF: %s", lib.docs[key].name, copy, page, doing, "; ".join(messages)
                )

        def log_message(self, format: str, *args) -> None:  # noqa: A002 (the base class's name)
            pass

    return Handler


def serve(lib: Library, port: int) -> ThreadingHTTPServer:
    """The server, bound to 127.0.0.1; call ``serve_forever()`` on it."""

    class Server(ThreadingHTTPServer):
        request_queue_size = 128  # the default 5 resets connections when a page asks for many renders at once
        daemon_threads = True

    return Server(("127.0.0.1", port), make_handler(lib))
