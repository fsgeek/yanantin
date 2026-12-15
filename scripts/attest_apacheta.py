#!/usr/bin/env python3
"""Run one attestation sweep over Apacheta, read-only (src/yanantin/attest/sweep.py).

    uv run python scripts/attest_apacheta.py [--dry-run]

Credentials: ~/.yanantin/config/secrets/apacheta-attest-ro (`user:password`, issued by
hamut'ay 2026-12-09, `ro` on apacheta only). Ledger and reports: ~/.yanantin/attest/apacheta/.
A new batch's root goes to Tessera (deploy/tessera_receipt.py); a failed submission is
reported and retried by `tessera_receipt.py fetch`/a later run, never fatal.
"""

import argparse
import importlib.util
import json
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from arango import ArangoClient

from yanantin.attest.merkle import SCHEMES, document_hash
from yanantin.attest.sweep import anchor, sweep

CREDS = Path.home() / ".yanantin/config/secrets/apacheta-attest-ro"
LEDGER = Path.home() / ".yanantin/attest/apacheta"
REPO = Path(__file__).resolve().parents[1]
FINDING = 3  # exit code for a finding; anything else nonzero is an error, never a finding


def read_documents():
    user, password = CREDS.read_text().strip().split(":", 1)
    db = ArangoClient(hosts="http://127.0.0.1:8529").db("apacheta", username=user, password=password)
    docs = {}
    for c in db.collections():
        if c["name"].startswith("_"):
            continue
        for d in db.aql.execute("FOR d IN @@c RETURN d", bind_vars={"@c": c["name"]}, stream=True, ttl=600):
            author = (d.get("provenance") or {}).get("author_instance_id") if isinstance(d.get("provenance"), dict) else None
            docs[(c["name"], d["_key"])] = ({s: document_hash(d, s) for s in SCHEMES}, author)
    return docs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="report only; anchor and submit nothing")
    args = ap.parse_args()
    batch = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    LEDGER.mkdir(parents=True, exist_ok=True)
    report, b = sweep(read_documents(), LEDGER, batch)
    out = asdict(report)
    if b and not args.dry_run:
        d = anchor(LEDGER, b)
        out["root"] = b.root
        spec = importlib.util.spec_from_file_location("tessera_receipt", REPO / "deploy/tessera_receipt.py")
        tr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tr)
        try:
            tr.submit(d)
            out["tessera"] = json.loads((d / "tessera/request.json").read_text()).get("http_status")
        except SystemExit:
            out["tessera"] = "submit failed; retry later"
    out["dry_run"] = args.dry_run
    if not args.dry_run:
        (LEDGER / "reports").mkdir(exist_ok=True)
        (LEDGER / "reports" / f"{batch}.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))
    return FINDING if report.tampered or report.changed or report.missing else 0


if __name__ == "__main__":
    sys.exit(main())
