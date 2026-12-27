"""Embedded-metadata transducer: a file's own metadata -> ContentMetadataObject.

The file says things about itself: a PDF's document info dictionary and XMP
packet, an image's EXIF. A file named by its hash is unfindable by name but
not by its embedded title. This transducer reads those headers (never page
content, never pixels) and keeps every field the file offers, under the
names the file uses.

Pattern (docs/superpowers/specs/2026-06-24-semantic-transducer-checksum-design.md):
transducer -> own collection -> provenance edge -> StorageObject. This module
is the transducer; recorder/semantic/content_metadata lands the objects and
the edge. Identity follows the storage normalizer's rule,
uuid5(NAMESPACE, f"{source}:{uri}"), with the transducer as the source, so
re-extracting a file replaces its object instead of adding one.

Never raises for a bad file. A missing, unreadable or malformed file yields an
object whose `errors` maps the failed section to "ExceptionType: message";
the sections that worked are kept. Read-only: one open(path, "rb") per file.

Needs the `content-metadata` extra (pypdf, pillow).
"""

from __future__ import annotations

import base64
import math
import numbers
import os
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO
from uuid import NAMESPACE_DNS, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field

from yanantin.recorder.storage.local.linux.normalize import NAMESPACE

TRANSDUCER_ID = uuid5(NAMESPACE_DNS, "yanantin.collector.semantic.content_metadata")

PDF_SUFFIXES = frozenset({".pdf"})


class ContentMetadataObject(BaseModel):
    """What one file says about itself, as observed by this transducer."""

    model_config = ConfigDict(extra="allow")  # the open lane — NEVER extra="forbid"

    object_identifier: UUID  # uuid5(NAMESPACE, f"{source}:{uri}")
    uri: str
    source: UUID  # the transducer — who observed the content
    storage_source: UUID  # the storage provider whose object this came from (edge target)
    observed_at: datetime
    format: str  # "pdf" or "image": which extractor ran
    file_size: int | None = None  # from fstat on the handle read, so a later
    file_modified: datetime | None = None  # landing can tell which version was read
    # Every field offered, keyed by the file's own names. JSON-safe values:
    # bytes become {"utf8": text} or {"base64": data}; EXIF rationals [num, den].
    metadata: dict[str, Any] = Field(default_factory=dict)
    errors: dict[str, str] = Field(default_factory=dict)  # section -> "Type: message"

    def to_contribution_fields(self) -> dict:
        return self.model_dump(mode="json")


def transduce(path: Path, storage_source: UUID) -> ContentMetadataObject:
    """Extract the embedded metadata of the file at `path`.

    `path` is made absolute (not resolved: symlinks keep their own uri, as in
    the linux collector) and its uri is path.as_uri(). Files with a .pdf
    suffix (any case) go to the PDF extractor; everything else to the image
    extractor, which sniffs the format itself. Never raises for a bad file.
    """
    path = Path(path).absolute()
    uri = path.as_uri()
    fmt = "pdf" if path.suffix.lower() in PDF_SUFFIXES else "image"
    obj = ContentMetadataObject(
        object_identifier=uuid5(NAMESPACE, f"{TRANSDUCER_ID}:{uri}"),
        uri=uri,
        source=TRANSDUCER_ID,
        storage_source=storage_source,
        observed_at=datetime.now(timezone.utc),
        format=fmt,
    )
    try:
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            obj.file_size = st.st_size
            obj.file_modified = datetime.fromtimestamp(st.st_mtime, timezone.utc)
            extract = _extract_pdf if fmt == "pdf" else _extract_image
            extract(f, obj.metadata, obj.errors)
    except Exception as exc:  # open/fstat/close failed: the file itself is the error
        obj.errors["open"] = _describe(exc)
    return obj


def _extract_pdf(f: BinaryIO, metadata: dict, errors: dict) -> None:
    """PDF header, encryption, the /Info dictionary (keys without the leading
    "/"), the raw XMP packet as text, and the page count. An encrypted file is
    tried with the empty password first, which opens owner-password-only PDFs."""
    from pypdf import PdfReader

    reader = _capture(errors, "parse", lambda: PdfReader(f, strict=False))
    if reader is None:
        return
    metadata["pdf_header"] = reader.pdf_header
    metadata["encrypted"] = reader.is_encrypted
    if reader.is_encrypted:
        result = _capture(errors, "decrypt", lambda: reader.decrypt(""))
        if result is not None:
            metadata["decrypt_empty_password"] = result.name
    info = _capture(errors, "info", lambda: _pdf_info(reader))
    if info is not None:
        metadata["info"] = info
    xmp = _capture(errors, "xmp", lambda: _pdf_xmp(reader))
    if xmp is not None:
        metadata["xmp"] = xmp
    pages = _capture(errors, "pages", lambda: len(reader.pages))
    if pages is not None:
        metadata["page_count"] = pages


def _pdf_info(reader) -> dict | None:
    info = reader.metadata
    if info is None:
        return None
    return {str(k).removeprefix("/"): _json_safe(info[k]) for k in info}


def _pdf_xmp(reader) -> str | None:
    """The catalog's /Metadata stream as text, unparsed: pypdf's xmp_metadata
    parses the XML first and drops a packet that is not well-formed."""
    stream = reader.trailer["/Root"].get("/Metadata")
    if stream is None:
        return None
    return stream.get_object().get_data().decode("utf-8", "replace")


def _extract_image(f: BinaryIO, metadata: dict, errors: dict) -> None:
    """Format, mode, pixel dimensions, every img.info entry except the raw EXIF
    block (it is parsed below, tag by tag), and every EXIF IFD Pillow offers:
    IFD0 as "exif", then "exif_ifd" (DateTimeOriginal and friends), "gps",
    "interop" and "ifd1" (thumbnail), each tag under its EXIF name (unknown
    tags under their number). Each IFD fails on its own."""
    from PIL import ExifTags, Image

    # Only headers are read, never pixels, so the decompression-bomb guard
    # (which refuses to even open very large images) protects nothing here.
    Image.MAX_IMAGE_PIXELS = None
    img = _capture(errors, "parse", lambda: Image.open(f))
    if img is None:
        return
    metadata["image_format"] = img.format
    metadata["mode"] = img.mode
    metadata["width"], metadata["height"] = img.size
    info = _capture(
        errors, "info",
        lambda: _json_safe({k: v for k, v in img.info.items() if k != "exif"}),
    )
    if info:
        metadata["info"] = info
    exif = _capture(errors, "exif", img.getexif)
    if exif is None:
        return
    ifd0 = _capture(errors, "exif", lambda: _named(exif, ExifTags.TAGS))
    if ifd0:
        metadata["exif"] = ifd0
    for ifd, name, table in (
        (ExifTags.IFD.Exif, "exif_ifd", ExifTags.TAGS),
        (ExifTags.IFD.GPSInfo, "gps", ExifTags.GPSTAGS),
        (ExifTags.IFD.Interop, "interop", ExifTags.TAGS),
        (ExifTags.IFD.IFD1, "ifd1", ExifTags.TAGS),
    ):
        tags = _capture(errors, name, lambda: _named(exif.get_ifd(ifd), table))
        if tags:
            metadata[name] = tags


def _named(tags, table: dict) -> dict:
    return {table.get(k, str(k)): _json_safe(v) for k, v in tags.items()}


def _json_safe(value: Any) -> Any:
    """A JSON-safe copy of an extracted value, losing nothing a reader needs:
    pypdf indirect objects are resolved; bytes become {"utf8": ...} when they
    decode, else {"base64": ...}; rationals become [numerator, denominator]
    (a zero denominator is legal in EXIF and would be NaN as a float);
    non-finite floats become strings; anything else unknown becomes str()."""
    get_object = getattr(value, "get_object", None)
    if get_object is not None:
        value = get_object()
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value) if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return str(value)
    if isinstance(value, bytes):
        try:
            return {"utf8": value.decode("utf-8")}
        except UnicodeDecodeError:
            return {"base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, numbers.Rational):
        return [int(value.numerator), int(value.denominator)]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return str(value)


def _capture(errors: dict, section: str, fn: Callable[[], Any]) -> Any:
    """fn(), or None with errors[section] recorded if it raised."""
    try:
        return fn()
    except Exception as exc:  # a malformed file is data, not a crash
        errors[section] = _describe(exc)
        return None


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"
