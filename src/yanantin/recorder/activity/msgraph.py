"""Land Graph mail and calendar collector runs as activity facts (scripts/land_msgraph.py).

A run is a directory written by `yanantin.collector.msgraph.mail` or `.calendar`. Every item
line in it becomes one FactRecord in the ActivityStreamStore under the kind's provider id:

- fact id: uuid5(provider, f"{item id}:{changeKey}"), so relanding a run writes nothing new and a
  changed item (a new changeKey) is a new fact; earlier facts are never touched. Graph gives an
  expanded calendar occurrence no changeKey, so its `@odata.etag` stands in. A sparse change
  record with neither (Graph reports a message marked read as only id, isRead and
  parentFolderId) is versioned by "sha256:" + the hash of its fields as JSON with sorted keys,
  so relanding stays idempotent and each distinct change is its own fact.
- `@removed` items: uuid5(provider, f"{item id}:@removed:{run name}"), one removal fact per run
  that reports it, with Graph's reason under data["removed"].
- timestamp: mail uses receivedDateTime, except in the folder whose wellKnownName is
  "sentitems", which uses sentDateTime (receivedDateTime when Graph gives no sentDateTime);
  events use start, converted to UTC from start.dateTime in start.timeZone (an IANA name or
  UTC; future times are kept). A removal's timestamp is the run time, and so is that of a sparse
  mail record that carries neither time.
- data: {"item": every Graph field except body, uniqueBody and internetMessageHeaders (those stay
  only in the raw run), "folder" (mail) or "calendar" (events): the container's identity and name
  as the run's and earlier runs' folders.jsonl / calendars.jsonl give them, "observed_at": the
  run time, "raw": {"run", "file", "line" (1-based), "sha256" of the raw line's bytes including
  its newline}}.

Series masters, occurrences and exceptions all land, each with the type and seriesMasterId Graph
gives. Providers register in ACTIVITY_REGISTRANTS, not StorageRegistrants: find names a machine
for every registrant in StorageRegistrants, and mail and calendars are not machines.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid5
from zoneinfo import ZoneInfo

from yanantin.activity.models import FactRecord
from yanantin.activity.store import ActivityStreamStore
from yanantin.apacheta.interface.errors import ImmutabilityError
from yanantin.core.registration import Registrar
from yanantin.recorder.storage.local.linux.normalize import NAMESPACE

# Not StorageRegistrants: find names machines from that catalog's registrants.
ACTIVITY_REGISTRANTS = "ActivityRegistrants"
EXCLUDED = ("body", "uniqueBody", "internetMessageHeaders")

KINDS = {
    "mail": {"provider": uuid5(NAMESPACE, "msgraph-mail-collector"), "items": "messages.jsonl",
             "containers": "folders.jsonl", "container_key": "mailFolderId", "container": "folder",
             "name_fields": ("displayName", "wellKnownName"),
             "registrant_name": "microsoft-graph mail collector",
             "description": "Graph mail messages via per-folder delta, one fact per message state"},
    "calendar": {"provider": uuid5(NAMESPACE, "msgraph-calendar-collector"), "items": "events.jsonl",
                 "containers": "calendars.jsonl", "container_key": "calendarId", "container": "calendar",
                 "name_fields": ("name",),
                 "registrant_name": "microsoft-graph calendar collector",
                 "description": "Graph calendar events via calendarView delta, one fact per event state"},
}


def run_time(run: Path) -> datetime:
    """The run's start, from its directory name (%Y%m%dT%H%M%SZ, UTC)."""
    return datetime.strptime(run.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def graph_time(value: str, zone: str = "UTC") -> datetime:
    """A Graph time string as an aware UTC datetime. Graph writes up to 7 fractional digits
    and may omit the offset (event start/end, whose zone is given separately as `zone`)."""
    value = value.replace("Z", "+00:00")
    head, dot, rest = value.partition(".")
    if dot:
        digits = len(rest) - len(rest.lstrip("0123456789"))
        value = f"{head}.{rest[:min(digits, 6)]}{rest[digits:]}"
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        t = t.replace(tzinfo=ZoneInfo(zone))
    return t.astimezone(timezone.utc)


def containers(runs: Path, run: Path, kind: str) -> dict[str, dict]:
    """Container id -> {"id", name fields} from every complete run up to and including `run`,
    later runs winning. An incremental mail run's folders.jsonl lists only changed folders, so
    names come from earlier runs too; a folder marked @removed keeps its last known name."""
    spec = KINDS[kind]
    out: dict[str, dict] = {}
    for r in sorted(p for p in runs.iterdir() if (p / "MANIFEST.json").exists() and p.name <= run.name):
        with (r / spec["containers"]).open() as f:
            for line in f:
                c = json.loads(line)
                if "@removed" not in c and c.get("id"):
                    out[c["id"]] = {"id": c["id"], **{k: c.get(k) for k in spec["name_fields"]}}
    return out


def mail_timestamp(item: dict, folder: dict | None, observed: datetime) -> datetime:
    """sentDateTime in the Sent Items folder (when Graph gives one), else receivedDateTime, else
    (a sparse change record such as a read-state change) the run time."""
    if (folder or {}).get("wellKnownName") == "sentitems" and item.get("sentDateTime"):
        return graph_time(item["sentDateTime"])
    if item.get("receivedDateTime"):
        return graph_time(item["receivedDateTime"])
    return observed


def item_version(item: dict) -> str:
    """changeKey, else @odata.etag, else a hash of the item's fields (a sparse change record)."""
    if item.get("changeKey"):
        return item["changeKey"]
    if item.get("@odata.etag"):
        return item["@odata.etag"]
    return "sha256:" + hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()


def event_timestamp(item: dict) -> datetime:
    """The event's start in UTC."""
    return graph_time(item["start"]["dateTime"], item["start"].get("timeZone") or "UTC")


def facts(runs: Path, run: Path, kind: str) -> Iterator[FactRecord]:
    """One FactRecord per item line of `run`, in file order (see the module docstring)."""
    spec = KINDS[kind]
    provider = spec["provider"]
    observed = run_time(run)
    names = containers(runs, run, kind)
    with (run / spec["items"]).open("rb") as f:
        for number, line in enumerate(f, 1):
            wrapper = json.loads(line)
            item = wrapper["item"]
            cid = wrapper[spec["container_key"]]
            container = names.get(cid, {"id": cid})
            data = {"item": {k: v for k, v in item.items() if k not in EXCLUDED},
                    spec["container"]: container, "observed_at": observed.isoformat(),
                    "raw": {"run": run.name, "file": spec["items"], "line": number,
                            "sha256": hashlib.sha256(line).hexdigest()}}
            if "@removed" in item:
                data["removed"] = item["@removed"]
                yield FactRecord(id=uuid5(provider, f"{item['id']}:@removed:{run.name}"),
                                 provider_id=provider, timestamp=observed, data=data)
                continue
            version = item_version(item)
            when = mail_timestamp(item, container, observed) if kind == "mail" else event_timestamp(item)
            yield FactRecord(id=uuid5(provider, f"{item['id']}:{version}"),
                             provider_id=provider, timestamp=when, data=data)


def register(registrar: Registrar, kind: str) -> None:
    """Register the kind's provider in the registrar's catalog, only if absent (registrations
    are immutable)."""
    spec = KINDS[kind]
    if registrar.lookup_by_identifier(spec["provider"]) is None:
        registrar.register(registrant_id=spec["provider"], registrant_name=spec["registrant_name"],
                           registrant_kind="provider", description=spec["description"],
                           contributes_to=[])


def land_run(store: ActivityStreamStore, runs: Path, run: Path, kind: str) -> dict:
    """Store every fact of `run`; facts already in the store are counted, not rewritten.
    Returns {"run", "items", "stored", "already_present", "removed"}."""
    report = {"run": run.name, "items": 0, "stored": 0, "already_present": 0, "removed": 0}
    for fact in facts(runs, run, kind):
        report["items"] += 1
        report["removed"] += "removed" in fact.data
        try:
            store.store_fact(fact)
            report["stored"] += 1
        except ImmutabilityError:
            report["already_present"] += 1
    return report


def pending_runs(runs: Path) -> list[Path]:
    """Complete runs (MANIFEST.json) not yet landed (no LANDED.json), oldest first."""
    return sorted(p for p in runs.iterdir()
                  if (p / "MANIFEST.json").exists() and not (p / "LANDED.json").exists())
