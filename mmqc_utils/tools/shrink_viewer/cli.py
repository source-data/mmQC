"""The shrink viewer's command line (``just shrink-viewer --help``)."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
from importlib.metadata import version
from pathlib import Path

from mmqc_utils import pdfs
from shrink_viewer import jobs, server


def default_cache() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "mmqc-utils" / "shrink-viewer"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="just shrink-viewer",
        description="Shrink every PDF in the folders given with each preset of shrink_pdf and each technique on its "
        "own (lossless, images-*, raster-*), in the background, and compare the copies with the "
        "original side by side in the browser. Serves on 127.0.0.1 only.",
    )
    p.add_argument("paths", nargs="+", type=Path, metavar="FOLDER", help="folders with PDFs (or PDF files)")
    p.add_argument("-r", "--recursive", action="store_true", help="also PDFs in subfolders")
    p.add_argument(
        "--cache",
        type=Path,
        default=default_cache(),
        help="where copies and results are kept (default: %(default)s); a PDF already there is not redone",
    )
    p.add_argument("--port", type=int, default=8765, help="default: %(default)s")
    p.add_argument(
        "--jobs",
        type=int,
        default=max(1, (os.cpu_count() or 2) // 2),
        help="PDFs worked on at once (default: %(default)s)",
    )
    p.add_argument(
        "--gs",
        action="append",
        metavar="PATH",
        help="a Ghostscript to make raster-* candidates with; repeat for several "
        "(default: gs on PATH, if any). The presets always use gs on PATH",
    )
    p.add_argument(
        "--max-bytes",
        type=int,
        default=pdfs.MAX_BYTES,
        help="the presets' size limit (default: %(default)s); a PDF within it comes back unchanged, "
        "so 0 makes every preset run all its steps",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    missing = [str(p) for p in args.paths if not p.exists()]
    if missing:
        parser().error(f"not found: {', '.join(missing)}")
    paths = [p.expanduser() for p in args.paths]
    if not jobs.find_pdfs(paths, args.recursive):
        deeper = 0 if args.recursive else len(jobs.find_pdfs(paths, recursive=True))
        parser().error(
            f"no PDFs in {', '.join(map(str, paths))}"
            + (f"; {deeper} in subfolders: add --recursive" if deeper else "")
        )

    ghostscripts = []
    for gs in args.gs or (["gs"] if shutil.which("gs") else []):
        try:
            label = jobs.ghostscript_label(gs)
        except ValueError as exc:
            parser().error(str(exc))
        if any(label == seen for seen, _ in ghostscripts):  # two of the same version: number them
            label = f"{label}-{len(ghostscripts) + 1}"
        ghostscripts.append((label, gs))
    plan = jobs.Plan(max_bytes=args.max_bytes, ghostscripts=tuple(ghostscripts))
    if not pdfs._pymupdf_available():
        print(
            "PyMuPDF is not installed (pip install mmqc-utils[pymupdf]): no images-* or raster-* candidates, "
            "PDFium only",
            file=sys.stderr,
        )

    cache = args.cache.expanduser() / version("mmqc-utils")
    cache.mkdir(parents=True, exist_ok=True)
    jobs.quiet_mupdf()  # the server's own renders; the workers do the same
    lib = server.Library(cache, plan)
    try:
        httpd = server.serve(lib, args.port)
    except OSError as exc:
        print(f"cannot listen on 127.0.0.1:{args.port}: {exc}", file=sys.stderr)
        return 1
    lib.start(paths, args.recursive, args.jobs)
    print(f"http://127.0.0.1:{args.port}/   (cache: {cache}; Ctrl-C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
