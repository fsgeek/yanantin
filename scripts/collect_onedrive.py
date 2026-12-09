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

import msal
import requests

from yanantin.collector.storage.cloud.onedrive.collector import collect

SECRETS = Path.home() / ".yanantin/config/secrets"
RUNS = Path.home() / ".yanantin/collect/onedrive"


def make_get():
    cfg = json.loads((SECRETS / "msgraph.json").read_text())
    cache = msal.SerializableTokenCache()
    cache.deserialize((SECRETS / "msgraph-cache.bin").read_text())
    app = msal.PublicClientApplication(cfg["client_id"], authority=cfg["authority"], token_cache=cache)
    account = app.get_accounts()[0]
    session = requests.Session()

    def get(url):
        tok = app.acquire_token_silent(cfg["scope"], account=account)
        if not tok or "access_token" not in tok:
            raise SystemExit("Graph token refresh failed: sign in again (docs/credentials.md)")
        if cache.has_state_changed:
            (SECRETS / "msgraph-cache.bin").write_text(cache.serialize())
        r = session.get(url, headers={"Authorization": "Bearer " + tok["access_token"]}, timeout=120)
        try:
            body = r.json()
        except ValueError:
            body = {}
        return r.status_code, dict(r.headers), body
    return get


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
