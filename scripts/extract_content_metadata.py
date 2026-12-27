#!/usr/bin/env python3
# scripts/extract_content_metadata.py
"""Extract embedded file metadata (PDF info/XMP, image EXIF) and land it.

Files are selected from the index (Objects on arango-objects, read only):
this machine's walk, by extension. Each is read here; the observations go
to a gzipped JSONL under ~/.yanantin/content_metadata/ (the retained raw and
the restart point). Landing is a separate, explicit step:

    uv run --extra content-metadata python scripts/extract_content_metadata.py --kinds pdf jpeg --limit 2000
    uv run python scripts/extract_content_metadata.py --from-jsonl X.jsonl.gz --smoke   # apacheta_test, dropped after
    uv run python scripts/extract_content_metadata.py --from-jsonl X.jsonl.gz --land    # production ContentMetadata

Another machine can later run the extraction half where its files live (as
scripts/walk_corpus.py does for walks, with --source set to its provider) and
ship the JSONL here for --from-jsonl --land.

Prints a JSON summary: counts, errors, field coverage (names and counts
only), throughput.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import sys
import time
import warnings
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse
from uuid import UUID, uuid4

from yanantin.collector.semantic.content_metadata.transducer import transduce
from yanantin.collector.storage.local.linux.collector import LinuxFilesystemCollector
from yanantin.core.aql import run as run_aql
from yanantin.infra.config import ApachetaDBConfig, get_database, objects_database
from yanantin.recorder.semantic.content_metadata.landing import (
    content_metadata_registrar,
    land_jsonl,
    read_jsonl,
    register,
    storage_object_key,
    write_jsonl,
)
from yanantin.recorder.storage.objects_definition import OBJECTS_FIND_VIEW

# LIKE in a view search is case-sensitive, so each spelling is its own pattern.
KINDS = {
    "pdf": ["%.pdf", "%.PDF", "%.Pdf"],
    "jpeg": ["%.jpg", "%.JPG", "%.Jpg", "%.jpeg", "%.JPEG", "%.Jpeg"],
}


def select(db, source: UUID, patterns: list[str]) -> list[tuple[str, str]]:
    """(_key, uri) of every indexed object from `source` whose name matches."""
    likes = " OR ".join(
        f'ANALYZER(LIKE(d.label, @p{i}), "identity")' for i in range(len(patterns))
    )
    binds = {f"p{i}": p for i, p in enumerate(patterns)}
    query = (f"FOR d IN {OBJECTS_FIND_VIEW} SEARCH d.source == @s AND ({likes}) "
             "RETURN [d._key, d.uri]")
    return [tuple(r) for r in run_aql(db, query, bind_vars={"s": str(source), **binds})]


def extract(rows: list[tuple[str, str]], source: UUID, out: Path) -> dict:
    """Transduce each indexed file into `out`; return throughput facts."""
    stats = {"key_mismatch": 0, "max_seconds": 0.0}
    t0 = time.monotonic()

    def _objects():
        for i, (key, uri) in enumerate(rows, 1):
            t = time.monotonic()
            obj = transduce(Path(unquote(urlparse(uri).path)), source)
            stats["max_seconds"] = max(stats["max_seconds"], time.monotonic() - t)
            # The edge must reach the indexed object; a uri that does not round
            # trip through a path would point it elsewhere.
            stats["key_mismatch"] += storage_object_key(obj) != key
            if i % 500 == 0:
                print(json.dumps({"phase": "extract", "done": i, "of": len(rows)}),
                      file=sys.stderr, flush=True)
            yield obj

    n = write_jsonl(_objects(), out)
    elapsed = time.monotonic() - t0
    return {"files": n, "seconds": round(elapsed, 1),
            "files_per_second": round(n / elapsed, 1) if elapsed else None,
            "max_seconds_one_file": round(stats["max_seconds"], 2),
            "storage_key_mismatch": stats["key_mismatch"],
            "jsonl": str(out), "jsonl_bytes": out.stat().st_size}


def coverage(jsonl: Path) -> dict:
    """Per format: counts, error sections and types, and how many files offered
    each field (section.name). Names and counts only, never values."""
    out: dict = {}
    for obj in read_jsonl(jsonl):
        f = out.setdefault(obj.format, {"files": 0, "with_errors": 0, "unopened": 0,
                                        "error_sections": Counter(), "error_types": Counter(),
                                        "fields": Counter()})
        f["files"] += 1
        f["with_errors"] += bool(obj.errors)
        f["unopened"] += "open" in obj.errors
        for section, message in obj.errors.items():
            f["error_sections"][section] += 1
            f["error_types"][message.split(":", 1)[0]] += 1
        for name, value in obj.metadata.items():
            f["fields"][name] += 1
            if isinstance(value, dict):
                for sub, v in value.items():
                    if v not in (None, "", {}, []):
                        f["fields"][f"{name}.{sub}"] += 1
    for f in out.values():
        f["error_sections"] = dict(f["error_sections"])
        f["error_types"] = dict(f["error_types"].most_common(15))
        f["distinct_fields"] = len(f["fields"])
        f["fields"] = dict(f["fields"].most_common(60))
    return out


def land(db, jsonl: Path, **names) -> dict:
    registrar = content_metadata_registrar(db, **names)
    register(registrar)
    report = land_jsonl(registrar, jsonl)
    return report.model_dump(mode="json")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kinds", nargs="+", choices=sorted(KINDS), default=sorted(KINDS))
    ap.add_argument("--limit", type=int, default=None,
                    help="random sample of at most this many files per kind (default all)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--source", type=UUID, default=None,
                    help="storage provider whose indexed files to read (default this machine's)")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--from-jsonl", type=Path, default=None, help="skip extraction; use this file")
    ap.add_argument("--smoke", action="store_true",
                    help="land into apacheta_test under per-run names, reland, then drop them")
    ap.add_argument("--land", action="store_true", help="land into production ContentMetadata")
    args = ap.parse_args()
    logging.getLogger("pypdf").setLevel(logging.ERROR)  # malformed-file chatter
    warnings.simplefilter("ignore")  # the same from Pillow; failures are recorded as errors

    summary: dict = {}
    if args.from_jsonl:
        jsonl = args.from_jsonl
    else:
        source = args.source or LinuxFilesystemCollector(Path("/")).get_provider_id()
        out_dir = Path.home() / ".yanantin" / "content_metadata"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        jsonl = args.out or out_dir / f"extract-{stamp}.jsonl.gz"
        index = objects_database()
        rng = random.Random(args.seed)
        rows: list[tuple[str, str]] = []
        summary["source"] = str(source)
        summary["indexed"] = {}
        for kind in args.kinds:
            found = select(index, source, KINDS[kind])
            summary["indexed"][kind] = len(found)
            if args.limit is not None and len(found) > args.limit:
                found = rng.sample(found, args.limit)
            rows.extend(found)
        summary["extract"] = extract(rows, source, jsonl)
    summary["coverage"] = coverage(jsonl)

    if args.smoke:
        cfg = ApachetaDBConfig()
        creds = cfg.get_test_credentials()
        db = get_database(host=cfg.host_url, db_name="apacheta_test",
                          username=creds["username"], password=creds["password"])
        sfx = uuid4().hex[:8]
        names = {"catalog": f"CMCat_{sfx}", "collection": f"CMDoc_{sfx}", "edges": f"CMRel_{sfx}"}
        try:
            summary["landing"] = land(db, jsonl, **names)
            counts = (db.collection(names["collection"]).count(),
                      db.collection(names["edges"]).count())
            land(db, jsonl, **names)
            summary["smoke"] = {
                "docs": counts[0], "edges": counts[1],
                "idempotent": counts == (db.collection(names["collection"]).count(),
                                         db.collection(names["edges"]).count()),
            }
        finally:
            for name in names.values():
                if db.has_collection(name):
                    db.delete_collection(name)
    elif args.land:
        summary["landing"] = land(objects_database(), jsonl)

    print(json.dumps(summary, indent=1), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
