"""Calendar collector: every calendar and every event Graph offers, kept whole, via delta.

    collect(run_dir, get, prior=None, window=WINDOW, sleep=time.sleep, clock=...) -> manifest

`prior` is the delta.json of the newest complete earlier run (None for a first run). The run:

1. Lists `/me/calendars` (all pages) into calendars.jsonl, raw. The list is small and has no
   delta, so every run holds the whole current list.
2. Follows `/me/calendars/{id}/calendarView/delta` for each listed calendar, from that
   calendar's saved delta link when the prior run has one, otherwise a full enumeration over
   `window` (start, end; ISO 8601 UTC). calendarView expands recurring series into their
   occurrences inside the window, so each item is an event as it lands on the calendar
   (`type`: singleInstance, occurrence, exception or seriesMaster). The window is fixed in the
   delta link: incremental runs see changes inside it only. A prior calendar no longer listed
   is dropped (its delta link is not carried forward) and counted.
3. Writes one line per item to events.jsonl: `{"calendarId": <calendar id>, "item": <raw
   event>}`; the wrapper exists because `@removed` items carry no calendar, and the item
   inside is exactly what Graph returned. calendarView/delta takes no `$select`, so every
   property it offers is kept. The caller's `get` sends `PREFER` on every request, so event
   ids are immutable ids.

Files (all 0600, in a new 0700 `run_dir`):

    calendars.jsonl  raw calendar objects
    events.jsonl     {"calendarId", "item"} per event item
    delta.json       {"window": {"start", "end"}, "events": {calendar id: deltaLink}}
    MANIFEST.json    written last; counts (by event type), timings, bytes, sha256,
                     per-calendar delta state

A run directory without MANIFEST.json is incomplete: never land it or reuse its delta links.
Paging, throttling and 410 rules are `delta.follow`'s.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from yanantin.collector.msgraph.delta import Jsonl, follow, list_all, write_json
from yanantin.collector.storage.cloud.onedrive.collector import GRAPH, Get

CALENDARS = f"{GRAPH}/me/calendars"
PREFER = {"Prefer": 'IdType="ImmutableId"'}
WINDOW = ("2000-01-01T00:00:00Z", "2036-01-01T00:00:00Z")


def events_url(calendar_id: str, window: tuple[str, str]) -> str:
    return (f"{GRAPH}/me/calendars/{calendar_id}/calendarView/delta"
            f"?startDateTime={window[0]}&endDateTime={window[1]}")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def collect(run_dir: Path, get: Get, prior: dict | None = None,
            window: tuple[str, str] = WINDOW,
            sleep: Callable[[float], None] = time.sleep,
            clock: Callable[[], datetime] = _now) -> dict:
    started = clock()
    run_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    prior_links: dict[str, str] = dict((prior or {}).get("events") or {})

    calendar_ids: list[str] = []
    calendars_out = Jsonl(run_dir / "calendars.jsonl")

    def calendar(item: dict) -> None:
        calendars_out.write(item)
        if isinstance(item.get("id"), str) and item["id"]:
            calendar_ids.append(item["id"])

    calendar_pages = list_all(get, CALENDARS, calendar, sleep)
    calendars_sha = calendars_out.close()
    dropped = sum(1 for c in prior_links if c not in calendar_ids)

    events_out = Jsonl(run_dir / "events.jsonl")
    links: dict[str, str] = {}
    per_calendar: dict[str, dict] = {}
    by_type: dict[str, int] = {}
    for cid in calendar_ids:
        def event(item: dict, cid: str = cid) -> None:
            events_out.write({"calendarId": cid, "item": item})
            if "@removed" not in item:
                t = item.get("type") if isinstance(item.get("type"), str) else "unknown"
                by_type[t] = by_type.get(t, 0) + 1
        state = follow(get, prior_links.get(cid), events_url(cid, window), event, sleep)
        links[cid] = state.pop("deltaLink")
        per_calendar[cid] = state
    events_sha = events_out.close()

    write_json(run_dir / "delta.json", {"window": {"start": window[0], "end": window[1]},
                                        "events": links})
    finished = clock()
    items = sum(s["items"] for s in per_calendar.values())
    removed = sum(s["removed"] for s in per_calendar.values())
    manifest = {
        "started_at": started.isoformat(), "finished_at": finished.isoformat(),
        "duration_s": round((finished - started).total_seconds(), 3),
        "window": {"start": window[0], "end": window[1]},
        "calendars": len(calendar_ids), "calendars_dropped": dropped,
        "events": items - removed, "events_removed": removed, "event_items": items,
        "events_by_type": by_type,
        "pages": calendar_pages + sum(s["pages"] for s in per_calendar.values()),
        "calendars_full": sum(1 for s in per_calendar.values() if s["started_from"] == "full"),
        "calendars_delta": sum(1 for s in per_calendar.values() if s["started_from"] == "delta"),
        "calendars_resynced": sum(1 for s in per_calendar.values() if s["resync"]),
        "events_bytes": events_out.bytes, "events_sha256": events_sha,
        "calendars_bytes": calendars_out.bytes, "calendars_sha256": calendars_sha,
        "per_calendar": per_calendar,
    }
    write_json(run_dir / "MANIFEST.json", manifest)
    return manifest
