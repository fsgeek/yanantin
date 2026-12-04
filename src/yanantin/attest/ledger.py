"""The attestation ledger: which documents are anchored, with what hash, in which batch.

A plain, append-only JSON-lines file any reader can check without yanantin's code
(hamut'ay's request, 2026-12-04). One line per anchored document:

    {"collection", "key", "hash", "batch", "proof"}

`hash` is merkle.document_hash: sha256 of the document's canonical JSON (keys sorted,
separators "," and ":", UTF-8, `_rev` removed). The Merkle leaf is entry_hash(collection,
key, hash), so the label is bound as well as the content, and `proof` leads from that leaf
to the batch root. Each batch's root is what Tessera receipts, and the receipt is the only
trusted time: a document was anchored no later than its batch's receipt. The ledger needs
no protection of its own: a line whose collection, key, hash or proof is edited no longer
proves into its batch's receipted root. (`batch` names the receipt to check against.)

The sweep never trusts the ledger as written: `load` rebuilds every batch from its rows and
requires each to reproduce its receipted root exactly, so an edited, removed or added row,
a row moved within its batch, a row that repeats a JSON field (readers could disagree on it), a document anchored twice, a batch without a receipt, or a receipt without
its batch, raises LedgerTampered, itself a finding. The order of whole batches in the file
carries no claim: each batch verifies on its own. (Found by Codex's independent tests,
2026-12-04.) What `load` cannot see is the ledger and its receipts removed together; copies
held by other custodians cover that, as copies are custody.

A sweep compares the database's documents now against the ledger. An anchored document
whose hash differs is `changed`; one no longer present is `missing`. Both are findings.
Documents not yet anchored are `new` and go into the next batch. A sweep cannot see a change
made before a document's first anchor.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from yanantin.attest.merkle import inclusion_proof, merkle_root, sha256_hex

Ref = tuple[str, str]  # (collection, _key)


def _no_repeated_fields(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise LedgerTampered([f"a row repeats a field: {sorted({k for k in keys if keys.count(k) > 1})}"])
    return dict(pairs)


class LedgerTampered(Exception):
    """The ledger does not reproduce its receipted roots. Each problem is in .problems."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Findings:
    changed: list[Ref]
    missing: list[Ref]
    new: dict[Ref, str]


def entry_hash(collection: str, key: str, document_hash: str) -> str:
    """The Merkle leaf for one ledger line: sha256 of the canonical JSON list
    [collection, key, document_hash] (separators "," and ":", UTF-8)."""
    return sha256_hex(json.dumps([collection, key, document_hash], separators=(",", ":"),
                                 ensure_ascii=False).encode())


def compare(current: dict[Ref, str], anchored: dict[Ref, str]) -> Findings:
    """current and anchored map (collection, key) -> document hash."""
    return Findings(
        changed=sorted(r for r, h in anchored.items() if r in current and current[r] != h),
        missing=sorted(r for r in anchored if r not in current),
        new={r: current[r] for r in sorted(current) if r not in anchored},
    )


def load(path: Path, roots: dict[str, str]) -> dict[Ref, str]:
    """(collection, key) -> anchored hash, after checking the whole ledger against `roots`
    (batch -> root, taken from the batches' Tessera receipts). Raises LedgerTampered."""
    batches: dict[str, list[dict]] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                e = json.loads(line, object_pairs_hook=_no_repeated_fields)
                batches.setdefault(e["batch"], []).append(e)
    problems = [f"batch {b} has rows but no receipted root" for b in batches if b not in roots]
    problems += [f"batch {b} is receipted but has no rows" for b in roots if b not in batches]
    anchored: dict[Ref, str] = {}
    for b, rows in batches.items():
        refs = [(e["collection"], e["key"]) for e in rows]
        if refs != sorted(refs):
            problems.append(f"batch {b}: rows are not in (collection, key) order")
        leaves = [entry_hash(e["collection"], e["key"], e["hash"]) for e in rows]
        if b in roots and merkle_root(leaves) != roots[b]:
            problems.append(f"batch {b}: rows do not rebuild the receipted root")
        for i, e in enumerate(rows):
            if e["proof"] != [list(step) for step in inclusion_proof(leaves, i)]:
                problems.append(f"batch {b}: proof for {e['collection']}/{e['key']} does not match its row")
            ref = (e["collection"], e["key"])
            if ref in anchored:
                problems.append(f"{ref[0]}/{ref[1]} is anchored more than once")
            anchored[ref] = e["hash"]
    if problems:
        raise LedgerTampered(problems)
    return anchored


def append_batch(path: Path, batch: str, new: dict[Ref, str]) -> str:
    """Append one batch of new documents, in (collection, key) order; return its root."""
    if not new:
        raise ValueError("an empty batch has no root")
    refs = sorted(new)
    leaves = [entry_hash(c, k, new[(c, k)]) for c, k in refs]
    root = merkle_root(leaves)
    with path.open("a") as f:
        for i, (collection, key) in enumerate(refs):
            f.write(json.dumps({"collection": collection, "key": key, "hash": new[(collection, key)],
                                "batch": batch, "proof": inclusion_proof(leaves, i)}, sort_keys=True) + "\n")
    return root
