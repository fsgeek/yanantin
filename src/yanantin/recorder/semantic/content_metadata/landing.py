"""Land ContentMetadataObjects: own collection + provenance edge to the StorageObject.

The second caller of the mechanism the storage spine proved
(docs/superpowers/specs/2026-06-24-semantic-transducer-checksum-design.md §2.6):
a Registrar owning the ContentMetadata collection and sharing the
Relationships edge collection. Each object lands keyed by its
object_identifier (re-extraction replaces in place), and one edge
ContentMetadata/<key> -extracted_from-> Objects/<uuid5(NAMESPACE,
f"{storage_source}:{uri}")> points at the exact StorageObject the linux
normalizer keyed for that file (§2.5: the transducer points at what it observed).

The JSONL is the retained raw and the restart point, as in the storage
landing: extraction writes it (on any machine), landing reads it back here.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from uuid import NAMESPACE_DNS, uuid5

from arango.database import StandardDatabase

from yanantin.collector.semantic.content_metadata.transducer import (
    TRANSDUCER_ID,
    ContentMetadataObject,
)
from yanantin.core.contribution import ContributionTarget
from yanantin.core.khipu import Khipu
from yanantin.core.registration import Registrar
from yanantin.core.storage_obfuscator import TransparentObfuscator
from yanantin.recorder.storage.local.linux.batch_landing import (
    BatchLandingRunReport,
    _open_maybe_gzip,
)
from yanantin.recorder.storage.local.linux.normalize import NAMESPACE
from yanantin.recorder.storage.objects_definition import (
    STORAGE_OBJECTS,
    STORAGE_RELATIONSHIPS,
)

CONTENT_METADATA = "ContentMetadata"
# Not StorageRegistrants: find names machines from that catalog's registrants.
SEMANTIC_REGISTRANTS = "SemanticRegistrants"
EXTRACTED_FROM = "extracted_from"
RECORDER_ID = uuid5(NAMESPACE_DNS, "yanantin.recorder.semantic.content_metadata")

CONTRIBUTES_TO: tuple[ContributionTarget, ...] = (
    ContributionTarget(name=CONTENT_METADATA, kind="doc", naming="well_known"),
    ContributionTarget(name=STORAGE_RELATIONSHIPS, kind="edge", naming="well_known"),
)


def content_metadata_registrar(
    db: StandardDatabase,
    *,
    catalog: str = SEMANTIC_REGISTRANTS,
    collection: str = CONTENT_METADATA,
    edges: str = STORAGE_RELATIONSHIPS,
) -> Registrar:
    """The Registrar owning `collection` and sharing `edges`, transparent names
    (arango-objects stores semantic names). Overrides exist for test isolation."""
    obfuscator = TransparentObfuscator()
    return Registrar(
        db=db,
        khipu=Khipu(db=db, obfuscator=obfuscator),
        catalog_collection=catalog,
        name="content-metadata landing",
        description="embedded file metadata (PDF info/XMP, image EXIF)",
        obfuscator=obfuscator,
        owned_collection=collection,
        owned_edge_collection=edges,
    )


def register(registrar: Registrar) -> None:
    """Register the recorder (with its contributes_to) and the transducer (by
    proxy), each only if absent: registrations are immutable, so a second
    landing must not try to register again."""
    if registrar.lookup_by_identifier(RECORDER_ID) is None:
        registrar.register(
            registrant_id=RECORDER_ID,
            registrant_name="content-metadata recorder",
            registrant_kind="provider",
            description="records embedded file metadata into ContentMetadata",
            contributes_to=[t.model_dump(mode="json") for t in CONTRIBUTES_TO],
        )
    if registrar.lookup_by_identifier(TRANSDUCER_ID) is None:
        registrar.register(
            registrant_id=TRANSDUCER_ID,
            registrant_name="content-metadata transducer",
            registrant_kind="provider",
            description="reads PDF document info + XMP and image EXIF",
            contributes_to=[],
        )


def storage_object_key(obj: ContentMetadataObject) -> str:
    """The Objects _key of the StorageObject this observation came from: the
    linux normalizer's identity rule, uuid5(NAMESPACE, f"{source}:{uri}")."""
    return str(uuid5(NAMESPACE, f"{obj.storage_source}:{obj.uri}"))


def write_jsonl(objects: Iterable[ContentMetadataObject], path: Path) -> int:
    """Stream objects to JSONL (gzipped when the path ends .gz); return the count."""
    count = 0
    with _open_maybe_gzip(path, "w") as sink:
        for obj in objects:
            sink.write(obj.model_dump_json() + "\n")
            count += 1
    return count


def read_jsonl(path: Path) -> Iterator[ContentMetadataObject]:
    with _open_maybe_gzip(path, "r") as source:
        for line in source:
            if line.strip():
                yield ContentMetadataObject.model_validate_json(line)


def land_jsonl(
    registrar: Registrar,
    jsonl_path: Path,
    *,
    objects_collection: str = STORAGE_OBJECTS,
    chunk_size: int = 10_000,
) -> BatchLandingRunReport:
    """Land every object in the JSONL (errors included: a failed extraction is
    an observation too) plus its extracted_from edge, chunk by chunk through
    the Registrar batch APIs. Relanding is idempotent: keys are identities."""
    owned = registrar.owned_collection_name
    real = 0
    landed = 0
    started = time.monotonic()
    docs: list[dict] = []
    edges: list[dict] = []

    def _flush() -> None:
        nonlocal landed
        if docs:
            landed += registrar.contribute_many(TRANSDUCER_ID, docs, chunk_size=chunk_size)
            docs.clear()
        if edges:
            landed += registrar.contribute_edge_many(RECORDER_ID, edges, chunk_size=chunk_size)
            edges.clear()

    for obj in read_jsonl(jsonl_path):
        key = str(obj.object_identifier)
        docs.append({"_key": key, **obj.to_contribution_fields()})
        edges.append(
            {
                "from_ref": f"{owned}/{key}",
                "to_ref": f"{objects_collection}/{storage_object_key(obj)}",
                "relation_type": EXTRACTED_FROM,
            }
        )
        real += 2
        if len(docs) >= chunk_size:
            _flush()
    _flush()

    elapsed = time.monotonic() - started
    return BatchLandingRunReport(
        real_doc_count=real,
        landed_doc_count=landed,
        landing_elapsed_seconds=elapsed,
        landing_docs_per_second=(landed / elapsed) if elapsed > 0 else 0.0,
        jsonl_path=str(jsonl_path),
    )
