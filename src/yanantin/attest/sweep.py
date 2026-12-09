"""One attestation sweep over a database's documents (Apacheta first; hamut'ay agreed 2026-12-02).

Read-only against the database. Everything the sweep writes is under `ledger_dir`:

    ledger.jsonl                 the ledger (yanantin.attest.ledger)
    batches/<batch>/MANIFEST.sha256
                                 exactly two lines, "<root>  merkle-root" and "<n>  documents",
                                 written before the batch's rows. It is what Tessera receipts and
                                 the ONLY source of a batch's root; a batch whose rows don't number
                                 n or don't rebuild that root is tampered. Replacing the manifest
                                 too is caught only by checking Tessera's receipt of it.
    batches/<batch>/tessera/     Tessera's request and, later, its receipt
    reports/<batch or time>.json each sweep's report

`sweep` is pure: it takes the documents as {(collection, key): (hash, author)}, where author
is the door or instance that wrote the document, or None. Findings and attestation dates
name the owner recorded in the ledger at anchor time, never the document's current author,
since a rewrite could change that. It returns the report and, when
there are new documents, the batch to anchor. `anchor` writes that batch. A ledger that does
not reproduce its roots is reported as tampered and nothing is anchored on top of it.

The report names, for each author (or collection, for documents with no author), the earliest
batch holding its documents: the date from which its records are attested. A sweep cannot see
a change made before a document's first anchor (Sut'i's request, plaza seq 364).
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from yanantin.attest.ledger import LedgerTampered, Ref, append_batch, batch_root, compare, load, owners

Docs = dict[Ref, tuple[str, str | None]]  # (collection, key) -> (document hash, author or None)


@dataclass
class Batch:
    batch: str
    new: dict[Ref, str]
    owners: dict[Ref, str | None]
    root: str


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


def manifests(ledger_dir: Path) -> tuple[dict[str, str], dict[str, int], list[str]]:
    """batch -> root and batch -> document count, from each MANIFEST.sha256; and problems."""
    roots, counts, problems = {}, {}, []
    for m in sorted((ledger_dir / "batches").glob("*/MANIFEST.sha256")):
        try:
            lines = m.read_bytes().decode("utf-8").splitlines()
        except UnicodeDecodeError:
            problems.append(f"batch {m.parent.name}: MANIFEST.sha256 is not valid UTF-8")
            continue
        parts = [ln.split("  ") for ln in lines]
        if len(parts) != 2 or parts[0][1:] != ["merkle-root"] or parts[1][1:] != ["documents"] \
                or not re.fullmatch(r"[0-9a-f]{64}", parts[0][0]) or not re.fullmatch(r"[0-9]+", parts[1][0]):
            problems.append(f"batch {m.parent.name}: MANIFEST.sha256 is malformed")
            continue
        roots[m.parent.name], counts[m.parent.name] = parts[0][0], int(parts[1][0])
    return roots, counts, problems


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


def sweep(docs: Docs, ledger_dir: Path, batch: str) -> tuple[Report, Batch | None]:
    current = {ref: h for ref, (h, _) in docs.items()}
    path = ledger_dir / "ledger.jsonl"
    roots, counts, problems = manifests(ledger_dir)
    try:
        anchored = load(path, roots)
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
    return report, Batch(batch=batch, new=f.new, owners=new_owners, root=batch_root(f.new, new_owners))


def anchor(ledger_dir: Path, b: Batch) -> Path:
    """Write the batch: MANIFEST first, then the ledger rows. Returns the batch dir."""
    d = ledger_dir / "batches" / b.batch
    d.mkdir(parents=True, exist_ok=False)
    (d / "MANIFEST.sha256").write_text(f"{b.root}  merkle-root\n{len(b.new)}  documents\n")
    written = append_batch(ledger_dir / "ledger.jsonl", b.batch, b.new, b.owners)
    if written != b.root:
        raise RuntimeError(f"batch {b.batch}: ledger root {written} != planned root {b.root}")
    return d
