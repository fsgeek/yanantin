#!/usr/bin/env python3
"""Land complete Graph mail or calendar runs as activity facts (src/yanantin/recorder/activity/msgraph.py).

    uv run python scripts/land_msgraph.py mail|calendar

Lands every run under ~/.yanantin/collect/msgraph-<kind>/ that has MANIFEST.json (complete) and no
LANDED.json yet, oldest first, into the ActivityStreamStore on arango-objects: one fact per item
line, keyed so relanding a run writes nothing new. Writes LANDED.json (the counts) into each run.
Prints counts only, never item content.
"""

import json
import sys
from pathlib import Path

from yanantin.activity.backends.arango import ArangoDBActivityStreamStore
from yanantin.core.khipu import Khipu
from yanantin.core.registration import Registrar
from yanantin.core.storage_obfuscator import TransparentObfuscator
from yanantin.infra.config import get_database, objects_params
from yanantin.recorder.activity.msgraph import ACTIVITY_REGISTRANTS, KINDS, land_run, pending_runs, register


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in KINDS:
        print(f"usage: land_msgraph.py {'|'.join(KINDS)}", file=sys.stderr)
        return 2
    kind = argv[0]
    runs = Path.home() / f".yanantin/collect/msgraph-{kind}"
    target = objects_params()
    db = get_database(**target)
    store = ArangoDBActivityStreamStore(**target)
    registrar = Registrar(db=db, khipu=Khipu(db=db, obfuscator=TransparentObfuscator()),
                          catalog_collection=ACTIVITY_REGISTRANTS, name=f"msgraph {kind} landing",
                          description=f"lands Graph {kind} collector runs as activity facts")
    register(registrar, kind)
    for run in pending_runs(runs):
        report = land_run(store, runs, run, kind)
        (run / "LANDED.json").write_text(json.dumps(report, indent=1))
        print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
