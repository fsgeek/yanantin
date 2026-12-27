"""Black-box mail collection contracts."""

import pytest

from yanantin.collector.msgraph import mail

from .test_msgraph_delta_independent import (
    FULL,
    NEXT,
    SAVED,
    FakeGraph,
    assert_digest,
    check_run,
    clock,
    observe_manifest,
    page,
    read,
    rows,
)


def collect(directory, graph, prior=None):
    return mail.collect(
        directory, graph.get, prior=prior, sleep=graph.sleep, clock=clock
    )


def test_mail_full_then_incremental(tmp_path, monkeypatch):
    keep, drop, new = ["fake-folder-" + suffix for suffix in ("keep", "drop", "new")]
    folders = [{"id": keep, "displayName": "雪"}, {"id": drop}]
    message = {
        "id": "fake-message",
        "subject": "雪\n📬",
        "future": [False, {"ü": None}],
        "sender": {"emailAddress": {"address": "author@example.com"}},
        "attachments": [
            {"id": "fake-att-1", "name": "雪.txt", "size": 7},
            {"id": "fake-att-2", "isInline": True},
        ],
    }
    gone = {"id": "fake-gone", "@removed": {}}
    keep_url, drop_url = map(mail.messages_url, (keep, drop))
    old, discarded, updated, added = [
        keep_url + "&$deltatoken=" + x
        for x in ("fake-old", "fake-discarded", "fake-updated", "fake-added")
    ]
    graph = FakeGraph(
        {
            FULL: [page(folders[:1], next_url=NEXT)],
            NEXT: [page(folders[1:], cursor=SAVED)],
            keep_url: [page([message, gone], cursor=old)],
            drop_url: [page([], cursor=discarded)],
        }
    )
    directory = tmp_path / "first"
    snapshots = observe_manifest(
        monkeypatch, directory, ["folders.jsonl", "messages.jsonl", "delta.json"]
    )
    manifest = collect(directory, graph)
    check_run(directory, manifest, snapshots, ["folders", "messages"])
    assert graph.events[:2] == [("get", FULL), ("get", NEXT)]
    assert rows(directory / "folders.jsonl") == folders
    assert rows(directory / "messages.jsonl") == [
        {"mailFolderId": keep, "item": item} for item in (message, gone)
    ]
    assert manifest["messages"] == 1
    assert manifest["messages_removed"] == 1
    assert manifest["folders"] == 2
    prior = read(directory / "delta.json")
    assert prior["messages"] == {keep: old, drop: discarded}
    assert prior["folders"]["deltaLink"] == SAVED
    assert manifest["attachments"] == 2
    changes = [{"id": drop, "@removed": {}}, {"id": new}]
    graph = FakeGraph(
        {
            SAVED: [page(changes, cursor=SAVED + "2")],
            old: [(410, {}, {})],
            keep_url: [page([message], cursor=updated)],
            mail.messages_url(new): [page([gone], cursor=added)],
        }
    )
    second = tmp_path / "second"
    manifest = collect(second, graph, prior)
    assert rows(second / "folders.jsonl") == changes
    assert {r["mailFolderId"]: r["item"] for r in rows(second / "messages.jsonl")} == {
        keep: message,
        new: gone,
    }
    assert read(second / "delta.json")["messages"] == {keep: updated, new: added}
    assert manifest["folders_dropped"] == 1
    assert manifest["per_folder"][keep]["resync"] is True


def test_existing_directory_rejected(tmp_path):
    with pytest.raises(FileExistsError):
        collect(tmp_path, FakeGraph({}))


def test_manifest_hashes_raw_folders(tmp_path):
    directory = tmp_path / "run"
    folder_id = "fake-digest-folder"
    url = mail.messages_url(folder_id)
    graph = FakeGraph(
        {
            FULL: [page([{"id": folder_id, "displayName": "雪"}], cursor=SAVED)],
            url: [page([], cursor=url + "&$deltatoken=fake-end")],
        }
    )
    manifest = collect(directory, graph)
    assert_digest(directory, manifest, "folders")


def test_folder_resync_drops_unseen_prior_folder(tmp_path):
    stale = "fake-stale"
    prior = {
        "folders": {"deltaLink": SAVED, "started_from": "full"},
        "messages": {stale: mail.messages_url(stale) + "&$deltatoken=fake-old"},
    }
    graph = FakeGraph({SAVED: [(410, {}, {})], FULL: [page([], cursor=SAVED + "2")]})
    directory = tmp_path / "resync"
    manifest = collect(directory, graph, prior)
    assert graph.events == [("get", SAVED), ("get", FULL)]
    assert manifest["folders_resync"] is True
    assert manifest["folders_dropped"] == 1
    assert read(directory / "delta.json")["messages"] == {}
