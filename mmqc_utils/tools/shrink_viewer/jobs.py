"""Making and measuring the copies the viewer shows, in a background process pool.

Per PDF, in ``CACHE/<mmqc-utils version>/<sha256 of the PDF>/``:

- ``result.json``: what is known so far, rewritten after every copy (the viewer reads it live): the original's size
  and bytes per page (:func:`page_bytes`), and per copy how it was made, its size, bytes per page and measures;
- ``<copy>.pdf`` (``preset-<copy>.pdf`` for a preset's) for every copy, except one identical to an earlier copy or
  the original (``same_as``).

Copies: the result of :func:`~mmqc_utils.shrink_pdf` with each preset in :class:`~mmqc_utils.Presets`, then the
candidates, each one technique applied to the whole lossless copy, nothing put back: ``lossless``,
``images-<dpi>`` and ``raster-<gs>``. Every copy is measured against the original
page by page, with each renderer separately (see :func:`measure`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from mmqc_utils import pdfs
from mmqc_utils.exceptions import PdfShrinkError

logger = logging.getLogger(__name__)

#: A copy's name: also its file name, so nothing else is allowed.
NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
#: Keys of a page (and of what it uses) that lead to other pages or to the document structure, not to its content.
NOT_CONTENT = {"/Parent", "/P", "/Dest", "/A", "/PA", "/B", "/StructParent", "/StructParents", "/Thumb"}


@dataclass(frozen=True)
class Plan:
    """What to make for every PDF."""

    max_bytes: int
    #: (label, command or path) per Ghostscript, e.g. ("gs10.07", "/opt/homebrew/bin/gs").
    ghostscripts: tuple[tuple[str, str], ...] = ()
    presets: tuple[str, ...] = field(default_factory=lambda: tuple(presets()))

    def renderers(self) -> tuple[str, ...]:
        return pdfs.RENDERERS if pdfs._pymupdf_available() else ("pdfium",)

    def copies(self) -> list[str]:
        """Every copy's name, in the order they are made."""
        names = list(self.presets) + ["lossless"]
        if pdfs._pymupdf_available():
            names += [f"images-{dpi}" for dpi in pdfs.IMAGE_DPIS]
            names += [f"raster-{label}" for label, _ in self.ghostscripts]
        return names


def presets() -> dict[str, pdfs.ShrinkConfig]:
    return {k: v for k, v in vars(pdfs.Presets).items() if isinstance(v, pdfs.ShrinkConfig)}


def ghostscript_label(gs: str) -> str:
    """``gs<version>``, e.g. ``gs10.07``, from ``gs --version``.

    Raises
    ------
    ValueError
        If ``gs`` is not an executable Ghostscript.
    """
    executable = shutil.which(gs)
    if not executable:
        raise ValueError(f"no Ghostscript at {gs}")
    try:
        version = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"{gs}: {exc}") from exc
    match = re.match(r"^(\d+)\.(\d+)", version)
    if not match:
        raise ValueError(f"{gs} --version said {version!r}")
    return f"gs{match[1]}.{match[2]}"


@contextmanager
def ghostscript_on_path(gs: str) -> Iterator[None]:
    """Make ``gs`` the Ghostscript that :mod:`mmqc_utils.pdfs` finds on ``PATH``: a temporary folder with a link
    named ``gs`` to it goes first on ``PATH``. For this process only, and only while one copy is made at a time (the
    worker processes do).

    Raises
    ------
    PdfShrinkError
        If ``gs`` is not found.
    """
    executable = shutil.which(gs)
    if not executable:
        raise PdfShrinkError(f"Ghostscript ({gs}) is not installed")
    old = os.environ.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="shrink-viewer-gs-") as tmp:
        os.symlink(Path(executable).resolve(), Path(tmp) / "gs")
        os.environ["PATH"] = f"{tmp}{os.pathsep}{old}"
        try:
            yield
        finally:
            os.environ["PATH"] = old


def rasterise_with(gs: str, data: bytes) -> bytes:
    """:func:`mmqc_utils.pdfs._rasterise_graphics` with the Ghostscript ``gs``."""
    with ghostscript_on_path(gs):
        return pdfs._rasterise_graphics(data)


def find_pdfs(paths: list[Path], recursive: bool) -> list[tuple[str, Path]]:
    """``(group, path)`` for every PDF: a file given, or one in a folder given (top level, or all levels with
    ``recursive``). The group is the folder given, plus the subfolder the PDF is in."""
    found = []
    for path in paths:
        if path.is_file():
            found.append((str(path.parent), path))
            continue
        files = path.rglob("*") if recursive else path.glob("*")
        for pdf in sorted(f for f in files if f.is_file() and f.suffix.lower() == ".pdf"):
            sub = pdf.parent.relative_to(path)
            found.append((str(path / sub) if str(sub) != "." else str(path), pdf))
    return found


def copy_file(folder: Path, name: str) -> Path:
    """Where copy ``name`` is kept. Presets get a prefix: file systems that ignore case (macOS) would otherwise take
    the preset ``LOSSLESS`` and the candidate ``lossless`` for the same file."""
    return folder / (f"preset-{name}.pdf" if name in presets() else f"{name}.pdf")


_FILE_ID = re.compile(rb"/ID\s*\[\s*<[0-9A-Fa-f]*>\s*<[0-9A-Fa-f]*>\s*\]")


def content_digest(data: bytes) -> str:
    """A digest of the PDF without its file identifier (``/ID``), which a PDF writer sets anew on every save: two
    copies with the same content get the same digest."""
    return hashlib.sha256(_FILE_ID.sub(b"", data)).hexdigest()


def cache_key(pdf: Path) -> str:
    digest = hashlib.sha256()
    with pdf.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()[:24]


#: At most this many distinct MuPDF messages are kept per step or page.
MAX_MESSAGES = 10


def quiet_mupdf() -> None:
    """Stop MuPDF printing its errors and warnings to stderr, where nothing says which PDF they come from; they are
    collected instead, for :func:`mupdf_messages`. Per process."""
    if pdfs._pymupdf_available():
        import pymupdf

        pymupdf.TOOLS.mupdf_display_errors(False)
        pymupdf.TOOLS.mupdf_display_warnings(False)


def mupdf_messages() -> list[str]:
    """MuPDF's errors and warnings since the last call, each once, at most ``MAX_MESSAGES``."""
    if not pdfs._pymupdf_available():
        return []
    import pymupdf

    lines = pymupdf.TOOLS.mupdf_warnings(reset=True).splitlines()
    return list(dict.fromkeys(line for line in lines if line and not line.startswith("... repeated")))[:MAX_MESSAGES]


def measure(original: bytes, copy: bytes, renderers: tuple[str, ...]) -> dict:
    """Per renderer, per page: changed pixels (%), the lowest tile SSIM, and the pages whose text differs, compared
    as the check does (``text_nfkc``), as dagskill does (``text_words``), and with reading order ignored
    (``text_chars``: the same characters, sorted). Pages beyond the shorter PDF are not measured. With MuPDF, also
    the messages it gave per page (``mupdf_messages``: page number to messages), for the original and the copy
    together."""
    out = {}
    for renderer in renderers:
        a, b = pdfs._ENGINES[renderer](original), pdfs._ENGINES[renderer](copy)
        try:
            row: dict = {
                "pages": [len(a), len(b)],
                "changed": [],
                "ssim": [],
                "text_nfkc": [],
                "text_words": [],
                "text_chars": [],
            }
            for i in range(min(len(a), len(b))):
                _, before, after, mask, grid = pdfs._measure_page(a, b, i, "nfkc")
                row["changed"].append(100.0 if mask is None else round(float(mask.mean()) * 100, 2))
                row["ssim"].append(-1.0 if grid is None else round(pdfs._min_tile_ssim(grid), 3))
                if before != after:
                    row["text_nfkc"].append(i + 1)
                if sorted(before) != sorted(after):
                    row["text_chars"].append(i + 1)
                if pdfs._normalised_text(a.text(i), "words") != pdfs._normalised_text(b.text(i), "words"):
                    row["text_words"].append(i + 1)
                if renderer == "mupdf" and (messages := mupdf_messages()):
                    row.setdefault("mupdf_messages", {})[str(i + 1)] = messages
            out[renderer] = row
        finally:
            a.close()
            b.close()
    return out


def page_bytes(path: Path) -> dict:
    """How many of the file's bytes each page takes: every object a page reaches (contents, resources, annotations,
    ``/PieceInfo`` …), an object shared by k pages counted 1/k to each. Object sizes are estimated (stream data plus
    the serialised dictionaries), then scaled so all objects add up to the file size; objects on no page (outline,
    structure tree) are left out, so the pages add up to a little less. Returns ``{"pages": [...], "file": n}``."""
    import pikepdf
    from pikepdf import Array, Dictionary, Name, Stream

    def size(o) -> int:
        if isinstance(o, Stream):
            return int(o.get("/Length", 0)) + len(o.stream_dict.unparse()) + 60
        return len(o.unparse()) + 40

    with pikepdf.open(path) as pdf:
        sizes: dict = {}
        uses = []
        for page in pdf.pages:
            root = node = page.obj
            resources = root.get("/Resources")
            while resources is None and "/Parent" in node:  # inherited resources
                node = node.Parent
                resources = node.get("/Resources")
            seen: set = set()
            stack = [v for k, v in root.items() if k not in NOT_CONTENT and k != "/Resources"] + [resources]
            while stack:
                o = stack.pop()
                if not isinstance(o, pikepdf.Object):  # None, and scalars pikepdf gives as Python values
                    continue
                if o.is_indirect:
                    if o.objgen in seen or (isinstance(o, Dictionary) and o.get("/Type") == Name.Page):
                        continue
                    seen.add(o.objgen)
                    if o.objgen not in sizes:
                        sizes[o.objgen] = size(o)
                if isinstance(o, (Dictionary, Stream)):
                    stack.extend(v for k, v in o.items() if k not in NOT_CONTENT)
                elif isinstance(o, Array):
                    stack.extend(o)
            uses.append(seen)
        rest = sum(
            size(o)
            for o in pdf.objects
            if isinstance(o, pikepdf.Object)  # indirect numbers come as Python ints: a few bytes, left out
            and o.objgen not in sizes
            and not (isinstance(o, Stream) and o.get("/Type") in (Name.ObjStm, Name.XRef))
        )
    count: dict = {}
    for seen in uses:
        for key in seen:
            count[key] = count.get(key, 0) + 1
    file_size = path.stat().st_size
    scale = file_size / max(sum(sizes.values()) + rest, 1)
    pages = [round(sum(sizes[k] / count[k] for k in seen) * scale) for seen in uses]
    return {"pages": pages, "file": file_size}


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)  # the server never reads half a file


def process(pdf: Path, folder: Path, plan: Plan) -> dict:
    """Make and measure every copy of ``pdf`` the plan names that ``folder`` does not have yet; copies that failed
    before are tried again. Returns the result."""
    folder.mkdir(parents=True, exist_ok=True)
    result_path = folder / "result.json"
    result = json.loads(result_path.read_text()) if result_path.is_file() else {}
    copies: dict = {k: v for k, v in result.get("copies", {}).items() if "error" not in v}
    original = pdf.read_bytes()
    result = {"bytes": len(original), "page_bytes": result.get("page_bytes") or _pages_of(pdf), "copies": copies}
    digests = {content_digest(original): "original"}
    for name, info in copies.items():
        if "same_as" not in info and copy_file(folder, name).is_file():
            digests[content_digest(copy_file(folder, name).read_bytes())] = name
            if "page_bytes" not in info:  # made by an earlier viewer
                info["page_bytes"] = _pages_of(copy_file(folder, name))

    made_base: dict[str, bytes] = {}

    def base() -> bytes:  # the candidates' input: step 1 of DEFAULT, made once, whatever the size
        if "lossless" not in made_base:
            stripped = pdfs._strip_private_data(original)
            recompressed = pdfs._recompress(stripped)
            made_base["lossless"] = recompressed if len(recompressed) < len(stripped) else stripped
        return made_base["lossless"]

    makers: dict[str, Callable[[], bytes | pdfs.ShrinkResult]] = {
        name: (lambda c=config: pdfs.shrink_pdf(original, plan.max_bytes, preset=c))
        for name, config in presets().items()
        if name in plan.presets
    }
    makers["lossless"] = base
    for dpi in pdfs.IMAGE_DPIS:
        makers[f"images-{dpi}"] = lambda d=dpi: pdfs._downsample_images(base(), dpi=d)
    for label, gs in plan.ghostscripts:
        makers[f"raster-{label}"] = lambda g=gs: rasterise_with(g, base())

    quiet_mupdf()
    for name in plan.copies():
        if name in copies:
            continue
        start = time.time()
        mupdf_messages()  # start afresh
        try:
            made = makers[name]()
            info: dict = {}
            if messages := mupdf_messages():  # while making the copy (PyMuPDF rewriting images, rasterising)
                info["mupdf_messages"] = messages
            if isinstance(made, pdfs.ShrinkResult):
                info["step"] = made.step
                info["preset_check"] = (
                    None if made.comparison is None else made.comparison.faithful(*_limits(presets()[name]))
                )
                made = made.data
            info.update(bytes=len(made), seconds=round(time.time() - start, 1))
            digest = content_digest(made)
            if digest in digests:
                info["same_as"] = digests[digest]
            else:
                copy_file(folder, name).write_bytes(made)
                digests[digest] = name
                info["measures"] = measure(original, made, plan.renderers())
                info["page_bytes"] = _pages_of(copy_file(folder, name))
            copies[name] = info
        except Exception as exc:  # recorded and shown; the other copies go on
            logger.warning("%s: %s failed: %s", pdf.name, name, exc)
            copies[name] = {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc(limit=3)}
        _write_json(result_path, result)
    _write_json(result_path, result)
    return result


def _pages_of(path: Path) -> list[int] | None:
    """The bytes each page takes (:func:`page_bytes`), or None if the PDF cannot be read that way."""
    try:
        return page_bytes(path)["pages"]
    except Exception as exc:  # pikepdf on a damaged file: the viewer does without
        logger.warning("%s: page bytes: %s", path, exc)
        return None


def _limits(config: pdfs.ShrinkConfig) -> tuple[float, float | None]:
    return config.max_changed_pixels, config.min_tile_ssim
