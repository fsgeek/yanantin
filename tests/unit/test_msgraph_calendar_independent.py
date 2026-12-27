"""Black-box calendar collection contracts."""

import pytest

from yanantin.collector.msgraph import calendar

from .test_msgraph_delta_independent import (
    BASE,
    FakeGraph,
    assert_digest,
    check_run,
    clock,
    observe_manifest,
    page,
    read,
    rows,
)


LIST = BASE + "/calendars"
WINDOW = ("2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z")


def collect(directory, graph, prior=None):
    return calendar.collect(
        directory, graph.get, prior=prior, window=WINDOW, sleep=graph.sleep, clock=clock
    )


def test_full_calendar_list_then_incremental_events(tmp_path, monkeypatch):
    keep, drop = "fake-cal-keep", "fake-cal-drop"
    calendars = [{"id": keep, "name": "予定"}, {"id": drop}]
    events = [
        {
            "id": "fake-" + kind,
            "type": kind,
            "future": {"📅": ["café", None]},
            "attendees": [{"emailAddress": {"address": "guest@example.com"}}],
        }
        for kind in ("singleInstance", "occurrence", "exception", "seriesMaster")
    ]
    removed = {"id": "fake-gone", "@removed": {}, "type": "occurrence"}
    full = calendar.events_url(keep, WINDOW)
    saved = full + "&$deltatoken=fake-saved"
    discarded = saved + "-discarded"
    more = full + "&$skiptoken=fake-next"
    next_list = LIST + "?$skiptoken=fake-next"
    graph = FakeGraph(
        {
            LIST: [page(calendars[:1], next_url=next_list)],
            next_list: [page(calendars[1:])],
            full: [page(events[:2], next_url=more)],
            more: [page(events[2:] + [removed], cursor=saved)],
            calendar.events_url(drop, WINDOW): [page([], cursor=discarded)],
        }
    )
    directory = tmp_path / "first"
    snapshots = observe_manifest(
        monkeypatch, directory, ["calendars.jsonl", "events.jsonl", "delta.json"]
    )
    manifest = collect(directory, graph)
    check_run(directory, manifest, snapshots, ["calendars", "events"])
    assert rows(directory / "calendars.jsonl") == calendars
    assert rows(directory / "events.jsonl") == [
        {"calendarId": keep, "item": e} for e in events + [removed]
    ]
    assert manifest["events_by_type"] == {e["type"]: 1 for e in events}
    assert manifest["events"] == 4
    assert manifest["events_removed"] == 1
    assert manifest["calendars"] == 2
    prior = read(directory / "delta.json")
    assert prior == {
        "events": {keep: saved, drop: discarded},
        "window": dict(zip(("start", "end"), WINDOW)),
    }
    graph = FakeGraph(
        {LIST: [page(calendars[:1])], saved: [page([removed], cursor=saved + "2")]}
    )
    second = tmp_path / "second"
    manifest = collect(second, graph, prior)
    assert read(second / "delta.json")["events"] == {keep: saved + "2"}
    assert manifest["calendars_dropped"] == 1
    assert rows(second / "events.jsonl") == [{"calendarId": keep, "item": removed}]


def test_existing_directory_rejected(tmp_path):
    with pytest.raises(FileExistsError):
        collect(tmp_path, FakeGraph({}))


def test_manifest_hashes_raw_calendars(tmp_path):
    directory = tmp_path / "run"
    calendar_id = "fake-digest-calendar"
    url = calendar.events_url(calendar_id, WINDOW)
    graph = FakeGraph(
        {
            LIST: [page([{"id": calendar_id, "name": "雪"}])],
            url: [page([], cursor=url + "&$deltatoken=fake-end")],
        }
    )
    manifest = collect(directory, graph)
    assert_digest(directory, manifest, "calendars")
