import json
import struct
from pathlib import Path
from uuid import uuid4, uuid5

import pytest

# The optional `content-metadata` extra; CI installs it, a plain dev environment skips.
pytest.importorskip("PIL")
pytest.importorskip("pypdf")

from PIL import ExifTags, Image  # noqa: E402
from PIL.TiffImagePlugin import IFDRational  # noqa: E402
from pypdf import PdfWriter  # noqa: E402
from pypdf.generic import NameObject  # noqa: E402

from yanantin.collector.semantic.content_metadata.transducer import (  # noqa: E402
    TRANSDUCER_ID, ContentMetadataObject, transduce,
)
from yanantin.recorder.storage.local.linux.normalize import NAMESPACE  # noqa: E402


@pytest.mark.parametrize("filename", ["missing.pdf", "text.pdf", "truncated.pdf", "garbage.jpg"])
def test_bad_file_records_section_error(tmp_path, filename):
    path = tmp_path / filename
    if filename == "truncated.pdf":
        writer = PdfWriter()
        writer.add_blank_page(10, 10)
        writer.write(path)
        path.write_bytes(path.read_bytes()[:60])
    elif filename != "missing.pdf":
        path.write_bytes(b"not a document or image")

    section = "open" if filename == "missing.pdf" else "parse"
    error = transduce(path, uuid4()).errors[section]
    kind, detail = error.split(": ", 1)
    assert kind.isidentifier() and detail


XMP = '<x:xmpmeta xmlns:x="adobe:ns:meta/"><!-- raw packet -->' \
      '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/></x:xmpmeta>'


@pytest.mark.parametrize("encrypted", [False, True])
def test_pdf_metadata(tmp_path, encrypted):
    path = tmp_path / "document.PDF"
    writer = PdfWriter()
    info = {"Producer": "fixture", "CustomKey": "custom value", "Title": "test title"}
    writer.add_metadata({f"/{key}": value for key, value in info.items()})
    writer.add_blank_page(10, 10)
    writer.add_blank_page(12, 12)
    writer.xmp_metadata = XMP.encode()
    stream = writer.root_object["/Metadata"]
    stream[NameObject("/Type")] = NameObject("/Metadata")
    stream[NameObject("/Subtype")] = NameObject("/XML")
    if encrypted:
        writer.encrypt(user_password="", owner_password="owner")
    writer.write(path)

    obj = transduce(path, uuid4())
    assert obj.format == "pdf"
    metadata = obj.metadata
    assert metadata["pdf_header"] == path.read_bytes().splitlines()[0].decode()
    assert metadata["encrypted"] is encrypted
    assert metadata["info"] == info
    assert metadata["page_count"] == 2
    assert "xmp" not in obj.errors, obj.errors
    assert metadata["xmp"] == XMP
    assert not obj.errors


def test_bad_xmp_preserves_info_and_pages(tmp_path):
    path = tmp_path / "broken-xmp.pdf"
    writer = PdfWriter()
    writer.add_blank_page(10, 10)
    writer.add_metadata({"/Title": "survives"})
    writer.xmp_metadata = b"<unclosed"
    writer.write(path)

    obj = transduce(path, uuid4())
    assert obj.metadata["xmp"] == "<unclosed"
    assert obj.errors == {}
    assert obj.metadata["info"]["Title"] == "survives"
    assert obj.metadata["page_count"] == 1


def test_pdf_without_metadata_stream_omits_xmp(tmp_path):
    path = tmp_path / "no-xmp.pdf"
    writer = PdfWriter()
    writer.add_blank_page(10, 10)
    writer.write(path)

    obj = transduce(path, uuid4())
    assert "xmp" not in obj.metadata
    assert obj.errors == {}
    assert obj.metadata["page_count"] == 1


def test_named_image_metadata_is_json_safe(tmp_path):
    path = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif.endian = "<"
    exif[271] = "Camera"
    exif[ExifTags.IFD.Exif] = {
        36867: "2026:01:02 03:04:05", 37500: b"maker", 37510: b"\xff",
        ExifTags.IFD.Interop: {1: "R98"},
    }
    exif[ExifTags.IFD.GPSInfo] = {2: (IFDRational(5, 2), IFDRational(0, 0), IFDRational(1))}
    # Pillow writes nested IFDs but omits IFD1. Append a one-tag thumbnail
    # directory and point IFD0's next-directory offset at it (TIFF-relative).
    block = bytearray(exif.tobytes())
    tag_count = struct.unpack_from("<H", block, 14)[0]
    struct.pack_into("<I", block, 16 + 12 * tag_count, len(block) - 6)
    block.extend(struct.pack("<HHHIII", 1, 274, 3, 1, 6, 0))
    Image.new("RGB", (3, 2)).save(path, exif=bytes(block))

    obj = transduce(path, uuid4())
    assert not obj.errors
    metadata = obj.metadata
    assert (metadata["image_format"], metadata["mode"], metadata["width"], metadata["height"]) == (
        "JPEG", "RGB", 3, 2,
    )
    assert "exif" not in metadata["info"]
    assert metadata["exif"]["Make"] == "Camera"
    assert metadata["exif_ifd"]["DateTimeOriginal"] == "2026:01:02 03:04:05"
    assert metadata["exif_ifd"]["MakerNote"] == {"utf8": "maker"}
    assert metadata["exif_ifd"]["UserComment"] == {"base64": "/w=="}
    assert metadata["gps"]["GPSLatitude"] == [[5, 2], [0, 0], [1, 1]]
    assert metadata["interop"]["InteropIndex"] == "R98"
    assert metadata["ifd1"]["Orientation"] == 6
    assert json.loads(json.dumps(obj.to_contribution_fields(), allow_nan=False))["metadata"] == metadata


def test_identity_open_fields_and_read_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = Path("original.png")
    Image.new("L", (2, 2)).save(target)
    link = Path("alias.png")
    link.symlink_to(target)
    before = target.read_bytes(), target.stat().st_mtime_ns
    source = uuid4()
    uri = link.absolute().as_uri()
    for _ in range(2):
        obj = transduce(link, source)
        assert not obj.errors
        assert obj.uri == uri
        assert obj.source == TRANSDUCER_ID and obj.storage_source == source
        assert obj.object_identifier == uuid5(NAMESPACE, f"{TRANSDUCER_ID}:{uri}")
    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    extended = ContentMetadataObject.model_validate({**obj.model_dump(), "custom": [1, 2]})
    assert extended.to_contribution_fields()["custom"] == [1, 2]
