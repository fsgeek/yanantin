"""Black-box checks of the attestation ledger's public contract."""

import hashlib
import json

import pytest

from yanantin.attest.ledger import (
    LedgerTampered,
    append_batch,
    batch_root,
    compare,
    entry_hash,
    load,
    owners,
)
from yanantin.attest.merkle import JCS, PYTHON_JSON, document_hash, inclusion_proof, merkle_root, verify


def test_sweep_reports_rewrite_and_deletion_by_collection_and_key(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    original = document_hash({"history": [{"text": "original"}], "_rev": "1"})
    rewritten = document_hash({"history": [{"text": "rewritten"}], "_rev": "2"})
    revision_only = document_hash({"history": [{"text": "original"}], "_rev": "3"})
    changed = ("sessions", "shared-key")
    missing = ("archives", "shared-key")
    unchanged = ("sessions", "another-key")
    new = ("imports", "shared-key")
    roots = {
        "first": append_batch(ledger, "first", {changed: original, unchanged: original}),
        "second": append_batch(ledger, "second", {missing: original}),
    }

    findings = compare(
        {changed: rewritten, unchanged: revision_only, new: original}, load(ledger, roots)
    )

    assert findings.changed == [changed]
    assert findings.missing == [missing]
    assert findings.new == {new: original}


def test_sweep_with_empty_database_reports_every_anchor():
    anchored = {
        ("sessions", "a"): document_hash({"history": "a"}),
        ("sessions", "b"): document_hash({"history": "b"}),
    }

    findings = compare({}, anchored)

    assert set(findings.missing) == anchored.keys()
    assert not findings.changed
    assert not findings.new


@pytest.mark.parametrize("reverse_batches", [False, True], ids=["original-order", "reversed"])
def test_load_rejects_a_ref_anchored_twice_in_receipted_batches(tmp_path, reverse_batches):
    ledger = tmp_path / "ledger.jsonl"
    later_ledger = tmp_path / "later.jsonl"
    ref = ("sessions", "a")
    original = document_hash({"history": "original"})
    rewritten = document_hash({"history": "rewritten"})
    roots = {
        "first": append_batch(ledger, "first", {ref: original}, {ref: "Ada"}),
        "second": append_batch(later_ledger, "second", {ref: rewritten}, {ref: "Bo"}),
    }
    assert compare({ref: rewritten}, load(ledger, {"first": roots["first"]})).changed == [ref]
    rows = _read_rows(ledger) + _read_rows(later_ledger)
    assert all(_verifies(row, roots[row["batch"]]) for row in rows)
    _write_rows(ledger, reversed(rows) if reverse_batches else rows)

    with pytest.raises(LedgerTampered):
        load(ledger, roots)


def _entry_leaf(collection, key, content_hash, owner, scheme=None):
    fields = [collection, key, content_hash, owner]
    if scheme not in (None, PYTHON_JSON):
        fields.append(scheme)
    canonical = json.dumps(
        fields, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _verifies(row, root, scheme=None):
    leaf = _entry_leaf(row["collection"], row["key"], row["hash"], row["owner"], scheme)
    return verify(leaf, row["proof"], root)


def _read_rows(ledger):
    return [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]


def _write_rows(ledger, rows):
    ledger.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


@pytest.mark.parametrize("scheme", [None, PYTHON_JSON, JCS], ids=["default", "legacy", "jcs"])
def test_append_preserves_previous_lines_and_writes_checkable_records(tmp_path, scheme):
    ledger = tmp_path / "ledger.jsonl"
    old_ref = ("sessions", "old")
    old = {old_ref: document_hash({"history": "old"})}
    old_root = append_batch(ledger, "first", old)
    previous_bytes = ledger.read_bytes()
    refs = [("archives", 'clé,"b"'), ("sessions", "a"), ("sessions", "b")]
    documents = [
        {"text": "café", "history": [1, True], "_rev": "discard"},
        {"history": "a"},
        {"history": "b"},
    ]
    canonical_documents = [
        '{"history":[1,true],"text":"café"}',
        '{"history":"a"}',
        '{"history":"b"}',
    ]
    hashes = [hashlib.sha256(doc.encode("utf-8")).hexdigest() for doc in canonical_documents]
    owner_map = {refs[0]: 'Zoë,"door"', refs[1]: None}
    leaves = [
        _entry_leaf(*ref, digest, owner_map.get(ref), scheme)
        for ref, digest in zip(refs, hashes, strict=True)
    ]
    new = dict(reversed(list(zip(refs, map(document_hash, documents), strict=True))))

    predicted = batch_root(new, owner_map, scheme=scheme)
    assert ledger.read_bytes() == previous_bytes
    assert predicted == merkle_root(leaves)
    root = append_batch(ledger, "second", new, owner_map, scheme=scheme)

    assert ledger.read_bytes().startswith(previous_bytes)
    first, *rows = _read_rows(ledger)
    assert first["batch"] == "first"
    assert first["owner"] is None
    assert _verifies(first, old_root)
    assert len(rows) == len(refs)
    assert root == predicted
    for position, (row, ref, digest, leaf) in enumerate(zip(rows, refs, hashes, leaves, strict=True)):
        collection, key = ref
        owner = owner_map.get(ref)
        assert entry_hash(collection, key, digest, owner, scheme=scheme) == leaf
        expected_proof = inclusion_proof(leaves, position)
        assert row == {
            "collection": collection,
            "key": key,
            "hash": digest,
            "owner": owner,
            "batch": "second",
            "proof": json.loads(json.dumps(expected_proof)),
        }
        assert _verifies(row, root, scheme)
    roots = {"first": old_root, "second": root}
    schemes = {"second": scheme} if scheme else {}
    assert load(ledger, roots, schemes) == old | new
    with pytest.raises(LedgerTampered):
        load(ledger, roots, {} if scheme == JCS else {"second": JCS})
    assert owners(ledger) == {old_ref: None, **dict.fromkeys(refs), **owner_map}


def test_batch_root_commits_to_owner_for_the_same_document():
    ref = ("sessions", "a")
    digest = document_hash({"history": "unchanged"})
    entries = {ref: digest}

    anonymous_root = batch_root(entries)
    assert anonymous_root == batch_root(entries, {ref: None})
    assert anonymous_root == merkle_root([_entry_leaf(*ref, digest, None)])
    assert entry_hash(*ref, digest) == _entry_leaf(*ref, digest, None)
    named_roots = [batch_root(entries, {ref: name}) for name in ("Ada", "Bo")]
    assert len({anonymous_root, *named_roots}) == 3


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("collection", "unrelated"),
        ("key", "different-document"),
        ("hash", document_hash({"history": "rewritten"})),
        ("owner", "Bo"),
        ("owner", None),
    ],
    ids=["collection", "key", "hash", "owner-reassigned", "owner-erased"],
)
def test_receipted_root_rejects_an_edited_line(tmp_path, field, replacement):
    ledger = tmp_path / "ledger.jsonl"
    root = append_batch(
        ledger, "batch", {("sessions", "a"): document_hash({"history": "a"})},
        {("sessions", "a"): "Ada"},
    )
    (original,) = _read_rows(ledger)
    assert _verifies(original, root)
    assert original[field] != replacement

    _write_rows(ledger, [original | {field: replacement}])

    (edited,) = _read_rows(ledger)
    assert not _verifies(edited, root), f"{field} edit still verifies"
    with pytest.raises(LedgerTampered):
        load(ledger, {"batch": root})


@pytest.mark.parametrize("edit", ["swap", "empty", "malformed"])
def test_load_rejects_swapped_or_malformed_proof(tmp_path, edit):
    ledger = tmp_path / "ledger.jsonl"
    digest = document_hash({"history": "identical content"})
    root = append_batch(ledger, "batch", {("sessions", "a"): digest, ("sessions", "b"): digest})
    first, second = _read_rows(ledger)

    assert _verifies(first, root)
    assert _verifies(second, root)
    replacement = {
        "swap": second["proof"],
        "empty": [],
        "malformed": [["left", "invalid digest"]],
    }[edit]
    edited = first | {"proof": replacement}
    assert not _verifies(edited, root)
    _write_rows(ledger, [edited, second])
    with pytest.raises(LedgerTampered):
        load(ledger, {"batch": root})


def test_load_rejects_missing_owner_even_if_null_would_verify(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ref = ("sessions", "a")
    entries = {ref: document_hash({"history": "anonymous"})}
    roots = {"batch": append_batch(ledger, "batch", entries)}
    assert load(ledger, roots) == entries
    (row,) = _read_rows(ledger)
    assert row.pop("owner") is None
    _write_rows(ledger, [row])

    with pytest.raises(LedgerTampered):
        load(ledger, roots)


@pytest.mark.parametrize(
    "owner", [False, 42, ["Ada"], {"name": "Ada"}], ids=["bool", "number", "array", "object"]
)
def test_load_rejects_out_of_schema_owner_even_with_a_matching_root(tmp_path, owner):
    ledger = tmp_path / "ledger.jsonl"
    ref = ("sessions", "a")
    digest = document_hash({"history": "original"})
    root = merkle_root([_entry_leaf(*ref, digest, owner)])
    row = {"collection": ref[0], "key": ref[1], "hash": digest, "batch": "batch", "proof": []}
    _write_rows(ledger, [row | {"owner": owner}])

    with pytest.raises(LedgerTampered):
        load(ledger, {"batch": root})


def test_load_reports_undecodable_ledger_as_tampered(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    entries = {("sessions", "a"): document_hash({"history": "original"})}
    roots = {"batch": append_batch(ledger, "batch", entries)}
    assert load(ledger, roots) == entries
    ledger.write_bytes(ledger.read_bytes() + b"\xff\n")

    with pytest.raises(LedgerTampered):
        load(ledger, roots)


def test_batch_label_selects_the_receipted_root(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    another_ledger = tmp_path / "another.jsonl"
    digest = document_hash({"history": "same content"})
    receipts = {
        "first": append_batch(ledger, "first", {("sessions", "a"): digest}),
        "second": append_batch(ledger, "second", {("sessions", "b"): digest}),
    }
    same_entries_root = append_batch(another_ledger, "same-entries", {("sessions", "a"): digest})
    assert load(ledger, receipts) == {("sessions", "a"): digest, ("sessions", "b"): digest}
    first, second = _read_rows(ledger)
    assert all(_verifies(row, receipts[row["batch"]]) for row in (first, second))

    edited = first | {"batch": "second"}
    _write_rows(ledger, [edited, second])
    edited, _ = _read_rows(ledger)
    assert _verifies(edited, receipts["first"])
    assert not _verifies(edited, receipts[edited["batch"]])
    with pytest.raises(LedgerTampered):
        load(ledger, receipts)

    assert same_entries_root == receipts["first"]
    relabeled = first | {"batch": "same-entries"}
    assert _verifies(relabeled, same_entries_root)
    _write_rows(ledger, [relabeled, second])
    with pytest.raises(LedgerTampered):
        load(ledger, receipts)


@pytest.mark.parametrize(
    "edit",
    ["relabel", "replace-hash", "remove-line"],
)
def test_ledger_edits_cannot_hide_a_rewrite_or_deletion(tmp_path, edit):
    ledger = tmp_path / "ledger.jsonl"
    changed = ("sessions", "a")
    missing = ("sessions", "b")
    original = document_hash({"history": "original"})
    rewritten = document_hash({"history": "rewritten"})
    root = append_batch(ledger, "batch", {changed: original, missing: original})
    roots = {"batch": root}
    current = {changed: rewritten, ("sessions", "c"): original, ("sessions", "d"): original}
    intact = compare(current, load(ledger, roots))
    assert (intact.changed, intact.missing) == ([changed], [missing])
    first, second = _read_rows(ledger)
    assert all(_verifies(row, root) for row in (first, second))

    if edit == "relabel":
        _write_rows(ledger, [first | {"key": "c"}, second | {"key": "d"}])
    elif edit == "replace-hash":
        _write_rows(ledger, [first | {"hash": rewritten}, second])
    else:
        _write_rows(ledger, [first])

    # A per-line audit catches edited entries but has no line to audit after removal.
    edited_rows = _read_rows(ledger)
    invalid_keys = [row["key"] for row in edited_rows if not _verifies(row, root)]
    assert invalid_keys == {
        "relabel": ["c", "d"],
        "replace-hash": ["a"],
        "remove-line": [],
    }[edit]
    if edit == "remove-line":
        remaining_leaf = _entry_leaf(first["collection"], first["key"], first["hash"], first["owner"])
        assert merkle_root([remaining_leaf]) != root

    with pytest.raises(LedgerTampered):
        load(ledger, roots)


def test_load_rejects_reordering_rows_within_a_batch(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    entries = {
        ("sessions", "a"): document_hash({"history": "a"}),
        ("sessions", "b"): document_hash({"history": "b"}),
    }
    root = append_batch(ledger, "batch", entries)
    roots = {"batch": root}
    assert load(ledger, roots) == entries
    rows = _read_rows(ledger)

    _write_rows(ledger, reversed(rows))

    assert all(_verifies(row, root) for row in rows)
    with pytest.raises(LedgerTampered):
        load(ledger, roots)


def test_load_accepts_reordering_whole_batches_with_distinct_refs(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    first = {
        ("sessions", "a"): document_hash({"history": "a"}),
        ("sessions", "b"): document_hash({"history": "b"}),
    }
    second = {
        ("sessions", "c"): document_hash({"history": "c"}),
        ("sessions", "d"): document_hash({"history": "d"}),
    }
    roots = {
        "first": append_batch(ledger, "first", first),
        "second": append_batch(ledger, "second", second),
    }
    assert load(ledger, roots) == first | second

    first_a, first_b, second_c, second_d = _read_rows(ledger)
    reordered = [second_c, second_d, first_a, first_b]
    _write_rows(ledger, reordered)

    assert all(_verifies(row, roots[row["batch"]]) for row in reordered)
    assert load(ledger, roots) == first | second


@pytest.mark.parametrize("edit", ["replay-row", "append-unreceipted-batch"])
def test_load_rejects_added_rows(tmp_path, edit):
    ledger = tmp_path / "ledger.jsonl"
    ref = ("sessions", "a")
    original = document_hash({"history": "original"})
    rewritten = document_hash({"history": "rewritten"})
    roots = {"batch": append_batch(ledger, "batch", {ref: original})}
    assert compare({ref: rewritten}, load(ledger, roots)).changed == [ref]

    if edit == "replay-row":
        (row,) = _read_rows(ledger)
        assert _verifies(row, roots["batch"])
        _write_rows(ledger, [row, row])
    else:
        append_batch(ledger, "unreceipted", {("sessions", "new"): rewritten})

    with pytest.raises(LedgerTampered):
        load(ledger, roots)


def test_load_rejects_a_rewritten_batch_with_regenerated_proofs(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    replacement = tmp_path / "replacement.jsonl"
    changed = ("sessions", "a")
    deleted = ("sessions", "b")
    kept = ("sessions", "c")
    original = document_hash({"history": "original"})
    rewritten = document_hash({"history": "rewritten"})
    roots = {"batch": append_batch(ledger, "batch", dict.fromkeys([changed, deleted, kept], original))}
    current = {changed: rewritten, kept: original}
    findings = compare(current, load(ledger, roots))
    assert (findings.changed, findings.missing) == ([changed], [deleted])

    forged_root = append_batch(replacement, "batch", current)
    assert forged_root != roots["batch"]
    assert all(_verifies(row, forged_root) for row in _read_rows(replacement))
    ledger.write_bytes(replacement.read_bytes())

    with pytest.raises(LedgerTampered):
        load(ledger, roots)


@pytest.mark.parametrize(("field", "alternate"), [("key", "different-document"), ("owner", "Bo")])
def test_load_rejects_duplicate_json_members(tmp_path, field, alternate):
    ledger = tmp_path / "ledger.jsonl"
    ref = ("sessions", "a")
    digest = document_hash({"history": "original"})
    roots = {"batch": append_batch(ledger, "batch", {ref: digest})}
    assert load(ledger, roots) == {ref: digest}
    (row,) = _read_rows(ledger)
    ambiguous = json.dumps({field: alternate})[:-1] + "," + json.dumps(row)[1:]
    assert json.loads(ambiguous) == row
    first_wins = dict(reversed(json.loads(ambiguous, object_pairs_hook=list)))
    assert first_wins[field] == alternate
    assert not _verifies(first_wins, roots["batch"])
    ledger.write_text(ambiguous + "\n", encoding="utf-8")

    with pytest.raises(LedgerTampered):
        load(ledger, roots)


@pytest.mark.parametrize("remove", ["last-batch", "all-rows", "whole-file"])
def test_only_removing_the_matching_receipts_hides_ledger_rollback(tmp_path, remove):
    ledger = tmp_path / "ledger.jsonl"
    kept = ("sessions", "a")
    deleted = ("sessions", "b")
    digest = document_hash({"history": "original"})
    first_root = append_batch(ledger, "first", {kept: digest})
    original_ledger = ledger.read_bytes()
    roots = {"first": first_root, "second": append_batch(ledger, "second", {deleted: digest})}
    current = {} if remove != "last-batch" else {kept: digest}
    assert set(compare(current, load(ledger, roots)).missing) == {kept, deleted} - current.keys()
    surviving_roots = {"first": first_root} if remove == "last-batch" else {}
    with pytest.raises(LedgerTampered):
        load(ledger, surviving_roots)

    if remove == "last-batch":
        ledger.write_bytes(original_ledger)
    elif remove == "all-rows":
        ledger.write_bytes(b"")
    else:
        ledger.unlink()

    with pytest.raises(LedgerTampered):
        load(ledger, roots)

    surviving = load(ledger, surviving_roots)
    assert surviving == current
    findings = compare(current, surviving)
    assert not findings.changed
    assert not findings.missing
    assert not findings.new
