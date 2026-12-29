import hashlib
import json
from datetime import datetime, timedelta
from uuid import uuid5

from yanantin.activity.backends.memory import InMemoryActivityStreamStore
from yanantin.find import REGISTRANTS
from yanantin.recorder.activity.msgraph import ACTIVITY_REGISTRANTS, KINDS, land_run, pending_runs


FIRST = "20260101T010203Z"
SECOND = "20260102T010203Z"
RECEIVED = "2025-12-02T10:00:00+00:00"
SENT = "2025-12-01T09:00:00+00:00"
BODY_FIELDS = {"body": {"content": "Text A"}, "uniqueBody": {"content": "Text B"},
               "internetMessageHeaders": [{"name": "X-Example", "value": "A"}]}


def write_run(root, name, files):
    run = root / name
    run.mkdir(parents=True)
    for filename, rows in files.items():
        (run / filename).write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
    (run / "MANIFEST.json").write_text("{}")
    return run


def check_source(fact, run, filename, number, observed):
    line = (run / filename).read_bytes().splitlines(keepends=True)[number - 1]
    assert fact.data["raw"] == {"run": run.name, "file": filename, "line": number,
                                "sha256": hashlib.sha256(line).hexdigest()}
    assert datetime.fromisoformat(fact.data["observed_at"]) == observed


def test_mail_versions_and_folder_times(tmp_path):
    """Mail facts retain their source and folder history across incremental runs and retries."""
    folders = [{"id": "f1", "wellKnownName": "inbox", "displayName": "Incoming"},
               {"id": "f2", "wellKnownName": "sentitems", "displayName": "Outgoing"}]
    base = {"changeKey": "v1", "receivedDateTime": RECEIVED, "sentDateTime": SENT,
            "subject": "Subject A", "from": {"emailAddress": {"address": "a@example.com"}}}
    rows = [{"mailFolderId": folder["id"], "item": {**base, **BODY_FIELDS, "id": str(i),
                                                     "sentDateTime": sent}}
            for i, (folder, sent) in enumerate([(folders[0], SENT), (folders[1], SENT),
                                                (folders[1], None)])]
    run = write_run(tmp_path, FIRST, {"folders.jsonl": folders, "messages.jsonl": rows})
    store = InMemoryActivityStreamStore()
    provider = KINDS["mail"]["provider"]
    for stored, present in [(3, 0), (0, 3)]:
        assert land_run(store, tmp_path, run, "mail") == {
            "run": FIRST, "items": 3, "removed": 0, "stored": stored, "already_present": present}
        assert store.count_facts(provider) == 3
    for i, (row, folder, when) in enumerate(zip(rows, [*folders, folders[1]], [RECEIVED, SENT, RECEIVED])):
        fact = store.get_fact(uuid5(provider, f"{i}:v1"))
        assert fact.timestamp == datetime.fromisoformat(when)
        assert fact.data["item"] == {k: v for k, v in row["item"].items() if k not in BODY_FIELDS}
        assert fact.data["folder"] == folder
        check_source(fact, run, "messages.jsonl", i + 1, datetime.fromisoformat("2026-01-01T01:02:03+00:00"))

    old = store.get_fact(uuid5(provider, "1:v1"))
    changed = {**rows[1]["item"], "changeKey": "v2", "subject": "Subject B"}
    later = write_run(tmp_path, SECOND, {"folders.jsonl": [], "messages.jsonl": [
        {"mailFolderId": "f2", "item": changed}]})
    assert land_run(store, tmp_path, later, "mail")["stored"] == 1
    new = store.get_fact(uuid5(provider, "1:v2"))
    assert new.data["folder"] == folders[1]
    assert new.data["item"]["subject"] == "Subject B"
    assert new.timestamp == datetime.fromisoformat(SENT)
    assert store.get_fact(old.id) == old
    assert store.count_facts(provider) == 4


def test_calendar_series_and_removal(tmp_path):
    """Series members retain Graph metadata and UTC starts, while removals use the run time."""
    calendar = {"id": "c1", "name": "Calendar A"}
    start = {"dateTime": "2035-07-01T10:15:30.1234567", "timeZone": "America/Vancouver"}
    items = [
        {"id": "m", "type": "seriesMaster", "seriesMasterId": None, "changeKey": "v1"},
        {"id": "o", "type": "occurrence", "seriesMasterId": "m", "@odata.etag": '"tag"'},
        {"id": "e", "type": "exception", "seriesMasterId": "m", "changeKey": "v2"},
    ]
    kept = [{**item, "start": start, "subject": "Subject A"} for item in items]
    removed = {"id": "r", "@removed": {"reason": "deleted"}}
    rows = [{"calendarId": "c1", "item": item} for item in
            [*[{**item, **BODY_FIELDS} for item in kept], removed]]
    run = write_run(tmp_path, FIRST, {"calendars.jsonl": [calendar], "events.jsonl": rows})
    store = InMemoryActivityStreamStore()
    provider = KINDS["calendar"]["provider"]
    report = land_run(store, tmp_path, run, "calendar")
    assert (report["stored"], report["removed"]) == (4, 1)
    observed = datetime.fromisoformat("2026-01-01T01:02:03+00:00")
    for number, (item, version) in enumerate(zip(kept, ["v1", '"tag"', "v2"]), 1):
        fact = store.get_fact(uuid5(provider, f"{item['id']}:{version}"))
        assert fact.timestamp == datetime.fromisoformat("2035-07-01T17:15:30.123456+00:00")
        assert fact.timestamp.utcoffset() == timedelta(0)
        assert fact.data["item"] == item
        assert fact.data["calendar"] == calendar
        check_source(fact, run, "events.jsonl", number, observed)
    removal = store.get_fact(uuid5(provider, f"r:@removed:{FIRST}"))
    assert removal.timestamp == observed
    assert removal.data["removed"] == removed["@removed"]
    check_source(removal, run, "events.jsonl", 4, observed)


def test_pending_runs(tmp_path):
    """Only complete unlanded runs are pending, oldest first."""
    later = write_run(tmp_path, SECOND, {})
    earlier = write_run(tmp_path, FIRST, {})
    (tmp_path / "20260103T010203Z").mkdir()
    landed = write_run(tmp_path, "20260104T010203Z", {})
    (landed / "LANDED.json").write_text("{}")
    assert pending_runs(tmp_path) == [earlier, later]


def test_provider_identity():
    """Mail and calendar have distinct provider IDs and use a catalog separate from find."""
    assert KINDS["mail"]["provider"] != KINDS["calendar"]["provider"]
    assert ACTIVITY_REGISTRANTS != REGISTRANTS


def test_sparse_read_state_records_land_idempotently(tmp_path):
    """A mail delta record with only id, isRead and parentFolderId (a message marked read) has no
    changeKey, etag or receivedDateTime: it lands at the run time, versioned by its contents, so a
    reland stores nothing and a different change is a different fact (2026-12-29)."""
    folders = [{"id": "f1", "wellKnownName": "inbox", "displayName": "Incoming"}]
    read = {"@odata.type": "#microsoft.graph.message", "id": "m1", "isRead": True, "parentFolderId": "f1"}
    unread = {**read, "isRead": False}
    run = write_run(tmp_path, FIRST, {"folders.jsonl": folders, "messages.jsonl": [
        {"mailFolderId": "f1", "item": read}, {"mailFolderId": "f1", "item": unread}]})
    store = InMemoryActivityStreamStore()
    provider = KINDS["mail"]["provider"]
    for stored, present in [(2, 0), (0, 2)]:
        assert land_run(store, tmp_path, run, "mail") == {
            "run": FIRST, "items": 2, "removed": 0, "stored": stored, "already_present": present}
    observed = datetime.fromisoformat("2026-01-01T01:02:03+00:00")
    facts = [f for f in store.query_range(provider)]
    assert len(facts) == 2
    assert all(f.timestamp == observed for f in facts)
    assert sorted(f.data["item"]["isRead"] for f in facts) == [False, True]
