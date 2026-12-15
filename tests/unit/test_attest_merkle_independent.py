"""Contract tests for document membership in an anchored Merkle batch."""

from copy import deepcopy
from hashlib import sha256

import pytest

from yanantin.attest.merkle import document_hash, inclusion_proof, merkle_root, verify


@pytest.fixture
def leaves():
    return [document_hash({"_key": key, "text": key.upper()}) for key in "abcde"]


def test_document_hash_canonicalizes_json_and_ignores_storage_revision():
    doc = {"payload": {"z": [1, 2], "a": True}, "_rev": "old", "_key": "record"}
    rewritten = {"_key": "record", "_rev": "new", "payload": {"a": True, "z": [1, 2]}}
    canonical_json = b'{"_key":"record","payload":{"a":true,"z":[1,2]}}'

    assert document_hash(doc) == document_hash(rewritten) == sha256(canonical_json).hexdigest()


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("_key", "another-record"),
        ("_id", "archive/record"),
        ("payload", {"text": "rewritten", "_rev": "cited-1", "items": [1, 2]}),
        ("payload", {"text": "original", "_rev": "cited-2", "items": [1, 2]}),
        ("payload", {"text": "original", "_rev": "cited-1", "items": [2, 1]}),
    ],
    ids=["key", "document-id", "text", "nested-revision", "array-order"],
)
def test_anchored_proof_rejects_content_rewrites(leaves, field, replacement):
    original = {
        "_key": "record",
        "_id": "apacheta/record",
        "_rev": "storage-1",
        "payload": {"text": "original", "_rev": "cited-1", "items": [1, 2]},
    }
    batch = [leaves[0], document_hash(original), leaves[1]]
    root = merkle_root(batch)
    proof = inclusion_proof(batch, 1)

    revised = deepcopy(original)
    revised["_rev"] = "storage-2"
    assert verify(document_hash(revised), proof, root) is True

    revised[field] = replacement
    assert verify(document_hash(revised), proof, root) is False


def test_root_and_proofs_follow_domain_separation_and_odd_carry():
    digests = [sha256(bytes([byte])).hexdigest() for byte in range(5)]
    a, b, c, d, e = [sha256(b"\x00" + bytes.fromhex(digest)).digest() for digest in digests]
    ab = sha256(b"\x01" + a + b).digest()
    cd = sha256(b"\x01" + c + d).digest()
    abcd = sha256(b"\x01" + ab + cd).digest()
    expected_root = sha256(b"\x01" + abcd + e).hexdigest()

    assert merkle_root(digests) == expected_root
    for index, digest in enumerate(digests):
        assert verify(digest, inclusion_proof(digests, index), expected_root) is True
    assert len(inclusion_proof(digests, 4)) == 1


def test_single_document_proof_is_bound_to_its_root(leaves):
    root = merkle_root(leaves[:1])
    proof = inclusion_proof(leaves[:1], 0)

    assert root == sha256(b"\x00" + bytes.fromhex(leaves[0])).hexdigest()
    assert proof == []
    assert verify(leaves[0], proof, root) is True
    assert verify(leaves[1], proof, root) is False


def test_recomputed_proof_for_rewritten_batch_cannot_reuse_anchor(leaves):
    root = merkle_root(leaves)
    replacement = document_hash({"_key": "a", "text": "rewritten"})
    rewritten = [replacement, *leaves[1:]]
    forged_proof = inclusion_proof(rewritten, 0)

    assert verify(replacement, forged_proof, merkle_root(rewritten)) is True
    assert verify(replacement, forged_proof, root) is False


@pytest.mark.parametrize("edit", ["sibling", "side", "truncated", "extended", "reordered"])
def test_proof_tampering_is_detected(leaves, edit):
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, 0)
    side, sibling = proof[0]
    opposite_side, _ = inclusion_proof(leaves, 1)[0]
    tampered_proofs = {
        "sibling": [(side, "00" * 32), *proof[1:]],
        "side": [(opposite_side, sibling), *proof[1:]],
        "truncated": proof[:-1],
        "extended": [*proof, proof[-1]],
        "reordered": proof[::-1],
    }

    assert verify(leaves[0], proof, root) is True
    assert verify(leaves[0], tampered_proofs[edit], root) is False


@pytest.mark.parametrize("index", [0, 1])
def test_unknown_proof_direction_is_rejected(leaves, index):
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, index)
    _, sibling = proof[0]
    forged_proof = [("unknown", sibling), *proof[1:]]

    assert verify(leaves[index], proof, root) is True
    assert verify(leaves[index], forged_proof, root) is False


@pytest.mark.parametrize("field", ["leaf", "sibling"])
def test_non_hex_digest_is_rejected(leaves, field):
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, 0)
    malformed_digest = "g" * 64
    side, _ = proof[0]

    if field == "leaf":
        assert verify(malformed_digest, proof, root) is False
    else:
        assert verify(leaves[0], [(side, malformed_digest), *proof[1:]], root) is False


@pytest.mark.parametrize("representation", ["node-digest", "concatenated-children"])
def test_internal_node_cannot_be_presented_as_a_document(leaves, representation):
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, 0)
    left, right = [sha256(b"\x00" + bytes.fromhex(digest)).digest() for digest in leaves[:2]]
    children = left + right
    node_digest = sha256(b"\x01" + children).hexdigest()
    candidate = node_digest if representation == "node-digest" else children.hex()

    assert verify(leaves[0], proof, root) is True
    assert verify(candidate, proof[1:], root) is False



@pytest.mark.parametrize(
    ("doc", "canonical"),
    [
        ({"n": 1.0, "_rev": "storage"}, '{"n":1}'),
        ({"n": 1}, '{"n":1}'),
        ({"n": -0.0}, '{"n":0}'),
        # U+10000 starts with UTF-16 unit D800, which sorts before E000.
        ({"nested": [{"\ue000": 1, "\U00010000": 2}]}, '{"nested":[{"\U00010000":2,"\ue000":1}]}'),
    ],
    ids=["integral-float", "integer", "negative-zero", "utf16-property-order"],
)
def test_jcs_hashes_exact_canonical_utf8(doc, canonical):
    assert document_hash(doc, scheme="jcs-rfc8785") == sha256(canonical.encode("utf-8")).hexdigest()


@pytest.mark.parametrize("n", [2**53 + 1, -(2**53 + 1)])
def test_jcs_refuses_integers_that_would_round(n):
    with pytest.raises(ValueError):
        document_hash({"values": [n]}, scheme="jcs-rfc8785")
    legacy_bytes = f'{{"values":[{n}]}}'.encode("ascii")
    assert document_hash({"values": [n]}, scheme="python-json-v1") == sha256(legacy_bytes).hexdigest()


def test_document_hash_rejects_unknown_scheme():
    with pytest.raises(ValueError):
        document_hash({}, scheme="unknown")
