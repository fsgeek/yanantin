"""Contract tests for OneDrive normalization using synthetic Graph delta items."""

from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID

import pytest

from yanantin.recorder.storage.cloud.onedrive.normalize import collapse, normalize_item


SOURCE = UUID("7cfafa18-7433-4bed-96a0-eb23a93b1b81")
OTHER_SOURCE = UUID("ed7df257-fef3-4191-8589-bea0ad75ebe0")
OBSERVED_AT = datetime(2026, 12, 9, 17, 30, tzinfo=timezone.utc)
DRIVE_LABEL = "work"
DRIVE_ID = "b!3lma_ej4JkGk2oeH3Alqfg"
FILE_ID = "01W6D4MGJKKN6KLFL23FBJB4IYGPFLH2VR"
ROOT_ID = "01W6D4MGN6Y2GOVW7725BZO354PWSELRRZ"
FOLDER_ID = "01W6D4MGM6Z7H33UUCSJAZX52KT7L3K5M5"


def drive_file(
    item_id=FILE_ID,
    *,
    name="report.txt",
    parent_path="/drive/root:/Projects",
    parent_id=FOLDER_ID,
):
    return {
        "id": item_id,
        "name": name,
        "parentReference": {"driveId": DRIVE_ID, "id": parent_id, "path": parent_path},
        "size": 184,
        "file": {"mimeType": "text/plain"},
        "createdDateTime": "2025-03-02T11:00:00Z",
        "lastModifiedDateTime": "2025-03-03T12:00:00Z",
    }


def drive_root():
    return {
        "id": ROOT_ID,
        "name": "root",
        "root": {},
        "folder": {"childCount": 1},
        "parentReference": {"driveId": DRIVE_ID, "driveType": "business"},
    }


def normalize(item, *, source=SOURCE, drive_label=DRIVE_LABEL):
    return normalize_item(
        item, source=source, drive_label=drive_label, observed_at=OBSERVED_AT
    )


def test_collapse_replaces_in_stream_order_and_counts_skipped_occurrences():
    root = drive_root()
    old = drive_file()
    old["lastModifiedDateTime"] = "2025-03-10T12:00:00Z"
    old["description"] = "Only present in the earlier state"
    latest = drive_file(name="renamed.txt")
    folder = {
        "id": FOLDER_ID,
        "name": "Projects",
        "parentReference": {"driveId": DRIVE_ID, "id": ROOT_ID, "path": "/drive/root:"},
        "folder": {"childCount": 1},
    }
    root_again = {**root, "folder": {"childCount": 2}}
    missing_id = {"name": "orphan.txt", "file": {"mimeType": "text/plain"}}
    entries = [root, old, missing_id, folder, root_again, latest, missing_id]

    items, skipped = collapse(iter(entries))

    assert skipped == 2
    assert list(items.items()) == [
        (FOLDER_ID, folder),
        (ROOT_ID, root_again),
        (FILE_ID, latest),
    ]


def test_collapse_preserves_tombstones_and_allows_a_later_live_state():
    live = drive_file()
    tombstone = {"id": FILE_ID, "deleted": {"state": "deleted"}}

    deleted_items, deleted_skipped = collapse(iter([live, tombstone]))
    restored_items, restored_skipped = collapse(iter([tombstone, live]))

    assert deleted_items == {FILE_ID: tombstone}
    assert restored_items == {FILE_ID: live}
    assert deleted_skipped == restored_skipped == 0


def test_empty_delta_stream():
    assert collapse(iter(())) == ({}, 0)


def test_identity_survives_rename_move_and_drive_label_change():
    original = normalize(drive_file())
    renamed = normalize(drive_file(name="summary.txt"))
    moved = normalize(
        drive_file(name="summary.txt", parent_path="/drive/root:", parent_id=ROOT_ID)
    )
    relabeled = normalize(drive_file(), drive_label="renamed-work")

    assert isinstance(original.object_identifier, UUID)
    assert original.object_identifier.version == 5
    assert original.object_identifier == renamed.object_identifier
    assert original.object_identifier == moved.object_identifier
    assert original.object_identifier == relabeled.object_identifier
    assert original.uri == "onedrive://work/Projects/report.txt"
    assert renamed.uri == "onedrive://work/Projects/summary.txt"
    assert moved.uri == "onedrive://work/summary.txt"
    assert relabeled.uri == "onedrive://renamed-work/Projects/report.txt"
    assert renamed.label == "summary.txt"


def test_distinct_items_and_sources_can_share_the_same_uri():
    original = normalize(drive_file())
    replacement = normalize(drive_file("01W6D4MGJMVNUFZ3GB7ZDJ54DXVTPDCQIX"))
    other_source = normalize(drive_file(), source=OTHER_SOURCE)

    assert original.uri == replacement.uri == other_source.uri
    identities = {
        original.object_identifier,
        replacement.object_identifier,
        other_source.object_identifier,
    }
    assert len(identities) == 3
    assert original.source == replacement.source == SOURCE
    assert other_source.source == OTHER_SOURCE
    assert original.observed_at == OBSERVED_AT


def test_root_uri_has_no_path_components_after_the_drive_label():
    result = normalize(drive_root())

    assert result.uri == "onedrive://work/"
    assert result.label == "root"


@pytest.mark.parametrize(
    ("parent_path", "name", "uri"),
    [
        ("/drive/root:", "résumé.txt", "onedrive://work/résumé.txt"),
        (
            "/drive/root:/Caf%C3%A9/Plans%20%2B%20Notes",
            "予算 #1.txt",
            "onedrive://work/Café/Plans + Notes/予算 #1.txt",
        ),
        (
            "/drive/root:/Literal%2520+Plus",
            "literal%20+plus.txt",
            "onedrive://work/Literal%20+Plus/literal%20+plus.txt",
        ),
    ],
)
def test_uri_decodes_parent_path_once_and_uses_the_graph_name(parent_path, name, uri):
    result = normalize(drive_file(name=name, parent_path=parent_path))

    assert result.uri == uri
    assert result.label == name


@pytest.mark.parametrize(
    ("file_system_info", "created", "modified"),
    [
        (
            {
                "createdDateTime": "2024-05-01T09:00:00Z",
                "lastModifiedDateTime": "2024-05-02T10:00:00Z",
            },
            datetime(2024, 5, 1, 9, tzinfo=timezone.utc),
            datetime(2024, 5, 2, 10, tzinfo=timezone.utc),
        ),
        (
            None,
            datetime(2025, 3, 2, 11, tzinfo=timezone.utc),
            datetime(2025, 3, 3, 12, tzinfo=timezone.utc),
        ),
        (
            {"lastModifiedDateTime": "2024-05-02T10:00:00Z"},
            datetime(2025, 3, 2, 11, tzinfo=timezone.utc),
            datetime(2024, 5, 2, 10, tzinfo=timezone.utc),
        ),
        (
            {"createdDateTime": "2024-05-01T09:00:00Z"},
            datetime(2024, 5, 1, 9, tzinfo=timezone.utc),
            datetime(2025, 3, 3, 12, tzinfo=timezone.utc),
        ),
    ],
    ids=[
        "device-times",
        "no-file-system-info",
        "missing-device-created",
        "missing-device-modified",
    ],
)
def test_each_device_time_takes_precedence_with_its_own_server_fallback(
    file_system_info, created, modified
):
    item = drive_file()
    if file_system_info is not None:
        item["fileSystemInfo"] = file_system_info
    original = deepcopy(item)

    result = normalize(item)

    assert result.created == created
    assert result.modified == modified
    assert result.raw == original
    assert item == original


def test_file_lifts_all_hashes_and_graph_metadata_without_changing_raw():
    item = drive_file()
    item["file"]["hashes"] = {
        "quickXorHash": "K8jUGA5dWvrCVyuNSGacezdylcQ=",
        "sha1Hash": "4CF11BFA043EF1ED81FD4BFEE024E57EC432493C",
        "sha256Hash": "AA4F84C27F309676A6986FB0996DBDD15137AF5820AAFB39834E1A0055FE4FF1",
        "crc32Hash": "87246D82",
    }
    item["createdBy"] = {
        "application": {"id": "ea06458d-1492-427b-918e-9ebda80558ef", "displayName": "Sync"},
        "user": {"id": "0191b5b3-23bd-77d1-a736-349ef2d4422b", "displayName": "Alex"},
    }
    item["lastModifiedBy"] = {
        "device": {"id": "5b25a883-59fd-4ac6-b38a-bcef7b9a2f12", "displayName": "Laptop"},
        "user": {"id": "0191b5b3-23bd-77d1-a736-349ef2d4422b", "displayName": "Alex"},
    }
    item["webUrl"] = "https://example.sharepoint.com/Documents/Projects/report.txt"
    item["eTag"] = '"{2B920FC4-E656-476D-94E2-F7526083571E},3"'
    original = deepcopy(item)

    result = normalize(item)

    attributes = result.semantic_attributes
    for name, value in original["file"]["hashes"].items():
        assert value in attributes.values(), f"{name} is missing from semantic attributes"
    for value in (
        original["id"],
        original["file"]["mimeType"],
        original["createdBy"],
        original["lastModifiedBy"],
        original["webUrl"],
    ):
        assert value in attributes.values()
    assert result.raw == original
    assert item == original


@pytest.mark.parametrize("child_count", [0, 7])
def test_folder_lifts_child_count_without_a_file_facet(child_count):
    item = {
        "id": FOLDER_ID,
        "name": "Projects",
        "parentReference": {"driveId": DRIVE_ID, "id": ROOT_ID, "path": "/drive/root:"},
        "folder": {"childCount": child_count},
    }
    original = deepcopy(item)

    result = normalize(item)

    assert result.uri == "onedrive://work/Projects"
    assert result.label == "Projects"
    assert child_count in result.semantic_attributes.values()
    assert result.raw == original
    assert item == original


@pytest.mark.parametrize("deleted_facet", [{}, {"state": "deleted"}])
def test_deleted_item_without_name_or_path_returns_none(deleted_facet):
    item = {"id": FILE_ID, "deleted": deleted_facet}
    original = deepcopy(item)

    assert normalize(item) is None
    assert item == original
