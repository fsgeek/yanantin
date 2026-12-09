"""Black-box contract tests for the OneDrive collector."""

import builtins
import hashlib
import io
import json
import os
from collections import deque
from pathlib import Path

import pytest

from yanantin.collector.storage.cloud.onedrive.collector import CollectError, collect


DRIVE_URL = "https://graph.microsoft.com/v1.0/me/drive"
FULL_URL = f"{DRIVE_URL}/root/delta"
NEXT_URL = f"{FULL_URL}?$skiptoken=next%2Bpage%2F%3D"
DELTA_URL = f"{FULL_URL}?$deltatoken=saved%2Bcursor%2F%3D"
NEW_DELTA_URL = f"{FULL_URL}?$deltatoken=new%2Bcursor%2F%3D"
DRIVE = {"id": "drive-1", "driveType": "personal", "quota": {"remaining": 42}}


class FakeGraph:
    def __init__(self, routes):
        routes = {DRIVE_URL: [(200, {}, DRIVE)], **routes}
        self.responses = {
            url: deque(responses) for url, responses in routes.items()
        }
        self.calls = []
        self.sleeps = []
        self.events = []

    def get(self, url):
        self.calls.append(url)
        self.events.append(("get", url))
        assert self.responses.get(url), f"Unexpected GET {url!r}"
        return self.responses[url].popleft()

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.events.append(("sleep", seconds))


def page(items, **links):
    return 200, {}, {"value": items, **links}


def next_page(items, url=NEXT_URL):
    return page(items, **{"@odata.nextLink": url})


def final_page(items, url=NEW_DELTA_URL):
    return page(items, **{"@odata.deltaLink": url})


def read_json(path):
    return json.loads(path.read_bytes())


def json_bytes(value):
    # Compare JSON values without imposing whitespace, key order, or escaping.
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def assert_items(run_dir, expected):
    raw = (run_dir / "items.jsonl").read_bytes()
    actual = [json_bytes(json.loads(line)) for line in raw.splitlines()]
    assert actual == [json_bytes(item) for item in expected]
    return raw


def test_full_enumeration_preserves_every_record_and_hashes_written_bytes(tmp_path):
    rich_file = {
        "id": "item-1",
        "name": "café e\u0301 🐈\n雪.txt",
        "file": {"hashes": {"quickXorHash": "8+4/=", "sha256Hash": "a9" * 32}},
        "parentReference": {"driveId": "drive-1", "path": "/drive/root:/雪"},
        "fileSystemInfo": {"createdDateTime": "2026-12-09T01:02:03.000Z"},
        "remoteItem": {"id": "remote-1", "folder": {}, "custom": [None, True, 0]},
        "@microsoft.graph.downloadUrl": "https://download.invalid/a?sig=x%2By",
        "future.field/雪": {"": [False, {"@odata.type": "#example.new"}, 2**60 + 1]},
    }
    folder = {"id": "folder-1", "name": "empty facet", "folder": {}}
    update = {"id": "item-1", "name": "updated", "file": {}}
    tombstone = {"id": "item-1", "deleted": {}}
    unknown = {"id": "future-1", "package": {"type": "future"}}
    last_url = f"{FULL_URL}?$skiptoken=last%3D"
    graph = FakeGraph(
        {
            FULL_URL: [next_page([rich_file, folder])],
            NEXT_URL: [next_page([], last_url)],
            last_url: [final_page([update, tombstone, unknown], DELTA_URL)],
        }
    )
    run_dir = tmp_path / "full"
    expected = json.loads(json_bytes([rich_file, folder, update, tombstone, unknown]))

    manifest = collect(run_dir, graph.get, sleep=graph.sleep)

    assert graph.calls == [DRIVE_URL, FULL_URL, NEXT_URL, last_url]
    assert read_json(run_dir / "drive.json") == DRIVE
    raw = assert_items(run_dir, expected)
    assert read_json(run_dir / "delta.json") == {
        "deltaLink": DELTA_URL,
        "started_from": "full",
    }
    assert manifest == read_json(run_dir / "MANIFEST.json")
    counts = {"items": 5, "files": 2, "folders": 1, "deleted": 1, "pages": 3}
    assert {key: manifest[key] for key in counts} == counts
    assert manifest["items_sha256"] == hashlib.sha256(raw).hexdigest()


def test_second_run_uses_saved_cursor_and_records_changes_only(tmp_path):
    original = {"id": "old", "file": {}}
    initial = FakeGraph({FULL_URL: [final_page([original], DELTA_URL)]})
    initial_dir = tmp_path / "initial"
    collect(initial_dir, initial.get, sleep=initial.sleep)
    saved_cursor = read_json(initial_dir / "delta.json")["deltaLink"]
    assert saved_cursor == DELTA_URL

    deletion = {"id": "old", "deleted": {"state": "deleted"}}
    addition = {"id": "new", "file": {"mimeType": "text/plain"}}
    graph = FakeGraph(
        {DELTA_URL: [next_page([deletion])], NEXT_URL: [final_page([addition])]}
    )
    run_dir = tmp_path / "changes"

    manifest = collect(run_dir, graph.get, delta_link=saved_cursor, sleep=graph.sleep)

    assert graph.calls == [DRIVE_URL, DELTA_URL, NEXT_URL]
    assert_items(run_dir, [deletion, addition])
    assert manifest["deleted"] == 1
    assert read_json(run_dir / "delta.json") == {
        "deltaLink": NEW_DELTA_URL,
        "started_from": "delta",
    }


@pytest.mark.parametrize("header", ["Retry-After", "retry-after", "rEtRy-AfTeR"])
def test_throttled_page_retries_same_url_before_advancing(tmp_path, header):
    first = {"id": "first", "folder": {}}
    last = {"id": "last", "deleted": {}}
    graph = FakeGraph(
        {
            FULL_URL: [next_page([first])],
            NEXT_URL: [
                (429, {header: "3"}, {"error": {"code": "tooManyRequests"}}),
                (503, {header: "7"}, {"error": {"code": "serviceUnavailable"}}),
                final_page([last]),
            ],
        }
    )
    run_dir = tmp_path / "retried"

    manifest = collect(run_dir, graph.get, sleep=graph.sleep)

    assert graph.events == [
        ("get", DRIVE_URL),
        ("get", FULL_URL),
        ("get", NEXT_URL),
        ("sleep", 3),
        ("get", NEXT_URL),
        ("sleep", 7),
        ("get", NEXT_URL),
    ]
    assert_items(run_dir, [first, last])
    assert manifest["pages"] == 2


@pytest.mark.parametrize(
    ("headers", "expected_wait"),
    [
        ({"Retry-After": "0"}, 0),
        ({}, 5),
        ({"Retry-After": ""}, 5),
        ({"Retry-After": "soon"}, 5),
        ({"Retry-After": "Wed, 09 Dec 2026 00:00:00 GMT"}, 5),
        ({"Retry-After": "NaN"}, 5),
        ({"Retry-After": "Infinity"}, 5),
    ],
    ids=["zero", "missing", "empty", "text", "http-date", "nan", "infinity"],
)
def test_retry_after_accepts_seconds_and_uses_five_second_fallback(
    tmp_path, headers, expected_wait
):
    graph = FakeGraph({FULL_URL: [(429, headers, {}), final_page([])]})

    collect(tmp_path / "retry-after", graph.get, sleep=graph.sleep)

    assert graph.events == [
        ("get", DRIVE_URL),
        ("get", FULL_URL),
        ("sleep", expected_wait),
        ("get", FULL_URL),
    ]


def test_eighth_retry_can_succeed_on_each_page(tmp_path):
    first = {"id": "first", "file": {}}
    last = {"id": "last", "deleted": {}}
    throttled = [(429, {"Retry-After": "1"}, {}), (503, {"Retry-After": "1"}, {})] * 4
    graph = FakeGraph(
        {
            FULL_URL: [*throttled, next_page([first])],
            NEXT_URL: [*throttled, final_page([last])],
        }
    )
    run_dir = tmp_path / "retry-budget"

    manifest = collect(run_dir, graph.get, sleep=graph.sleep)

    assert graph.events == [
        ("get", DRIVE_URL),
        ("get", FULL_URL),
        *([("sleep", 1), ("get", FULL_URL)] * 8),
        ("get", NEXT_URL),
        *([("sleep", 1), ("get", NEXT_URL)] * 8),
    ]
    assert_items(run_dir, [first, last])
    assert manifest["pages"] == 2


@pytest.mark.parametrize("status", [429, 503])
def test_persistent_throttling_stops_after_eight_retries(tmp_path, status):
    throttled = (status, {"Retry-After": "2"}, {"error": {"code": "throttled"}})
    graph = FakeGraph(
        {
            FULL_URL: [next_page([{"id": "partial", "deleted": {}}])],
            NEXT_URL: [throttled] * 9,
        }
    )
    run_dir = tmp_path / "exhausted"

    with pytest.raises(CollectError):
        collect(run_dir, graph.get, sleep=graph.sleep)

    assert not (run_dir / "delta.json").exists()
    assert not (run_dir / "MANIFEST.json").exists()
    assert graph.events == [
        ("get", DRIVE_URL),
        ("get", FULL_URL),
        ("get", NEXT_URL),
        *([("sleep", 2), ("get", NEXT_URL)] * 8),
    ]


def test_expired_delta_cursor_restarts_full_and_records_resync(tmp_path):
    folder = {"id": "folder-1", "folder": {}}
    item = {"id": "back-in-snapshot", "file": {}}
    graph = FakeGraph(
        {
            DELTA_URL: [
                (429, {"Retry-After": "2"}, {}),
                (410, {}, {"error": {"code": "resyncRequired"}}),
            ],
            FULL_URL: [next_page([folder])],
            NEXT_URL: [final_page([item])],
        }
    )
    run_dir = tmp_path / "resync"

    manifest = collect(run_dir, graph.get, delta_link=DELTA_URL, sleep=graph.sleep)

    assert graph.events == [
        ("get", DRIVE_URL),
        ("get", DELTA_URL),
        ("sleep", 2),
        ("get", DELTA_URL),
        ("get", FULL_URL),
        ("get", NEXT_URL),
    ]
    assert_items(run_dir, [folder, item])
    assert manifest["resync"] is True
    assert manifest == read_json(run_dir / "MANIFEST.json")
    assert manifest["pages"] == 2
    assert read_json(run_dir / "delta.json") == {
        "deltaLink": NEW_DELTA_URL,
        "started_from": "full",
    }


def test_page_without_either_link_cannot_complete_a_delta_run(tmp_path):
    graph = FakeGraph(
        {
            DELTA_URL: [next_page([{"id": "first", "file": {}}])],
            NEXT_URL: [page([{"id": "deleted-on-last-page", "deleted": {}}])],
        }
    )
    run_dir = tmp_path / "missing-link"

    with pytest.raises(CollectError):
        collect(run_dir, graph.get, delta_link=DELTA_URL, sleep=graph.sleep)

    assert graph.calls == [DRIVE_URL, DELTA_URL, NEXT_URL]
    assert not (run_dir / "delta.json").exists()
    assert not (run_dir / "MANIFEST.json").exists()


@pytest.mark.parametrize("saved_cursor", [None, DELTA_URL], ids=["full", "resync"])
def test_410_on_initial_full_request_does_not_restart_as_a_resync(tmp_path, saved_cursor):
    gone = (410, {}, {"error": {"code": "gone"}})
    graph = FakeGraph({DELTA_URL: [gone], FULL_URL: [gone, final_page([])]})
    run_dir = tmp_path / "full-gone"

    with pytest.raises(CollectError):
        collect(run_dir, graph.get, delta_link=saved_cursor, sleep=graph.sleep)

    expected_pages = [FULL_URL] if saved_cursor is None else [saved_cursor, FULL_URL]
    assert graph.calls == [DRIVE_URL, *expected_pages]
    assert graph.sleeps == []
    assert not (run_dir / "delta.json").exists()
    assert not (run_dir / "MANIFEST.json").exists()


@pytest.mark.parametrize("saved_cursor", [None, DELTA_URL], ids=["full", "delta"])
def test_410_on_continuation_fails_without_restarting(tmp_path, saved_cursor):
    first_url = saved_cursor or FULL_URL
    routes = {
        first_url: [next_page([{"id": "observed-deletion", "deleted": {}}])],
        NEXT_URL: [
            (503, {"Retry-After": "2"}, {}),
            (410, {}, {"error": {"code": "gone"}}),
        ],
    }
    routes.setdefault(FULL_URL, []).append(final_page([]))
    graph = FakeGraph(routes)
    run_dir = tmp_path / "continuation-gone"

    with pytest.raises(CollectError):
        collect(run_dir, graph.get, delta_link=saved_cursor, sleep=graph.sleep)

    assert graph.events == [
        ("get", DRIVE_URL),
        ("get", first_url),
        ("get", NEXT_URL),
        ("sleep", 2),
        ("get", NEXT_URL),
    ]
    assert not (run_dir / "MANIFEST.json").exists()


@pytest.mark.parametrize(
    "repeated_url", [DELTA_URL, NEXT_URL], ids=["starting-cursor", "earlier-continuation"]
)
def test_continuation_cycles_fail_before_refetching_a_page(tmp_path, repeated_url):
    last_url = f"{FULL_URL}?$skiptoken=last%3D"
    graph = FakeGraph(
        {
            DELTA_URL: [next_page([{"id": "first", "file": {}}])],
            NEXT_URL: [next_page([], last_url)],
            last_url: [next_page([{"id": "last", "deleted": {}}], repeated_url)],
        }
    )
    run_dir = tmp_path / "cycle"

    with pytest.raises(CollectError):
        collect(run_dir, graph.get, delta_link=DELTA_URL, sleep=graph.sleep)

    assert graph.calls == [DRIVE_URL, DELTA_URL, NEXT_URL, last_url]
    assert not (run_dir / "MANIFEST.json").exists()


def test_empty_delta_page_can_return_the_same_saved_cursor(tmp_path):
    graph = FakeGraph({DELTA_URL: [final_page([], DELTA_URL)]})
    run_dir = tmp_path / "no-changes"

    manifest = collect(run_dir, graph.get, delta_link=DELTA_URL, sleep=graph.sleep)

    assert graph.calls == [DRIVE_URL, DELTA_URL]
    assert assert_items(run_dir, []) == b""
    assert manifest["items"] == 0
    assert manifest["pages"] == 1
    assert read_json(run_dir / "delta.json") == {
        "deltaLink": DELTA_URL,
        "started_from": "delta",
    }


@pytest.mark.parametrize(
    "terminal_body",
    [{}, {"value": None}, {"value": {"id": "miswrapped-deletion", "deleted": {}}}],
    ids=["missing-value", "null-value", "object-instead-of-list"],
)
def test_malformed_terminal_page_cannot_publish_manifest(tmp_path, terminal_body):
    graph = FakeGraph(
        {
            DELTA_URL: [next_page([{"id": "earlier", "file": {}}])],
            NEXT_URL: [(200, {}, {**terminal_body, "@odata.deltaLink": NEW_DELTA_URL})],
        }
    )
    run_dir = tmp_path / "malformed"

    try:
        collect(run_dir, graph.get, delta_link=DELTA_URL, sleep=graph.sleep)
    except (CollectError, AttributeError, TypeError, ValueError):
        pass

    assert graph.calls == [DRIVE_URL, DELTA_URL, NEXT_URL]
    assert not (run_dir / "MANIFEST.json").exists()


def test_non_string_delta_link_cannot_publish_manifest(tmp_path):
    graph = FakeGraph(
        {DELTA_URL: [page([{"id": "last", "deleted": {}}], **{"@odata.deltaLink": 42})]}
    )
    run_dir = tmp_path / "invalid-cursor"

    try:
        collect(run_dir, graph.get, delta_link=DELTA_URL, sleep=graph.sleep)
    except (CollectError, TypeError, ValueError):
        pass

    assert graph.calls == [DRIVE_URL, DELTA_URL]
    assert not (run_dir / "MANIFEST.json").exists()


def test_conflicting_links_cannot_silently_skip_continuation(tmp_path):
    first = {"id": "first", "file": {}}
    deletion = {"id": "deleted-on-continuation", "deleted": {}}
    graph = FakeGraph(
        {
            DELTA_URL: [
                page([first], **{"@odata.nextLink": NEXT_URL, "@odata.deltaLink": DELTA_URL})
            ],
            NEXT_URL: [final_page([deletion])],
        }
    )
    run_dir = tmp_path / "conflicting-links"

    try:
        manifest = collect(run_dir, graph.get, delta_link=DELTA_URL, sleep=graph.sleep)
    except CollectError:
        assert not (run_dir / "MANIFEST.json").exists()
    else:
        assert graph.calls == [DRIVE_URL, DELTA_URL, NEXT_URL]
        assert_items(run_dir, [first, deletion])
        assert manifest["deleted"] == 1
        assert read_json(run_dir / "delta.json")["deltaLink"] == NEW_DELTA_URL


def test_manifest_is_published_after_complete_outputs(tmp_path, monkeypatch):
    item = {"id": "last", "deleted": {}}
    graph = FakeGraph({FULL_URL: [final_page([item])]})
    run_dir = tmp_path / "manifest-order"
    manifest_path = run_dir / "MANIFEST.json"
    published_hashes = []

    def check_outputs(path):
        if isinstance(path, (str, os.PathLike)) and Path(path) == manifest_path:
            assert read_json(run_dir / "drive.json") == DRIVE
            assert read_json(run_dir / "delta.json")["deltaLink"] == NEW_DELTA_URL
            raw = assert_items(run_dir, [item])
            published_hashes.append(hashlib.sha256(raw).hexdigest())

    def observe_open(open_file):
        def open_with_check(file, mode="r", *args, **kwargs):
            if any(flag in mode for flag in "wax+"):
                check_outputs(file)
            return open_file(file, mode, *args, **kwargs)

        return open_with_check

    def observe_move(move_file):
        def move_with_check(src, dst, *args, **kwargs):
            check_outputs(dst)
            return move_file(src, dst, *args, **kwargs)

        return move_with_check

    monkeypatch.setattr(builtins, "open", observe_open(builtins.open))
    monkeypatch.setattr(io, "open", observe_open(io.open))
    monkeypatch.setattr(os, "rename", observe_move(os.rename))
    monkeypatch.setattr(os, "replace", observe_move(os.replace))

    manifest = collect(run_dir, graph.get, sleep=graph.sleep)

    assert published_hashes == [manifest["items_sha256"]]
    assert read_json(manifest_path) == manifest


def test_failed_cursor_write_leaves_run_without_manifest(tmp_path):
    deletion = {"id": "observed-deletion", "deleted": {}}
    graph = FakeGraph({DELTA_URL: [next_page([deletion])], NEXT_URL: [final_page([])]})
    run_dir = tmp_path / "cannot-write-cursor"

    def get(url):
        if url == NEXT_URL:
            (run_dir / "delta.json").mkdir()
        return graph.get(url)

    with pytest.raises((OSError, CollectError)):
        collect(run_dir, get, delta_link=DELTA_URL, sleep=graph.sleep)

    assert graph.calls == [DRIVE_URL, DELTA_URL, NEXT_URL]
    assert not (run_dir / "MANIFEST.json").exists()


@pytest.mark.parametrize(
    ("failed_url", "status"),
    [(DRIVE_URL, 401), (DRIVE_URL, 410), (FULL_URL, 403), (NEXT_URL, 500), (NEXT_URL, 201)],
    ids=["drive-401", "drive-410", "first-page-403", "later-page-500", "later-page-201"],
)
def test_other_non_200_responses_fail_without_publishing_a_cursor(tmp_path, failed_url, status):
    body = DRIVE if failed_url == DRIVE_URL else final_page([])[2]
    routes = {
        FULL_URL: [next_page([{"id": "before-error", "folder": {}}])],
        failed_url: [(status, {}, body)],
    }
    graph = FakeGraph(routes)
    run_dir = tmp_path / "http-error"

    with pytest.raises(CollectError):
        collect(run_dir, graph.get, sleep=graph.sleep)

    expected_calls = [DRIVE_URL, FULL_URL, NEXT_URL]
    assert graph.calls == expected_calls[: expected_calls.index(failed_url) + 1]
    assert graph.sleeps == []
    assert not (run_dir / "delta.json").exists()
    assert not (run_dir / "MANIFEST.json").exists()


@pytest.mark.parametrize("existing_contents", [None, b'{"id":"previous"}\n'])
def test_run_dir_must_not_already_exist(tmp_path, existing_contents):
    run_dir = tmp_path / "existing"
    run_dir.mkdir()
    previous_items = run_dir / "items.jsonl"
    if existing_contents is not None:
        previous_items.write_bytes(existing_contents)
    graph = FakeGraph({FULL_URL: [final_page([])]})

    with pytest.raises((FileExistsError, CollectError)):
        collect(run_dir, graph.get, sleep=graph.sleep)

    assert graph.calls == []
    if existing_contents is None:
        assert list(run_dir.iterdir()) == []
    else:
        assert list(run_dir.iterdir()) == [previous_items]
        assert previous_items.read_bytes() == existing_contents
