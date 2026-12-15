"""Merkle batches over document hashes (RFC 6962 domain separation).

A batch's root is what goes to Tessera; each document keeps its inclusion proof, so one
document can later be shown to have existed, unchanged, no later than the batch's receipt.
Leaves are hashed with prefix 0x00 and nodes with 0x01, so an interior node can never pass
for a document. An unpaired node is carried up a level unchanged.
"""

import hashlib
import json

Proof = list[tuple[str, str]]  # (side of the sibling: "L" or "R", sibling hash hex), leaf upward


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


PYTHON_JSON = "python-json-v1"  # batches before 2026-12-15
JCS = "jcs-rfc8785"  # RFC 8785 JSON Canonicalization Scheme, from 2026-12-15 (Tessera's review, point 2)
SCHEMES = (PYTHON_JSON, JCS)


def document_hash(doc: dict, scheme: str = PYTHON_JSON) -> str:
    """sha256 of the document's canonical JSON, `_rev` removed (ArangoDB's write counter, not content).

    python-json-v1: json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False), UTF-8.
    jcs-rfc8785: RFC 8785 (any conforming implementation reproduces it; numbers in ES6 form, so 1.0
    and 1 hash alike, and integers beyond 2**53 are refused rather than rounded). An unknown scheme
    raises ValueError; a document RFC 8785 can't canonicalize raises, never falls back.
    """
    body = {k: v for k, v in doc.items() if k != "_rev"}
    if scheme == PYTHON_JSON:
        return sha256_hex(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())
    if scheme == JCS:
        import rfc8785
        return sha256_hex(rfc8785.dumps(body))
    raise ValueError(f"unknown hash scheme {scheme!r}; known: {SCHEMES}")


def _leaf(h: str) -> bytes:
    return hashlib.sha256(b"\x00" + bytes.fromhex(h)).digest()


def _node(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def _levels(leaves: list[str]) -> list[list[bytes]]:
    if not leaves:
        raise ValueError("a batch needs at least one document")
    levels = [[_leaf(h) for h in leaves]]
    while len(levels[-1]) > 1:
        row = levels[-1]
        levels.append([_node(row[i], row[i + 1]) if i + 1 < len(row) else row[i]
                       for i in range(0, len(row), 2)])
    return levels


def merkle_root(leaves: list[str]) -> str:
    return _levels(leaves)[-1][0].hex()


def inclusion_proof(leaves: list[str], index: int) -> Proof:
    proof: Proof = []
    for row in _levels(leaves)[:-1]:
        sibling = index ^ 1
        if sibling < len(row):
            proof.append(("L" if sibling < index else "R", row[sibling].hex()))
        index //= 2
    return proof


def _digest(h: str) -> bytes | None:
    """32 bytes from 64 hex characters, or None for anything else."""
    try:
        b = bytes.fromhex(h)
    except (TypeError, ValueError):
        return None
    return b if len(b) == 32 else None


def verify(leaf: str, proof: Proof, root: str) -> bool:
    """True only if leaf, every step and root are well formed and the proof leads to root.
    A malformed proof is refused, never read leniently (Codex's independent tests, 2026-12-02)."""
    d = _digest(leaf)
    if d is None:
        return False
    h = hashlib.sha256(b"\x00" + d).digest()
    for step in proof:
        if not (isinstance(step, (tuple, list)) and len(step) == 2 and step[0] in ("L", "R")):
            return False
        s = _digest(step[1])
        if s is None:
            return False
        h = _node(s, h) if step[0] == "L" else _node(h, s)
    return h.hex() == root
