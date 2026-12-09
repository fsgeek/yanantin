#!/usr/bin/env python3
"""Land complete OneDrive runs into arango-objects (src/yanantin/recorder/storage/cloud/onedrive).

    uv run python scripts/land_onedrive.py

Lands every run under ~/.yanantin/collect/onedrive/ that has MANIFEST.json (complete) and no
LANDED.json yet, oldest first. Per run: one Object per live item (identity = the item's
OneDrive id), a `records` edge from the recorder and a `contains` edge from the parent folder,
deleted items marked on their existing Object (never removed), and a walk fact so find's
coverage shows when OneDrive was last observed. Idempotent: relanding a run writes the same
keys.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid5

from yanantin.activity.backends.arango import ArangoDBActivityStreamStore
from yanantin.activity.models import FactRecord
from yanantin.core.khipu import Khipu
from yanantin.core.registration import Registrar
from yanantin.core.storage_obfuscator import TransparentObfuscator
from yanantin.infra.config import get_database, objects_params
from yanantin.recorder.storage.cloud.onedrive.normalize import collapse, normalize_item, object_key
from yanantin.recorder.storage.local.linux.normalize import NAMESPACE
from yanantin.recorder.storage.objects_definition import CONTAINS_RELATION, OBJECTS_DEFINITION

RUNS = Path.home() / ".yanantin/collect/onedrive"
DRIVE_LABEL = "OneDrive-wamason"
RECORDER_ID = uuid5(NAMESPACE, "onedrive-recorder")
CHUNK = 10_000


def main() -> int:
    target = objects_params()
    db = get_database(**target)
    store = ArangoDBActivityStreamStore(**target)
    registrar = Registrar(db=db, khipu=Khipu(db=db, obfuscator=TransparentObfuscator()),
                          catalog_collection="StorageRegistrants", name="onedrive landing",
                          description="lands OneDrive collector runs", owned_collection="Objects",
                          owned_edge_collection="Relationships", owned_definition=OBJECTS_DEFINITION)
    pending = sorted(p for p in RUNS.iterdir() if (p / "MANIFEST.json").exists() and not (p / "LANDED.json").exists())
    for run in pending:
        drive_id = json.loads((run / "drive.json").read_text())["id"]
        source = uuid5(NAMESPACE, f"onedrive-collector:{drive_id}")
        if registrar.lookup_by_identifier(RECORDER_ID) is None:
            registrar.register(registrant_id=RECORDER_ID, registrant_name="onedrive recorder",
                               registrant_kind="provider", description="records OneDrive runs into Objects",
                               contributes_to=[])
        if registrar.lookup_by_identifier(source) is None:
            registrar.register(registrant_id=source, registrant_name=f"microsoft-graph onedrive collector ({DRIVE_LABEL})",
                               registrant_kind="provider", contributes_to=[],
                               description=f"OneDrive drive {drive_id} via Graph delta (wamason.com)")
        observed = datetime.strptime(run.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        with (run / "items.jsonl").open() as f:
            latest, skipped = collapse(json.loads(line) for line in f)
        objects, edges, deleted, landed = [], [], 0, 0

        def flush():
            nonlocal landed
            if objects:
                landed += registrar.contribute_many(source, objects, chunk_size=CHUNK)
                objects.clear()
            if edges:
                landed += registrar.contribute_edge_many(RECORDER_ID, edges, chunk_size=CHUNK)
                edges.clear()

        for item_id, item in latest.items():
            key = object_key(source, item_id)
            obj = normalize_item(item, source=source, drive_label=DRIVE_LABEL, observed_at=observed)
            if obj is None:
                if db.collection("Objects").has(key):
                    db.collection("Objects").update({"_key": key, "deleted": {**(item.get("deleted") or {}),
                                                     "observed_at": observed.isoformat()}})
                    deleted += 1
                continue
            objects.append({"_key": key, **obj.to_contribution_fields()})
            edges.append({"from_ref": f"entities/{RECORDER_ID}", "to_ref": f"Objects/{key}", "relation_type": "records"})
            parent = (item.get("parentReference") or {}).get("id")
            if parent and "root" not in item:
                edges.append({"from_ref": f"Objects/{object_key(source, parent)}", "to_ref": f"Objects/{key}",
                              "relation_type": CONTAINS_RELATION})
            if len(objects) >= CHUNK:
                flush()
        flush()
        manifest = json.loads((run / "MANIFEST.json").read_text())
        walk = {"started": observed.isoformat(), "all_names": True, "kind": "graph-delta",
                "started_from": manifest.get("started_from"), "run": run.name, "alias": DRIVE_LABEL}
        store.store_fact(FactRecord(provider_id=source, timestamp=datetime.now(timezone.utc),
                                    data={"walk": walk, "landing": {"items": len(latest), "skipped_no_id": skipped,
                                                                    "deleted_marked": deleted, "docs_landed": landed}}))
        report = {"run": run.name, "unique_items": len(latest), "skipped_no_id": skipped,
                  "deleted_marked": deleted, "docs_landed": landed}
        (run / "LANDED.json").write_text(json.dumps(report, indent=1))
        print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
