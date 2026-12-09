"""OneDrive collector: every driveItem Graph offers, kept whole, via the delta API.

Observation is total here and policy lives at the recorder: each item is written exactly as
Graph returned it (all fields, including `file.hashes.quickXorHash`/`sha256Hash`, `deleted`,
`parentReference`, `fileSystemInfo`, `remoteItem`, `@microsoft.graph.*` annotations). Nothing
is filtered, renamed or dropped. Unlike the Dropbox collector's closed model, there is no
field list to fall behind the source.

The delta API gives a full enumeration on the first run and, from the saved delta link, only
changes afterwards, including deletions (`"deleted": {...}`): disappearance is observed, not
inferred.

    collect(run_dir, get, delta_link=None) -> dict

writes into a new `run_dir`:

    drive.json      the raw /me/drive object
    items.jsonl     one raw driveItem per line, in the order Graph returned them
    delta.json      {"deltaLink": ..., "started_from": "full" | "delta"}
    MANIFEST.json   counts (items, files, folders, deleted, pages) and sha256 of items.jsonl

and returns the manifest. `get(url) -> (status, headers, json)` does the HTTP (with the
bearer token); it is injected so pagination can be tested without the network. Throttling
(429/503): each page gets one request plus up to 8 retries, each after the server's
Retry-After (header name in any case; finite seconds; anything else waits 5 s), with no sleep
after the last attempt. A 410 on a *saved* delta link means Graph forgot the cursor: the run
restarts as a full enumeration and the manifest records `"resync": true`, so the gap is never
silent. A 410 anywhere else (a full enumeration, or mid-pagination) is an error, as is a
continuation link already followed in this run (a loop). So is a malformed page: no `value`
list, an item that isn't a JSON object, or a next/delta link that isn't an https URL.

MANIFEST.json is written last: a run directory without one is incomplete and must not be
landed or used for its delta link.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable
from pathlib import Path

GRAPH = "https://graph.microsoft.com/v1.0"
ROOT_DELTA = f"{GRAPH}/me/drive/root/delta"
MAX_RETRIES = 8

Get = Callable[[str], tuple[int, dict, dict]]


class CollectError(RuntimeError):
    pass


def _retry_after(headers: dict | None) -> float:
    for k, v in (headers or {}).items():
        if k.lower() == "retry-after":
            try:
                f = float(v)
            except (TypeError, ValueError):
                return 5.0
            return max(0.0, f) if math.isfinite(f) else 5.0
    return 5.0


def _fetch(get: Get, url: str, sleep: Callable[[float], None]) -> tuple[int, dict]:
    for attempt in range(MAX_RETRIES + 1):
        status, headers, body = get(url)
        if status not in (429, 503):
            return status, body
        if attempt < MAX_RETRIES:
            sleep(_retry_after(headers))
    raise CollectError(f"still throttled after {MAX_RETRIES} retries: {url}")


def collect(run_dir: Path, get: Get, delta_link: str | None = None,
            sleep: Callable[[float], None] = time.sleep) -> dict:
    run_dir.mkdir(parents=True, exist_ok=False)
    status, drive = _fetch(get, f"{GRAPH}/me/drive", sleep)
    if status != 200:
        raise CollectError(f"/me/drive returned {status}")
    (run_dir / "drive.json").write_text(json.dumps(drive, indent=1))

    counts = {"items": 0, "files": 0, "folders": 0, "deleted": 0, "pages": 0}
    resync = False
    url = delta_link or ROOT_DELTA
    started_from = "delta" if delta_link else "full"
    items_path = run_dir / "items.jsonl"
    sha = hashlib.sha256()
    seen: set[str] = set()
    with items_path.open("w") as out:
        while True:
            if url in seen:
                raise CollectError(f"continuation link repeated (a loop) after {counts['pages']} pages")
            seen.add(url)
            status, body = _fetch(get, url, sleep)
            if status == 410 and delta_link and not resync and counts["pages"] == 0:
                seen.discard(ROOT_DELTA)
                resync, url, started_from = True, ROOT_DELTA, "full"
                continue
            if status != 200:
                raise CollectError(f"delta page {counts['pages']} returned {status}")
            counts["pages"] += 1
            if not isinstance(body, dict) or not isinstance(body.get("value"), list):
                raise CollectError(f"delta page {counts['pages']} has no value list")
            if not all(isinstance(i, dict) for i in body["value"]):
                raise CollectError(f"delta page {counts['pages']} has an item that is not an object")
            for item in body["value"]:
                line = json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n"
                out.write(line)
                sha.update(line.encode())
                counts["items"] += 1
                if "deleted" in item:
                    counts["deleted"] += 1
                elif "folder" in item:
                    counts["folders"] += 1
                elif "file" in item:
                    counts["files"] += 1
            for link in ("@odata.nextLink", "@odata.deltaLink"):
                if link in body and not (isinstance(body[link], str) and body[link].startswith("https://")):
                    raise CollectError(f"delta page {counts['pages']}: {link} is not an https URL")
            if "@odata.nextLink" in body:
                url = body["@odata.nextLink"]
            elif "@odata.deltaLink" in body:
                (run_dir / "delta.json").write_text(json.dumps(
                    {"deltaLink": body["@odata.deltaLink"], "started_from": started_from}, indent=1))
                break
            else:
                raise CollectError(f"delta page {counts['pages']} has neither nextLink nor deltaLink")
    manifest = {**counts, "resync": resync, "started_from": started_from,
                "items_sha256": sha.hexdigest(), "drive_id": drive.get("id")}
    (run_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    return manifest
