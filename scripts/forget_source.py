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
BATCH = 20000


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

    deleted = {"objects": 0, "edges": 0}
    while True:
        # Edges first, so an interruption never leaves edges pointing at deleted objects.
        r = list(db.aql.execute(
            f"""FOR d IN {VIEW} SEARCH d.source == @s LIMIT @n
                LET edges = (FOR e IN Relationships FILTER e._from == d._id OR e._to == d._id
                             REMOVE e IN Relationships OPTIONS {{ignoreErrors: true}} RETURN 1)
                REMOVE d IN Objects OPTIONS {{ignoreErrors: true}}
                RETURN LENGTH(edges)""",
            bind_vars={**src, "n": BATCH}, max_runtime=1800))
        if not r:
            break
        deleted["objects"] += len(r)
        deleted["edges"] += sum(r)
        print(json.dumps(deleted), flush=True)

    db.aql.execute("FOR d IN activity_facts FILTER d.provider_id == @s REMOVE d IN activity_facts", bind_vars=src)
    db.aql.execute("REMOVE @s IN StorageRegistrants", bind_vars=src)
    print(json.dumps({**deleted, "activity_facts": facts, "registrant": "removed"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
