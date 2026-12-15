"""One attestation sweep over a database's documents (Apacheta first; hamut'ay agreed 2026-12-02).

Read-only against the database. Everything the sweep writes is under `ledger_dir`:

    ledger.jsonl                 the ledger (yanantin.attest.ledger)
    batches/<batch>/MANIFEST.sha256
                                 "<root>  merkle-root" and "<n>  documents", and from 2026-12-15 a third
                                 line "<scheme>  hash-scheme" naming how its documents were hashed
                                 (merkle.SCHEMES). A two-line manifest means python-json-v1. Written
                                 before the batch's rows. It is what Tessera receipts and the ONLY
                                 source of a batch's root and scheme; a batch whose rows don't number n
                                 or don't rebuild that root is tampered. Replacing the manifest too is
                                 caught only by checking Tessera's receipt of it.
    batches/<batch>/tessera/     Tessera's request and, later, its receipt
    reports/<batch or time>.json each sweep's report

`sweep` is pure: it takes the documents as {(collection, key): (hashes, author)}, where hashes
maps each scheme in merkle.SCHEMES to the document's hash under it, and author is the door or
instance that wrote the document, or None. An anchored document is compared under its own
batch's scheme, so batches anchored under different schemes stay valid side by side; new
documents are anchored under `scheme`. Findings and attestation dates name the owner recorded
in the ledger at anchor time, never the document's current author, since a rewrite could change
that. It returns the report and, when there are new documents, the batch to anchor. `anchor`
writes that batch. A ledger that does not reproduce its roots is reported as tampered and
nothing is anchored on top of it.

The report names, for each author (or collection, for documents with no author), the earliest
batch holding its documents: the date from which its records are attested. A sweep cannot see
a change made before a document's first anchor (Sut'i's request, plaza seq 364).
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from yanantin.attest.ledger import LedgerTampered, Ref, append_batch, batch_root, compare, load, owners
from yanantin.attest.merkle import JCS, PYTHON_JSON, SCHEMES

Docs = dict[Ref, tuple[dict[str, str], str | None]]  # (collection, key) -> ({scheme: hash}, author or None)


@dataclass
class Batch:
    batch: str
    new: dict[Ref, str]
    owners: dict[Ref, str | None]
    root: str
    scheme: str = JCS


@dataclass
class Report:
    batch: str
    documents: int
    anchored_before: int
    changed: list[dict] = field(default_factory=list)
    missing: list[dict] = field(default_factory=list)
    new: int = 0
    tampered: list[str] = field(default_factory=list)
    attested_from: dict[str, str] = field(default_factory=dict)  # author or "collection:<name>" -> batch


def manifests(ledger_dir: Path) -> tuple[dict[str, str], dict[str, int], dict[str, str], list[str]]:
    """batch -> root, batch -> document count, batch -> hash scheme, from each MANIFEST.sha256; and problems."""
    roots, counts, schemes, problems = {}, {}, {}, []
    for m in sorted((ledger_dir / "batches").glob("*/MANIFEST.sha256")):
        try:
            lines = m.read_bytes().decode("utf-8").splitlines()
        except UnicodeDecodeError:
            problems.append(f"batch {m.parent.name}: MANIFEST.sha256 is not valid UTF-8")
            continue
        parts = [ln.split("  ") for ln in lines]
        ok = (len(parts) in (2, 3) and parts[0][1:] == ["merkle-root"] and parts[1][1:] == ["documents"]
              and re.fullmatch(r"[0-9a-f]{64}", parts[0][0]) is not None
              and re.fullmatch(r"[0-9]+", parts[1][0]) is not None
              and (len(parts) == 2 or (parts[2][1:] == ["hash-scheme"] and parts[2][0] in SCHEMES)))
        if not ok:
            problems.append(f"batch {m.parent.name}: MANIFEST.sha256 is malformed")
            continue
        b = m.parent.name
        roots[b], counts[b] = parts[0][0], int(parts[1][0])
        schemes[b] = parts[2][0] if len(parts) == 3 else PYTHON_JSON
    return roots, counts, schemes, problems


def ledger_batches(ledger_dir: Path) -> dict[Ref, str]:
    """(collection, key) -> the batch that first anchored it."""
    first: dict[Ref, str] = {}
    path = ledger_dir / "ledger.jsonl"
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                e = json.loads(line)
                first.setdefault((e["collection"], e["key"]), e["batch"])
    return first


def _owner(ref: Ref, author: str | None) -> str:
    return author if author else f"collection:{ref[0]}"


def sweep(docs: Docs, ledger_dir: Path, batch: str, scheme: str = JCS) -> tuple[Report, Batch | None]:
    if scheme not in SCHEMES:
        raise ValueError(f"unknown hash scheme {scheme!r}; known: {SCHEMES}")
    path = ledger_dir / "ledger.jsonl"
    roots, counts, schemes, problems = manifests(ledger_dir)
    try:
        anchored = load(path, roots, schemes)
    except LedgerTampered as e:
        problems += e.problems
        anchored = {}
    first = ledger_batches(ledger_dir)
    per_batch: dict[str, int] = {}
    for b in first.values():
        per_batch[b] = per_batch.get(b, 0) + 1
    problems += [f"batch {b}: {per_batch.get(b, 0)} rows, manifest says {n}"
                 for b, n in counts.items() if per_batch.get(b, 0) != n]
    if problems:
        return Report(batch=batch, documents=len(docs), anchored_before=0, tampered=problems), None
    # Each document's current hash under the scheme that matters for it: its anchoring batch's,
    # or the new scheme if it isn't anchored yet.
    current = {ref: hashes[schemes[first[ref]]] if ref in anchored else hashes[scheme]
               for ref, (hashes, _) in docs.items()}
    owner_at_anchor = owners(path)
    f = compare(current, anchored)
    report = Report(batch=batch, documents=len(docs), anchored_before=len(anchored), new=len(f.new),
                    changed=[{"collection": c, "key": k, "owner": owner_at_anchor.get((c, k))} for c, k in f.changed],
                    missing=[{"collection": c, "key": k, "owner": owner_at_anchor.get((c, k))} for c, k in f.missing])
    new_owners = {ref: docs[ref][1] for ref in f.new}
    for ref, b in list(first.items()) + [(ref, batch) for ref in f.new]:
        owner = _owner(ref, owner_at_anchor.get(ref) if ref in owner_at_anchor else new_owners.get(ref))
        if owner not in report.attested_from or b < report.attested_from[owner]:
            report.attested_from[owner] = b
    if not f.new:
        return report, None
    return report, Batch(batch=batch, new=f.new, owners=new_owners,
                         root=batch_root(f.new, new_owners, scheme), scheme=scheme)


def anchor(ledger_dir: Path, b: Batch) -> Path:
    """Write the batch: MANIFEST first (with its hash scheme), then the ledger rows. Returns the batch dir."""
    d = ledger_dir / "batches" / b.batch
    d.mkdir(parents=True, exist_ok=False)
    lines = f"{b.root}  merkle-root\n{len(b.new)}  documents\n"
    if b.scheme != PYTHON_JSON:
        lines += f"{b.scheme}  hash-scheme\n"
    (d / "MANIFEST.sha256").write_text(lines)
    written = append_batch(ledger_dir / "ledger.jsonl", b.batch, b.new, b.owners, b.scheme)
    if written != b.root:
        raise RuntimeError(f"batch {b.batch}: ledger root {written} != planned root {b.root}")
    return d
