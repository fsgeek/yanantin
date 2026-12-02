"""Merkle batches for attesting Apacheta documents (Tony, 2026-12-01: a history rewrite must become visible)."""

import pytest

from yanantin.attest.merkle import document_hash, inclusion_proof, merkle_root, verify


def test_document_hash_ignores_rev_and_key_order():
    a = {"_key": "k", "_rev": "1", "x": 1, "y": [1, 2]}
    b = {"y": [1, 2], "x": 1, "_rev": "2", "_key": "k"}
    assert document_hash(a) == document_hash(b)


def test_document_hash_sees_any_content_change():
    a = {"_key": "k", "x": 1}
    assert document_hash(a) != document_hash({"_key": "k", "x": 2})
    assert document_hash(a) != document_hash({"_key": "j", "x": 1})


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8, 13])
def test_every_leaf_proves_into_the_root(n):
    leaves = [document_hash({"_key": str(i)}) for i in range(n)]
    root = merkle_root(leaves)
    for i, leaf in enumerate(leaves):
        assert verify(leaf, inclusion_proof(leaves, i), root)


def test_a_changed_leaf_fails_its_proof():
    leaves = [document_hash({"_key": str(i)}) for i in range(5)]
    root = merkle_root(leaves)
    proof = inclusion_proof(leaves, 2)
    assert not verify(document_hash({"_key": "2", "edited": True}), proof, root)


def test_an_interior_node_is_not_a_leaf():
    # Leaves and nodes are hashed with different prefixes, so a node can't pose as a document.
    leaves = [document_hash({"_key": str(i)}) for i in range(4)]
    root = merkle_root(leaves)
    # The second-preimage attack: present two child nodes, concatenated, as one "leaf".
    from yanantin.attest.merkle import _leaf
    forged = (_leaf(leaves[0]) + _leaf(leaves[1])).hex()
    assert not verify(forged, [("R", merkle_root(leaves[2:]))], root)
