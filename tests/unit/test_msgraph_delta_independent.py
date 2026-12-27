"""Black-box contracts for Graph paging, with shared synthetic Graph fixtures."""

import builtins
import hashlib
import io
import json
import os
import stat
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import pytest

from yanantin.collector.msgraph import delta
from yanantin.collector.storage.cloud.onedrive.collector import CollectError


BASE = "https://graph.microsoft.com/v1.0/me"
FULL = BASE + "/mailFolders/delta"
NEXT = FULL + "?$skiptoken=fake-next"
SAVED = FULL + "?$deltatoken=fake-saved"


class FakeGraph:
    def __init__(self, routes):
        self.responses = {url: deque(queue) for url, queue in routes.items()}
        self.events = []

    def get(self, url):
        self.events.append(("get", url))
        assert self.responses.get(url), f"Unexpected GET {url!r}"
        return self.responses[url].popleft()

    def sleep(self, seconds):
        self.events.append(("sleep", seconds))


def clock():
    return datetime(2025, 1, 2, tzinfo=timezone.utc)


def page(items, next_url=None, cursor=None):
    body = {"value": items}
    if next_url:
        body["@odata.nextLink"] = next_url
    if cursor:
        body["@odata.deltaLink"] = cursor
    return 200, {}, body


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def observe_manifest(monkeypatch, directory, outputs):
    """Snapshot completed payloads when the manifest is first opened or moved in."""
    snapshots = []

    def observe(original, index):
        def wrapped(*args, **kwargs):
            target = args[index] if len(args) > index else None
            if (
                isinstance(target, (str, os.PathLike))
                and Path(target) == directory / "MANIFEST.json"
            ):
                if not snapshots:
                    snapshots.append(
                        {name: (directory / name).read_bytes() for name in outputs}
                    )
            return original(*args, **kwargs)

        return wrapped

    for module, name, index in [
        (builtins, "open", 0),
        (io, "open", 0),
        (os, "open", 0),
        (os, "rename", 1),
        (os, "replace", 1),
    ]:
        monkeypatch.setattr(module, name, observe(getattr(module, name), index))
    return snapshots


def check_run(directory, manifest, snapshots, stems):
    assert snapshots == [
        {
            p.name: p.read_bytes()
            for p in directory.iterdir()
            if p.name != "MANIFEST.json"
        }
    ]
    assert read(directory / "MANIFEST.json") == manifest
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    for path in directory.iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for stem in stems:
        raw = (directory / f"{stem}.jsonl").read_bytes()
        assert manifest[f"{stem}_bytes"] == len(raw)
    assert_digest(directory, manifest, stems[-1])


def assert_digest(directory, manifest, stem):
    raw = (directory / f"{stem}.jsonl").read_bytes()
    assert manifest.get(f"{stem}_sha256") == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("status", [429, 503])
def test_eight_retries_then_error(status):
    graph = FakeGraph({FULL: [(status, {"Retry-After": "3"}, {})] * 9})
    with pytest.raises(CollectError):
        delta.follow(graph.get, None, FULL, [].append, graph.sleep)
    assert graph.events == [("get", FULL), ("sleep", 3)] * 8 + [("get", FULL)]


@pytest.mark.parametrize("listing", [True, False])
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"value": {}},
        {"value": [42]},
        {"value": [], "@odata.nextLink": "http://example.com"},
        {"value": [], "@odata.nextLink": NEXT},
    ],
)
def test_invalid_page_or_loop(listing, body):
    response = (200, {}, body)
    graph = FakeGraph({FULL: [response], NEXT: [response]})
    with pytest.raises(CollectError):
        if listing:
            delta.list_all(graph.get, FULL, [].append, graph.sleep)
        else:
            delta.follow(graph.get, None, FULL, [].append, graph.sleep)


@pytest.mark.parametrize(
    "response", [page([]), page([], cursor="http://example.com"), (410, {}, {})]
)
def test_invalid_delta_terminator(response):
    graph = FakeGraph({FULL: [response]})
    with pytest.raises(CollectError):
        delta.follow(graph.get, None, FULL, [].append, graph.sleep)


@pytest.mark.parametrize(
    "initial,url", [(page([], next_url=NEXT), NEXT), ((410, {}, {}), FULL)]
)
def test_410_after_first_saved_request_is_error(initial, url):
    graph = FakeGraph({SAVED: [initial], url: [(410, {}, {})]})
    with pytest.raises(CollectError):
        delta.follow(graph.get, SAVED, FULL, [].append, graph.sleep)
    assert graph.events == [("get", SAVED), ("get", url)]


def test_retries_resume_same_page_and_preserve_item_order():
    first = {"id": "fake-first", "unknown": "雪"}
    last = {"id": "fake-last", "@removed": {}}
    graph = FakeGraph(
        {
            FULL: [page([first], next_url=NEXT)],
            NEXT: [
                (429, {"Retry-After": "2"}, {}),
                (503, {"Retry-After": "4"}, {}),
                page([last], cursor=SAVED),
            ],
        }
    )
    written = []
    state = delta.follow(graph.get, None, FULL, written.append, graph.sleep)
    assert written == [first, last]
    assert state == {
        "deltaLink": SAVED,
        "started_from": "full",
        "resync": False,
        "pages": 2,
        "items": 2,
        "removed": 1,
    }
    assert graph.events == [
        ("get", FULL),
        ("get", NEXT),
        ("sleep", 2),
        ("get", NEXT),
        ("sleep", 4),
        ("get", NEXT),
    ]
