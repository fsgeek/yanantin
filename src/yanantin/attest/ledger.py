"""The attestation ledger: which documents are anchored, with what hash, in which batch.

A plain, append-only JSON-lines file any reader can check without yanantin's code
(hamut'ay's request, 2026-12-04). One line per anchored document:

    {"collection", "key", "hash", "owner", "batch", "proof"}

`hash` is merkle.document_hash: sha256 of the document's canonical JSON (keys sorted,
separators "," and ":", UTF-8, `_rev` removed). `owner` is who wrote the document as of its
anchor (a door or instance name, or null), so a later rewrite can't change whom a finding
names. The Merkle leaf is entry_hash(collection, key, hash, owner), so label and owner are
bound as well as the content, and `proof` leads from that leaf
to the batch root. Each batch's root is what Tessera receipts, and the receipt is the only
trusted time: a document was anchored no later than its batch's receipt. The ledger needs
no protection of its own: a line whose collection, key, hash, owner or proof is edited no longer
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
import re
from dataclasses import dataclass
from pathlib import Path

from yanantin.attest.merkle import PYTHON_JSON, inclusion_proof, merkle_root, sha256_hex

Ref = tuple[str, str]  # (collection, _key)


def _no_repeated_fields(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise LedgerTampered([f"a row repeats a field: {sorted({k for k in keys if keys.count(k) > 1})}"])
    return dict(pairs)


_ROW_FIELDS = {"collection", "key", "hash", "owner", "batch", "proof"}
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _row_problem(e) -> str | None:
    """None if e is a well-formed ledger row; otherwise what is wrong with it."""
    if not isinstance(e, dict) or set(e) != _ROW_FIELDS:
        return f"a row does not have exactly the fields {sorted(_ROW_FIELDS)}"
    if not all(isinstance(e[f], str) for f in ("collection", "key", "batch")):
        return "a row's collection, key or batch is not a string"
    if not (isinstance(e["hash"], str) and _HEX64.fullmatch(e["hash"])):
        return f"{e['collection']}/{e['key']}: hash is not 64 lowercase hex characters"
    if not (e["owner"] is None or isinstance(e["owner"], str)):
        return f"{e['collection']}/{e['key']}: owner is neither a string nor null"
    if not isinstance(e["proof"], list):
        return f"{e['collection']}/{e['key']}: proof is not a list"
    return None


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


def entry_hash(collection: str, key: str, document_hash: str, owner: str | None = None,
               scheme: str | None = None) -> str:
    """The Merkle leaf for one ledger line: sha256 of the canonical JSON list
    [collection, key, document_hash, owner] (separators "," and ":", UTF-8; owner may be null).
    For a batch hashed under any scheme but python-json-v1 (merkle.SCHEMES), the list is
    [collection, key, document_hash, owner, scheme]: the scheme is bound into every leaf, so a
    manifest whose scheme line is relabelled no longer rebuilds its root (Codex, 2026-12-15).
    python-json-v1 batches keep the four-element leaf, so their existing proofs stay valid."""
    fields = [collection, key, document_hash, owner]
    if scheme is not None and scheme != PYTHON_JSON:
        fields.append(scheme)
    return sha256_hex(json.dumps(fields, separators=(",", ":"), ensure_ascii=False).encode())


def compare(current: dict[Ref, str], anchored: dict[Ref, str]) -> Findings:
    """current and anchored map (collection, key) -> document hash."""
    return Findings(
        changed=sorted(r for r, h in anchored.items() if r in current and current[r] != h),
        missing=sorted(r for r in anchored if r not in current),
        new={r: current[r] for r in sorted(current) if r not in anchored},
    )


def load(path: Path, roots: dict[str, str], schemes: dict[str, str] | None = None) -> dict[Ref, str]:
    """(collection, key) -> anchored hash, after checking the whole ledger against `roots`
    (batch -> root, taken from the batches' Tessera receipts) and `schemes` (batch -> hash scheme,
    from the same manifests; a batch not named is python-json-v1). Raises LedgerTampered."""
    schemes = schemes or {}
    batches: dict[str, list[dict]] = {}
    if path.exists():
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            raise LedgerTampered(["the ledger is not valid UTF-8"])
        for line in text.splitlines():
            if line.strip():
                try:
                    e = json.loads(line, object_pairs_hook=_no_repeated_fields)
                except json.JSONDecodeError:
                    raise LedgerTampered(["a row is not valid JSON"])
                if (problem := _row_problem(e)):
                    raise LedgerTampered([problem])
                batches.setdefault(e["batch"], []).append(e)
    problems = [f"batch {b} has rows but no receipted root" for b in batches if b not in roots]
    problems += [f"batch {b} is receipted but has no rows" for b in roots if b not in batches]
    anchored: dict[Ref, str] = {}
    for b, rows in batches.items():
        refs = [(e["collection"], e["key"]) for e in rows]
        if refs != sorted(refs):
            problems.append(f"batch {b}: rows are not in (collection, key) order")
        leaves = [entry_hash(e["collection"], e["key"], e["hash"], e["owner"], schemes.get(b)) for e in rows]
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


def batch_root(new: dict[Ref, str], owners: dict[Ref, str | None] | None = None,
               scheme: str | None = None) -> str:
    """The root append_batch would write for these documents."""
    owners = owners or {}
    return merkle_root([entry_hash(c, k, new[(c, k)], owners.get((c, k)), scheme) for c, k in sorted(new)])


def owners(path: Path) -> dict[Ref, str | None]:
    """(collection, key) -> owner as anchored. Call load() first: this trusts the rows."""
    out: dict[Ref, str | None] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                e = json.loads(line)
                out.setdefault((e["collection"], e["key"]), e.get("owner"))
    return out


def append_batch(path: Path, batch: str, new: dict[Ref, str],
                 owners: dict[Ref, str | None] | None = None, scheme: str | None = None) -> str:
    """Append one batch of new documents, in (collection, key) order; return its root."""
    if not new:
        raise ValueError("an empty batch has no root")
    owners = owners or {}
    refs = sorted(new)
    leaves = [entry_hash(c, k, new[(c, k)], owners.get((c, k)), scheme) for c, k in refs]
    root = merkle_root(leaves)
    with path.open("a") as f:
        for i, (collection, key) in enumerate(refs):
            f.write(json.dumps({"collection": collection, "key": key, "hash": new[(collection, key)],
                                "owner": owners.get((collection, key)), "batch": batch,
                                "proof": inclusion_proof(leaves, i)}, sort_keys=True) + "\n")
    return root
