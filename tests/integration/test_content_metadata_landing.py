import gzip
import json
from uuid import uuid4, uuid5

import pytest

pytest.importorskip("PIL")  # the optional `content-metadata` extra

from PIL import Image  # noqa: E402

from yanantin.collector.semantic.content_metadata.transducer import transduce  # noqa: E402
from yanantin.recorder.semantic.content_metadata.landing import (  # noqa: E402
    content_metadata_registrar, land_jsonl, register, storage_object_key, write_jsonl,
)
from yanantin.recorder.storage.local.linux.normalize import NAMESPACE  # noqa: E402


@pytest.fixture
def live_db():
    from yanantin.infra.config import ApachetaDBConfig, get_database

    cfg = ApachetaDBConfig()
    creds = cfg.get_test_credentials()
    try:
        db = get_database(host=cfg.host_url, db_name="apacheta_test",
                          username=creds["username"], password=creds["password"])
        db.collections()
    except Exception as exc:
        pytest.skip(f"apacheta_test unreachable: {exc!r}")
    return db


@pytest.mark.parametrize("extension", [".jsonl", ".jsonl.gz"])
def test_land_and_reland_observations(live_db, tmp_path, extension):
    source = uuid4()
    photo = tmp_path / "photo.png"
    Image.new("RGB", (4, 2)).save(photo)
    observations = [transduce(path, source) for path in (photo, tmp_path / "missing.pdf")]
    assert observations[0].metadata["width"] == 4
    assert observations[1].metadata == {} and "open" in observations[1].errors
    path = tmp_path / ("observations" + extension)
    assert write_jsonl(observations, path) == 2
    opener = gzip.open if extension.endswith(".gz") else open
    with opener(path, "rt") as stream:
        assert [json.loads(line) for line in stream] == [o.to_contribution_fields() for o in observations]

    suffix = uuid4().hex
    catalog, docs, edges, objects = [
        f"{prefix}_{suffix}" for prefix in ("SemanticRegistrants", "ContentMetadata", "Relationships", "Objects")
    ]
    try:
        targets = live_db.create_collection(objects)
        for obj in observations:
            key = str(uuid5(NAMESPACE, f"{source}:{obj.uri}"))
            assert storage_object_key(obj) == key
            targets.insert({"_key": key, "uri": obj.uri})

        registrar = content_metadata_registrar(live_db, catalog=catalog, collection=docs, edges=edges)
        register(registrar)
        register(registrar)
        for _ in range(2):
            land_jsonl(registrar, path, objects_collection=objects, chunk_size=1)
            assert live_db.collection(docs).count() == live_db.collection(edges).count() == 2
            for obj in observations:
                doc = live_db.collection(docs).get(str(obj.object_identifier))
                assert doc["metadata"] == obj.metadata
                assert doc["errors"] == obj.errors
                target = targets.get(storage_object_key(obj))
                rows = live_db.aql.execute(
                    "FOR v, e IN 1..1 OUTBOUND @start @@edges RETURN [v, e._to, e.relation_type]",
                    bind_vars={"start": doc["_id"], "@edges": edges},
                )
                assert list(rows) == [[target, target["_id"], "extracted_from"]]
    finally:
        for name in (edges, docs, objects, catalog):
            if live_db.has_collection(name):
                live_db.delete_collection(name)
