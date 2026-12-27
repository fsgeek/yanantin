import importlib.util
import json
from functools import partial
from pathlib import Path
from uuid import uuid4

import pytest

from yanantin.activity.backends.arango import ArangoDBActivityStreamStore
from yanantin.core.khipu import Khipu
from yanantin.core.registration import Registrar
from yanantin.core.storage_obfuscator import TransparentObfuscator
from yanantin.infra.config import ApachetaDBConfig
from yanantin.recorder.activity.msgraph import KINDS, land_run, register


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


def test_live_graph_landing(live_db, tmp_path, monkeypatch, capsys):
    """Both collectors register idempotently and land one body-free fact per raw line."""
    script = Path(__file__).resolve().parents[2] / "scripts" / "land_msgraph.py"
    spec = importlib.util.spec_from_file_location("land_msgraph", script)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    suffix = uuid4().hex
    facts = f"activity_facts_{suffix}"
    anchors = f"activity_anchors_{suffix}"
    catalog = f"ActivityRegistrants_{suffix}"
    cfg = ApachetaDBConfig()
    target = dict(host=cfg.host_url, db_name="apacheta_test", **cfg.get_test_credentials())
    store_factory = partial(ArangoDBActivityStreamStore, facts_collection=facts, anchors_collection=anchors)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(cli, "objects_params", lambda: target)
    monkeypatch.setattr(cli, "ArangoDBActivityStreamStore", store_factory)
    monkeypatch.setattr(cli, "ACTIVITY_REGISTRANTS", catalog)
    excluded = {"body": {"content": "Text A"}, "uniqueBody": {"content": "Text B"},
                "internetMessageHeaders": [{"name": "X-Example", "value": "A"}]}
    try:
        store = store_factory(**target)
        registrar = Registrar(db=live_db, khipu=Khipu(db=live_db, obfuscator=TransparentObfuscator()),
                              catalog_collection=catalog, name="Graph test", description="Synthetic runs")
        for kind, containers, items, key, container, fields in [
            ("mail", "folders.jsonl", "messages.jsonl", "mailFolderId",
             {"id": "f", "displayName": "Folder A"}, {"receivedDateTime": "2026-01-01T00:00:00Z"}),
            ("calendar", "calendars.jsonl", "events.jsonl", "calendarId",
             {"id": "c", "name": "Calendar A"}, {"start": {"dateTime": "2030-01-01T10:00:00", "timeZone": "UTC"}}),
        ]:
            provider = KINDS[kind]["provider"]
            register(registrar, kind)
            register(registrar, kind)
            assert registrar.lookup_by_identifier(provider) is not None
            runs = tmp_path / ".yanantin" / "collect" / f"msgraph-{kind}"
            run = runs / "20260102T000000Z"
            run.mkdir(parents=True)
            (run / containers).write_text(json.dumps(container) + "\n")
            rows = [{key: container["id"], "item": {
                "id": label, "subject": f"Subject {label}", "changeKey": "v1", **fields, **excluded}}
                    for label in ("A", "B")]
            (run / items).write_text("".join(json.dumps(row) + "\n" for row in rows))
            (run / "MANIFEST.json").write_text("{}")

            cli.main([kind])
            counts = json.loads((run / "LANDED.json").read_text())
            assert counts["stored"] == counts["items"] == len(rows)
            output = capsys.readouterr().out
            assert output.strip()
            assert all(token not in output for token in ("Subject", "Text A", "Text B", "X-Example"))
            assert store.count_facts(provider) == len(rows)
            assert land_run(store, runs, run, kind)["already_present"] == len(rows)
            assert store.count_facts(provider) == len(rows)
            landed = store.query_range(provider)
            assert {fact.data["item"]["id"] for fact in landed} == {"A", "B"}
            for fact in landed:
                assert excluded.keys().isdisjoint(fact.data["item"])
    finally:
        for name in (facts, anchors, catalog):
            if live_db.has_collection(name):
                live_db.delete_collection(name)
