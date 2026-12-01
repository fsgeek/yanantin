"""Forget one source entirely: its Objects, the edges touching them, its activity facts,
and its registrant. For mindful forgetting, the owner's choice not to keep a machine.

This is NOT deduplication. Copies are custody (docs/north-star.md) and are never
removed for being copies. This removes a source its owner chose to forget.
The nightly dumps still hold it until they expire; that is when the forgetting ends.

    uv run python scripts/forget_source.py PROVIDER_ID            # counts only
    uv run python scripts/forget_source.py PROVIDER_ID --forget   # delete
"""

import argparse
import json
import sys

from yanantin.infra.config import objects_database

VIEW = "objects_find_md"
BATCH = 2000  # ~8 s a batch; 20000 outran the driver's 60 s client timeout


def _remove(db, keys: list[str], deleted: dict) -> None:
    """Remove these Objects and every edge touching them; count only what existed.
    Edges go first in the same query, so an interruption never strands an edge."""
    # Two objects in one batch can share an edge, so edges are gathered unique first.
    objects, edges = list(db.aql.execute(
        """LET ids = (FOR k IN @keys LET d = DOCUMENT(Objects, k) FILTER d != null RETURN d._id)
           LET es = UNIQUE(FLATTEN(FOR id IN ids RETURN (
                      FOR e IN Relationships FILTER e._from == id OR e._to == id RETURN e._key)))
           LET re = (FOR k IN es REMOVE k IN Relationships RETURN 1)
           LET ro = (FOR id IN ids REMOVE PARSE_IDENTIFIER(id).key IN Objects RETURN 1)
           RETURN [LENGTH(ro), LENGTH(re)]""",
        bind_vars={"keys": keys}, max_runtime=600))[0]
    deleted["objects"] += objects
    deleted["edges"] += edges
    print(json.dumps(deleted), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("provider_id")
    ap.add_argument("--forget", action="store_true")
    args = ap.parse_args()
    db = objects_database()
    src = {"s": args.provider_id}

    reg = list(db.aql.execute("FOR r IN StorageRegistrants FILTER r._key == @s RETURN r.registrant_name",
                              bind_vars=src))
    if not reg:
        sys.exit(f"no registrant {args.provider_id}")
    objects = list(db.aql.execute(f"FOR d IN {VIEW} SEARCH d.source == @s COLLECT WITH COUNT INTO n RETURN n",
                                  bind_vars=src))[0]
    facts = list(db.aql.execute("FOR d IN activity_facts FILTER d.provider_id == @s COLLECT WITH COUNT INTO n RETURN n",
                                bind_vars=src))[0]
    print(json.dumps({"registrant": reg[0], "objects": objects, "activity_facts": facts}))
    if not args.forget:
        return 0

    # One streamed read of the keys; the view lags deletes, so it is never re-queried mid-run.
    keys = db.aql.execute(f"FOR d IN {VIEW} SEARCH d.source == @s RETURN d._key",
                          bind_vars=src, stream=True, batch_size=BATCH, ttl=3600)
    deleted = {"objects": 0, "edges": 0}
    chunk: list[str] = []
    for key in keys:
        chunk.append(key)
        if len(chunk) == BATCH:
            _remove(db, chunk, deleted)
            chunk = []
    if chunk:
        _remove(db, chunk, deleted)

    db.aql.execute("FOR d IN activity_facts FILTER d.provider_id == @s REMOVE d IN activity_facts", bind_vars=src)
    db.aql.execute("REMOVE @s IN StorageRegistrants", bind_vars=src)
    print(json.dumps({**deleted, "activity_facts": facts, "registrant": "removed"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
