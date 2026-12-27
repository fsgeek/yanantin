#!/usr/bin/env python3
"""Collect wamason.com's OneDrive into a new run directory (src/yanantin/collector/storage/cloud/onedrive).

    uv run --with msal --with requests python scripts/collect_onedrive.py

Runs land in ~/.yanantin/collect/onedrive/<UTC time>/. The delta link comes from the newest run
that has a MANIFEST.json (complete); without one, the run is a full enumeration. Credentials:
~/.yanantin/config/secrets/msgraph.json and msgraph-cache.bin (docs/credentials.md).
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from yanantin.collector.msgraph.auth import make_get
from yanantin.collector.storage.cloud.onedrive.collector import collect

RUNS = Path.home() / ".yanantin/collect/onedrive"


def main() -> int:
    RUNS.mkdir(parents=True, exist_ok=True)
    complete = sorted(p for p in RUNS.iterdir() if (p / "MANIFEST.json").exists() and (p / "delta.json").exists())
    delta_link = json.loads((complete[-1] / "delta.json").read_text())["deltaLink"] if complete else None
    run = RUNS / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest = collect(run, make_get(), delta_link)
    print(json.dumps({"run": str(run), **manifest}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
