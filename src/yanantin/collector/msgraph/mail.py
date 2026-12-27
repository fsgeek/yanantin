"""Mail collector: every mail folder and every message Graph offers, kept whole, via delta.

    collect(run_dir, get, prior=None, sleep=time.sleep, clock=...) -> manifest

`prior` is the delta.json of the newest complete earlier run (None for a first run). The run:

1. Follows `/me/mailFolders/delta` (from `prior["folders"]["deltaLink"]` when given) and writes
   every folder item, raw, to folders.jsonl. Graph's folder delta lists nested folders too.
2. Works out the folder set. After a full folder enumeration (first run, or a 410 resync) it
   is exactly the live folders seen. After an incremental one it is the folders the prior run
   collected, plus folders seen live now, minus folders now marked `@removed`. A prior folder
   no longer in the set is dropped (its delta link is not carried forward) and counted.
3. Follows `/me/mailFolders/{id}/messages/delta` for each folder in the set, from that folder's
   saved delta link when the prior run has one, otherwise a full enumeration, and writes one
   line per item to messages.jsonl: `{"mailFolderId": <folder id>, "item": <raw message>}`.
   The wrapper exists because Graph's `@removed` items carry no folder; the item inside is
   exactly what Graph returned.

Nothing is narrowed. The full enumeration `$select`s every message property in v1.0, which
is wider than delta's default (it adds `internetMessageHeaders` and `uniqueBody`), and expands
`attachments` with metadata only (id, name, contentType, size, isInline,
lastModifiedDateTime): never the attachment contents. The caller's `get` sends `PREFER` on
every request: 200 items a page, and immutable ids (`IdType="ImmutableId"`), so a message
keeps its id when it moves between folders. The query lives in the delta link, so incremental
runs keep the same shape.

Files (all 0600, in a new 0700 `run_dir`):

    folders.jsonl   raw mailFolder items
    messages.jsonl  {"mailFolderId", "item"} per message item
    delta.json      {"folders": {"deltaLink", "started_from"}, "messages": {folder id: deltaLink}}
    MANIFEST.json   written last; counts, timings, bytes, sha256, per-folder delta state

A run directory without MANIFEST.json is incomplete: never land it or reuse its delta links.
Paging, throttling and 410 rules are `delta.follow`'s.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from yanantin.collector.msgraph.delta import Jsonl, follow, write_json
from yanantin.collector.storage.cloud.onedrive.collector import GRAPH, Get

FOLDERS_DELTA = f"{GRAPH}/me/mailFolders/delta"
MESSAGE_PROPERTIES = (
    "bccRecipients,body,bodyPreview,categories,ccRecipients,changeKey,conversationId,"
    "conversationIndex,createdDateTime,flag,from,hasAttachments,id,importance,"
    "inferenceClassification,internetMessageHeaders,internetMessageId,isDeliveryReceiptRequested,"
    "isDraft,isRead,isReadReceiptRequested,lastModifiedDateTime,parentFolderId,receivedDateTime,"
    "replyTo,sender,sentDateTime,subject,toRecipients,uniqueBody,webLink")
ATTACHMENT_METADATA = "attachments($select=id,name,contentType,size,isInline,lastModifiedDateTime)"
PREFER = {"Prefer": 'odata.maxpagesize=200, IdType="ImmutableId"'}


def messages_url(folder_id: str) -> str:
    return (f"{GRAPH}/me/mailFolders/{folder_id}/messages/delta"
            f"?$select={MESSAGE_PROPERTIES}&$expand={ATTACHMENT_METADATA}")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def collect(run_dir: Path, get: Get, prior: dict | None = None,
            sleep: Callable[[float], None] = time.sleep,
            clock: Callable[[], datetime] = _now) -> dict:
    started = clock()
    run_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    prior_links: dict[str, str] = dict((prior or {}).get("messages") or {})

    live: dict[str, None] = {}
    removed: set[str] = set()
    folders_out = Jsonl(run_dir / "folders.jsonl")

    def folder(item: dict) -> None:
        folders_out.write(item)
        fid = item.get("id")
        if isinstance(fid, str) and fid:
            if "@removed" in item:
                removed.add(fid)
                live.pop(fid, None)
            else:
                removed.discard(fid)
                live[fid] = None

    saved_folders = ((prior or {}).get("folders") or {}).get("deltaLink")
    fstate = follow(get, saved_folders, FOLDERS_DELTA, folder, sleep)
    folders_sha = folders_out.close()

    if fstate["started_from"] == "full":
        folder_set = list(live)
    else:
        folder_set = [f for f in dict.fromkeys([*prior_links, *live]) if f not in removed]
    dropped = sum(1 for f in prior_links if f not in folder_set)

    messages_out = Jsonl(run_dir / "messages.jsonl")
    links: dict[str, str] = {}
    per_folder: dict[str, dict] = {}
    attachments = 0
    for fid in folder_set:
        def message(item: dict, fid: str = fid) -> None:
            nonlocal attachments
            messages_out.write({"mailFolderId": fid, "item": item})
            if isinstance(item.get("attachments"), list):
                attachments += len(item["attachments"])
        state = follow(get, prior_links.get(fid), messages_url(fid), message, sleep)
        links[fid] = state.pop("deltaLink")
        per_folder[fid] = state
    messages_sha = messages_out.close()

    write_json(run_dir / "delta.json", {
        "folders": {"deltaLink": fstate["deltaLink"], "started_from": fstate["started_from"]},
        "messages": links})
    finished = clock()
    message_items = sum(s["items"] for s in per_folder.values())
    message_removed = sum(s["removed"] for s in per_folder.values())
    manifest = {
        "started_at": started.isoformat(), "finished_at": finished.isoformat(),
        "duration_s": round((finished - started).total_seconds(), 3),
        "folders": len(folder_set), "folder_items": fstate["items"],
        "folders_removed": fstate["removed"], "folders_dropped": dropped,
        "folders_started_from": fstate["started_from"], "folders_resync": fstate["resync"],
        "messages": message_items - message_removed, "messages_removed": message_removed,
        "message_items": message_items, "attachments": attachments,
        "pages": fstate["pages"] + sum(s["pages"] for s in per_folder.values()),
        "folders_full": sum(1 for s in per_folder.values() if s["started_from"] == "full"),
        "folders_delta": sum(1 for s in per_folder.values() if s["started_from"] == "delta"),
        "folders_resynced": sum(1 for s in per_folder.values() if s["resync"]),
        "messages_bytes": messages_out.bytes, "messages_sha256": messages_sha,
        "folders_bytes": folders_out.bytes, "folders_sha256": folders_sha,
        "per_folder": per_folder,
    }
    write_json(run_dir / "MANIFEST.json", manifest)
    return manifest
