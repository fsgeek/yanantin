"""Paging shared by the mail and calendar collectors: one Graph delta chain, or one plain list.

    follow(get, saved, fresh, write, sleep) -> {"deltaLink", "started_from", "resync",
                                                "pages", "items", "removed"}

follows one delta chain to its end, calling `write(item)` for every item in the order Graph
returned it. It starts from `saved` (a delta link kept from an earlier run) when given,
otherwise from `fresh` (the full-enumeration URL). The rules are the OneDrive collector's,
whose retry loop it reuses: 429/503 are retried after Retry-After; a 410 on the first request
from a saved link means Graph forgot the cursor, so the chain restarts once from `fresh` and
reports `"resync": True`; any other non-200 is an error, as are a repeated continuation link
(a loop), a page without a `value` list, an item that is not a JSON object, a next/delta link
that is not an https URL, and a final page with neither link. `removed` counts items that
carry `@removed` (Graph's mark for a deleted or moved-out item).

    list_all(get, url, write, sleep) -> pages

follows `@odata.nextLink` through a plain (non-delta) collection, with the same checks; the
last page has no link at all.

`private`, `Jsonl` and `write_json` write run files as 0600 (new files only, never overwrite).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path

from yanantin.collector.storage.cloud.onedrive.collector import CollectError, Get, _fetch


def _check(body, pages: int) -> list:
    if not isinstance(body, dict) or not isinstance(body.get("value"), list):
        raise CollectError(f"page {pages} has no value list")
    if not all(isinstance(i, dict) for i in body["value"]):
        raise CollectError(f"page {pages} has an item that is not an object")
    for link in ("@odata.nextLink", "@odata.deltaLink"):
        if link in body and not (isinstance(body[link], str) and body[link].startswith("https://")):
            raise CollectError(f"page {pages}: {link} is not an https URL")
    return body["value"]


def follow(get: Get, saved: str | None, fresh: str, write: Callable[[dict], None],
           sleep: Callable[[float], None]) -> dict:
    url = saved or fresh
    state = {"deltaLink": None, "started_from": "delta" if saved else "full", "resync": False,
             "pages": 0, "items": 0, "removed": 0}
    seen: set[str] = set()
    while True:
        if url in seen:
            raise CollectError(f"continuation link repeated (a loop) after {state['pages']} pages")
        seen.add(url)
        status, body = _fetch(get, url, sleep)
        if status == 410 and saved and not state["resync"] and state["pages"] == 0:
            seen.discard(fresh)
            state.update(resync=True, started_from="full")
            url = fresh
            continue
        if status != 200:
            raise CollectError(f"delta page {state['pages']} returned {status}")
        state["pages"] += 1
        for item in _check(body, state["pages"]):
            write(item)
            state["items"] += 1
            if "@removed" in item:
                state["removed"] += 1
        if "@odata.nextLink" in body:
            url = body["@odata.nextLink"]
        elif "@odata.deltaLink" in body:
            state["deltaLink"] = body["@odata.deltaLink"]
            return state
        else:
            raise CollectError(f"delta page {state['pages']} has neither nextLink nor deltaLink")


def list_all(get: Get, url: str, write: Callable[[dict], None], sleep: Callable[[float], None]) -> int:
    pages = 0
    seen: set[str] = set()
    while True:
        if url in seen:
            raise CollectError(f"continuation link repeated (a loop) after {pages} pages")
        seen.add(url)
        status, body = _fetch(get, url, sleep)
        if status != 200:
            raise CollectError(f"list page {pages} returned {status}")
        pages += 1
        for item in _check(body, pages):
            write(item)
        if "@odata.nextLink" not in body:
            return pages
        url = body["@odata.nextLink"]


def private(path: Path):
    """Open `path` for writing as a new file readable only by its owner (0600): mail and
    calendar runs hold message bodies, addresses and attendees."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8")


class Jsonl:
    """A 0600 JSON-lines file that keeps its line count, byte count and sha256."""

    def __init__(self, path: Path):
        self.path, self.lines, self.bytes = path, 0, 0
        self._sha = hashlib.sha256()
        self._out = private(path)

    def write(self, obj: dict) -> None:
        line = (json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n").encode()
        self._out.write(line.decode())
        self._sha.update(line)
        self.lines += 1
        self.bytes += len(line)

    def close(self) -> str:
        self._out.close()
        return self._sha.hexdigest()


def write_json(path: Path, obj) -> None:
    with private(path) as f:
        f.write(json.dumps(obj, indent=1))
