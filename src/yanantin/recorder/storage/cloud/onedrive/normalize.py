"""OneDrive items -> StorageObjects: the recorder side of the OneDrive collector.

    collapse(items) -> dict[item_id, item]
        One state per item id, in stream order: a later occurrence replaces an earlier one
        (Graph's delta rule; the drive root repeats on every page). An item with no id is
        skipped and counted, never guessed at.

    normalize_item(item, *, source, drive_label, observed_at) -> StorageObject | None
        One live driveItem as a StorageObject. None for a deleted item (the caller marks the
        existing object; a deleted item often carries no name or path).

Identity is uuid5(NAMESPACE, f"{source}:{item id}"), OneDrive's stable id, so a rename or
move updates one object instead of leaving the old path behind as a ghost. The `uri` is
`onedrive://<drive_label><folder path>/<name>`, where the folder path is
`parentReference.path` with its `/drive/root:` prefix removed (URL-decoded); the root item
is `onedrive://<drive_label>/`. `label` is `name`. `created`/`modified` come from
`fileSystemInfo` (the times the user's device recorded), falling back to the server's
`createdDateTime`/`lastModifiedDateTime`; both stay in `raw`. `raw` is the whole item,
unchanged. `semantic_attributes` lifts, without removing anything from raw: the item id,
every hash in `file.hashes` (quickXorHash, sha1Hash, sha256Hash: one file, many hashes),
`file.mimeType`, `createdBy`, `lastModifiedBy` (app, device and user that wrote it), `webUrl`,
and for folders `folder.childCount`.
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import unquote
from uuid import UUID, uuid5

from yanantin.collector.storage_object import StorageObject
from yanantin.recorder.storage.local.linux.normalize import NAMESPACE

ROOT_PREFIX = "/drive/root:"


def object_key(source: UUID, item_id: str) -> str:
    return str(uuid5(NAMESPACE, f"{source}:{item_id}"))


def collapse(items) -> tuple[dict[str, dict], int]:
    """(item id -> latest item, number of items skipped for having no id)."""
    latest: dict[str, dict] = {}
    skipped = 0
    for item in items:
        item_id = item.get("id") if isinstance(item, dict) else None
        if not isinstance(item_id, str) or not item_id:
            skipped += 1
            continue
        latest.pop(item_id, None)  # re-insert so stream order reflects the latest occurrence
        latest[item_id] = item
    return latest, skipped


def _time(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def item_uri(item: dict, drive_label: str) -> str:
    if "root" in item:
        return f"onedrive://{drive_label}/"
    path = (item.get("parentReference") or {}).get("path") or ""
    folder = unquote(path[len(ROOT_PREFIX):]) if path.startswith(ROOT_PREFIX) else unquote(path)
    return f"onedrive://{drive_label}{folder.rstrip('/')}/{item.get('name', '')}"


def normalize_item(item: dict, *, source: UUID, drive_label: str, observed_at: datetime) -> StorageObject | None:
    if "deleted" in item:
        return None
    fsi = item.get("fileSystemInfo") or {}
    f = item.get("file") or {}
    attrs: dict = {"onedrive_id": item["id"]}
    for name, value in (f.get("hashes") or {}).items():
        attrs[name] = value
    for src, dst in (("mimeType", "mime_type"),):
        if src in f:
            attrs[dst] = f[src]
    for k in ("createdBy", "lastModifiedBy", "webUrl"):
        if k in item:
            attrs[k] = item[k]
    if "folder" in item:
        attrs["child_count"] = (item["folder"] or {}).get("childCount")
    return StorageObject(
        object_identifier=UUID(object_key(source, item["id"])),
        uri=item_uri(item, drive_label),
        source=source,
        observed_at=observed_at,
        created=_time(fsi.get("createdDateTime")) or _time(item.get("createdDateTime")),
        modified=_time(fsi.get("lastModifiedDateTime")) or _time(item.get("lastModifiedDateTime")),
        size=item.get("size"),
        label=item.get("name"),
        semantic_attributes=attrs,
        raw=item,
    )
