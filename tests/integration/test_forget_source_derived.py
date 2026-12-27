"""Forgetting a source removes what was extracted from its files (2026-12-26).

Mindful forgetting means everything (Tony, 2026-12-01). Content metadata lands in its own
collection with an extracted_from edge into Objects; forgetting the Object must take the
metadata and every edge touching either, and leave other sources' records alone.
"""

import importlib.util
from pathlib import Path
from uuid import uuid4

import pytest

_spec = importlib.util.spec_from_file_location(
    "forget_source", Path(__file__).parents[2] / "scripts" / "forget_source.py")
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)


@pytest.fixture
def scratch():
    from yanantin.infra.config import ApachetaDBConfig, get_database

    cfg = ApachetaDBConfig()
    creds = cfg.get_test_credentials()
    try:
        db = get_database(host=cfg.host_url, db_name="apacheta_test",
                          username=creds["username"], password=creds["password"])
        db.collections()
    except Exception as exc:
        pytest.skip(f"apacheta_test unreachable: {exc!r}")
    tag = uuid4().hex[:8]
    names = {"objects": f"O_{tag}", "edges": f"R_{tag}", "meta": f"M_{tag}"}
    db.create_collection(names["objects"])
    db.create_collection(names["meta"])
    db.create_collection(names["edges"], edge=True)
    yield db, names
    for n in names.values():
        db.delete_collection(n, ignore_missing=True)


def test_forget_takes_extracted_records_and_their_edges(scratch):
    db, n = scratch
    o, m, r = (db.collection(n[k]) for k in ("objects", "meta", "edges"))
    o.insert_many([{"_key": "gone"}, {"_key": "kept"}, {"_key": "dir"}])
    m.insert_many([{"_key": "gone-meta"}, {"_key": "kept-meta"}])
    r.insert_many([
        {"_from": f"{n['meta']}/gone-meta", "_to": f"{n['objects']}/gone", "relation_type": "extracted_from"},
        {"_from": f"{n['meta']}/kept-meta", "_to": f"{n['objects']}/kept", "relation_type": "extracted_from"},
        {"_from": f"{n['objects']}/dir", "_to": f"{n['objects']}/gone", "relation_type": "contains"},
    ])
    deleted = {"objects": 0, "edges": 0}
    fs._remove(db, ["gone", "absent"], deleted, objects=n["objects"], edges=n["edges"])
    assert deleted == {"objects": 1, "edges": 2, "derived": 1}
    assert sorted(d["_key"] for d in o.all()) == ["dir", "kept"]
    assert [d["_key"] for d in m.all()] == ["kept-meta"]
    assert [(e["_from"], e["_to"]) for e in r.all()] == [(f"{n['meta']}/kept-meta", f"{n['objects']}/kept")]


def test_objects_with_nothing_extracted_still_forget(scratch):
    db, n = scratch
    db.collection(n["objects"]).insert({"_key": "plain"})
    deleted = {"objects": 0, "edges": 0}
    fs._remove(db, ["plain"], deleted, objects=n["objects"], edges=n["edges"])
    assert deleted == {"objects": 1, "edges": 0}
