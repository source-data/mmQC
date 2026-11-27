"""Render an example's neutral input parts into one provider's vocabulary.

`Example` states what its content is without naming a provider; this module
is the only place that knows what Anthropic content blocks and OpenAI Chat
Completions parts look like. Keeping the translation here is what lets a new
example class be added without touching either driver, and a new driver
without touching `core/examples.py`.

The part vocabulary is closed on purpose -- ``text``, ``image`` and
``document``, nothing else. A new kind is a deliberate edit in three places
(the example class that emits it and both renderers) rather than something a
driver silently drops.

An image part either names a file, ``{"kind": "image", "path": str}``, or
carries its bytes, ``{"kind": "image", "media_type": str, "data": bytes}``.
The second is for an image the caller derived -- a figure converted for the
model -- which travels in the request and is never written into a runtime.

A document part is a PDF, named or carried the same way:
``{"kind": "document", "path": str}`` or
``{"kind": "document", "media_type": "application/pdf", "data": bytes}``.
It is sent as the file itself, and the provider reads it: Anthropic's API
gives the model each page's extracted text beside an image of the page
(platform.claude.com/docs/en/build-with-claude/pdf-support), and OpenAI's
does the same for a ``file`` part. Nothing is extracted on this side. Only
PDF is accepted, because it is the one document type both providers read.

Either way, :func:`image_fingerprints` records exactly what was sent.
"""

from __future__ import annotations

import base64
import hashlib
import io
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "document_bytes",
    "image_bytes",
    "image_fingerprints",
    "render_anthropic",
    "render_openai",
]

#: The one document type both providers read.
PDF = "application/pdf"


def _resolve(root: Path, relative: str) -> Path:
    """Resolve one part's path, refusing anything outside ``root``.

    A part comes from an example's own account of itself, but it addresses a
    file inside a sealed runtime, and the seal is only a seal if it is checked
    at the boundary rather than trusted.

    Raises:
        ValueError: If the path escapes ``root``.
        FileNotFoundError: If it names no file.
    """
    base = root.resolve()
    resolved = (base / relative).resolve()
    if resolved != base and base not in resolved.parents:
        raise ValueError(
            f"Input part path {relative!r} resolves outside {base}"
        )
    if not resolved.is_file():
        raise FileNotFoundError(f"Input part names no file: {resolved}")
    return resolved


def _part_bytes(
    part: Mapping[str, Any], root: Path, default_type: str
) -> Tuple[str, bytes]:
    """The media type and bytes of one image or document part, as sent.

    Raises:
        ValueError: If the part names neither a file nor bytes, or both, or
            carries bytes without a media type.
    """
    kind = part.get("kind")
    has_path, has_data = "path" in part, "data" in part
    if has_path == has_data:
        raise ValueError(
            f"an {kind} part names a file (`path`) or carries its bytes "
            f"(`data`), exactly one of the two; got {sorted(part)}"
        )
    if has_data:
        data, media_type = part["data"], part.get("media_type")
        if not isinstance(data, (bytes, bytearray)) or not media_type:
            raise ValueError(
                f"an {kind} part carrying `data` needs bytes and a `media_type`"
            )
        return media_type, bytes(data)
    path = _resolve(root, part["path"])
    media_type = mimetypes.guess_type(path.name)[0] or default_type
    return media_type, path.read_bytes()


def image_bytes(part: Mapping[str, Any], root: Path) -> Tuple[str, bytes]:
    """The media type and bytes of one image part, as they are sent.

    Raises:
        ValueError: If the part names neither a file nor bytes, or both, or
            carries bytes without a media type.
    """
    return _part_bytes(part, root, "image/png")


def document_bytes(part: Mapping[str, Any], root: Path) -> Tuple[str, bytes]:
    """The media type and bytes of one document part, as they are sent.

    Raises:
        ValueError: As :func:`image_bytes`, and if the document is not a PDF
            -- by its media type, or by its bytes, which must open with
            ``%PDF-``.
    """
    media_type, data = _part_bytes(part, root, PDF)
    if media_type != PDF:
        raise ValueError(
            f"a document part is a PDF ({PDF}); got {media_type!r}"
        )
    if not data.startswith(b"%PDF-"):
        raise ValueError("a document part's bytes do not open as a PDF")
    return media_type, data


def _image_payload(part: Mapping[str, Any], root: Path) -> Tuple[str, str]:
    """The media type and base64 payload of one image part."""
    media_type, data = image_bytes(part, root)
    return media_type, base64.b64encode(data).decode()


def _document_name(part: Mapping[str, Any], index: int) -> str:
    """The file name a document is sent under: its own, or one by position."""
    if "path" in part:
        return Path(part["path"]).name
    return f"document-{index}.pdf"


def image_fingerprints(
    parts: Sequence[Mapping[str, Any]], root: Path
) -> List[Dict[str, Any]]:
    """What each image or document sent to the model is, without keeping it.

    One entry per image or document part: its kind, its position among the
    parts, where it came from (a staged path, or ``inline``), media type,
    size, pixel dimensions (images only) and SHA-256 of the bytes sent. The
    hash is what makes a later re-conversion checkable: same source, same
    parameters, same hash, same image -- or not, if a library underneath has
    changed.
    """
    fingerprints = []
    for index, part in enumerate(parts):
        kind = part.get("kind")
        if kind == "image":
            media_type, data = image_bytes(part, root)
        elif kind == "document":
            media_type, data = document_bytes(part, root)
        else:
            continue
        entry = {
            "kind": kind,
            "part": index,
            "source": part.get("path", "inline"),
            "media_type": media_type,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        if kind == "image":
            entry["dimensions"] = _dimensions(data)
        fingerprints.append(entry)
    return fingerprints


def _dimensions(data: bytes) -> Optional[List[int]]:
    """Width and height, or None when the bytes do not decode as an image."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as image:
            return list(image.size)
    except Exception:
        return None


def render_anthropic(
    parts: Sequence[Mapping[str, Any]], root: Path
) -> List[Dict[str, Any]]:
    """Neutral parts to Anthropic content blocks.

    Args:
        parts: What an ``Example`` said its content is.
        root: The directory that ``image`` and ``document`` paths are
            relative to -- the runtime root, not the example store, because
            the runtime is what the session can reach. Parts carrying their
            bytes need none.
    """
    blocks: List[Dict[str, Any]] = []
    for part in parts:
        kind = part.get("kind")
        if kind == "text":
            blocks.append({"type": "text", "text": part["text"]})
        elif kind == "image":
            media_type, data = _image_payload(part, root)
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": data,
                    },
                }
            )
        elif kind == "document":
            media_type, data = document_bytes(part, root)
            blocks.append(
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": base64.b64encode(data).decode(),
                    },
                }
            )
        else:
            raise ValueError(f"unknown part kind {kind!r}")
    return blocks


def render_openai(
    parts: Sequence[Mapping[str, Any]], root: Path
) -> List[Dict[str, Any]]:
    """Neutral parts to OpenAI Chat Completions content parts.

    Args:
        parts: What an ``Example`` said its content is.
        root: The directory that ``image`` and ``document`` paths are
            relative to.
    """
    rendered: List[Dict[str, Any]] = []
    for index, part in enumerate(parts):
        kind = part.get("kind")
        if kind == "text":
            rendered.append({"type": "text", "text": part["text"]})
        elif kind == "image":
            media_type, data = _image_payload(part, root)
            rendered.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{media_type};base64,{data}"},
                }
            )
        elif kind == "document":
            media_type, data = document_bytes(part, root)
            payload = base64.b64encode(data).decode()
            rendered.append(
                {
                    "type": "file",
                    "file": {
                        "filename": _document_name(part, index),
                        "file_data": f"data:{media_type};base64,{payload}",
                    },
                }
            )
        else:
            raise ValueError(f"unknown part kind {kind!r}")
    return rendered
