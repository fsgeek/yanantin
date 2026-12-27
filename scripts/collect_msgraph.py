#!/usr/bin/env python3
"""Collect wamason.com mail or calendar into a new run directory (src/yanantin/collector/msgraph).

    uv run --with msal --with requests python scripts/collect_msgraph.py mail|calendar

Runs land in ~/.yanantin/collect/msgraph-<mail|calendar>/<UTC time>/ (0700 directory, 0600
files). Delta links come from the newest run that has a MANIFEST.json (complete); without one,
the run is a full enumeration. Credentials: the OneDrive collector's Graph sign-in
(docs/credentials.md). Prints aggregate counts only: no subjects, addresses or names.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from yanantin.collector.msgraph import calendar, mail
from yanantin.collector.msgraph.auth import make_get

COLLECTORS = {"mail": (mail.collect, mail.PREFER), "calendar": (calendar.collect, calendar.PREFER)}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in COLLECTORS:
        raise SystemExit(__doc__)
    collect, prefer = COLLECTORS[sys.argv[1]]
    runs = Path.home() / f".yanantin/collect/msgraph-{sys.argv[1]}"
    runs.mkdir(mode=0o700, parents=True, exist_ok=True)
    complete = sorted(p for p in runs.iterdir() if (p / "MANIFEST.json").exists())
    prior = json.loads((complete[-1] / "delta.json").read_text()) if complete else None
    run = runs / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest = collect(run, make_get(prefer), prior)
    print(json.dumps({"run": str(run), **{k: v for k, v in manifest.items() if not k.startswith("per_")}}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
