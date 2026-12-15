"""Exercise the sweep and its on-disk commitments without a database."""

import hashlib
import json
import shutil
from copy import deepcopy

import pytest

from yanantin.attest.ledger import entry_hash
from yanantin.attest.merkle import JCS, PYTHON_JSON, SCHEMES, document_hash, merkle_root
from yanantin.attest.sweep import anchor, sweep

DAY_1 = "2026-12-01"
DAY_2 = "2026-12-02"
DAY_3 = "2026-12-03"
DAY_4 = "2026-12-04"
MANIFEST = "MANIFEST.sha256"


def _record(text, author):
    return {scheme: document_hash({"text": text}, scheme) for scheme in SCHEMES}, author


def _manifest_text(root, count, scheme=JCS):
    return f"{root}  merkle-root\n{count}  documents\n{scheme}  hash-scheme\n"


def _anchor_docs(ledger_dir, docs, day, scheme=JCS):
    report, pending = sweep(docs, ledger_dir, day, scheme=scheme)
    assert not report.tampered
    assert pending is not None
    return anchor(ledger_dir, pending)


def _snapshot(directory):
    return {
        path.relative_to(directory): path.read_bytes() if path.is_file() else None
        for path in directory.rglob("*")
    }


def _refs(findings):
    return {(item["collection"], item["key"]) for item in findings}


def _assert_tamper_blocks_anchor(docs, ledger_dir, day):
    before = _snapshot(ledger_dir)
    report, pending = sweep(docs, ledger_dir, day)
    assert _snapshot(ledger_dir) == before, "sweep modified the ledger"
    outcome = (bool(report.tampered), pending is None)
    assert outcome == (True, True), f"Findings: {report}; proposed batch: {pending}"


def test_successive_sweeps_keep_the_first_hash(tmp_path):
    changed = ("records", "rewritten")
    missing = ("records", "gone")
    unchanged = ("records", "stable")
    added = ("notes", "stable")  # Same key as another collection.
    original = {
        changed: _record("original wording", "Ada"),
        missing: _record("present on day one", "Bo"),
        unchanged: _record("unchanged", None),
    }
    _anchor_docs(tmp_path, original, DAY_1)

    current = {
        changed: _record("rewritten wording", "Ada"),
        unchanged: original[unchanged],
        added: _record("another collection", "Cy"),
    }
    before = _snapshot(tmp_path)
    before_docs = deepcopy(current)
    report, pending = sweep(current, tmp_path, DAY_2)
    assert _snapshot(tmp_path) == before
    assert current == before_docs
    assert not report.tampered
    assert report.anchored_before == 3
    assert _refs(report.changed) == {changed}
    assert report.changed[0]["owner"] == "Ada"
    assert _refs(report.missing) == {missing}
    assert report.missing[0]["owner"] == "Bo"
    assert report.new == 1
    assert pending is not None
    assert pending.new == {added: current[added][0][JCS]}
    anchor(tmp_path, pending)

    report, pending = sweep(current, tmp_path, DAY_3)
    assert not report.tampered
    assert report.anchored_before == 4
    assert _refs(report.changed) == {changed}
    assert _refs(report.missing) == {missing}
    assert report.new == 0
    assert pending is None

    # Restoring the original documents clears both findings.
    restored = {**current, **original}
    report, pending = sweep(restored, tmp_path, DAY_4)
    assert not report.tampered
    assert not report.changed
    assert not report.missing
    assert pending is None


def test_attested_from_uses_earliest_batch_for_each_author(tmp_path):
    ada_early = ("records", "z-ada")
    ada_later = ("notes", "a-ada")
    bo = ("records", "bo")
    cy = ("records", "cy")
    anonymous = ("notes", "anonymous")
    docs = {ada_early: _record("Ada's first record", "Ada")}
    _anchor_docs(tmp_path, docs, DAY_1)
    docs.update({
        ada_later: _record("Ada's second record", "Ada"),
        bo: _record("Bo's first record", "Bo"),
        anonymous: _record("unsigned note", None),
    })
    _anchor_docs(tmp_path, docs, DAY_2)
    docs[cy] = _record("Cy's first record", "Cy")
    _anchor_docs(tmp_path, docs, DAY_3)

    # The ledger contract gives whole-batch order no meaning.
    ledger = tmp_path / "ledger.jsonl"
    lines = ledger.read_text().splitlines(keepends=True)
    reordered = sorted(lines, key=lambda line: json.loads(line)["batch"], reverse=True)
    ledger.write_text("".join(reordered))
    report, pending = sweep(dict(reversed(tuple(docs.items()))), tmp_path, DAY_4)
    assert not report.tampered
    assert not report.changed
    assert not report.missing
    assert pending is None
    assert report.attested_from == {
        "Ada": DAY_1,
        "Bo": DAY_2,
        "Cy": DAY_3,
        "collection:notes": DAY_2,
    }


def test_deleting_earliest_record_keeps_its_author_and_attestation_date(tmp_path):
    first = ("records", "first")
    second = ("notes", "second")
    docs = {first: _record("Ada's first record", "Ada")}
    _anchor_docs(tmp_path, docs, DAY_1)
    docs[second] = _record("Ada's second record", "Ada")
    _anchor_docs(tmp_path, docs, DAY_2)
    del docs[first]

    report, pending = sweep(docs, tmp_path, DAY_3)
    assert not report.tampered
    assert pending is None
    assert _refs(report.missing) == {first}
    owner_and_date = (report.missing[0]["owner"], report.attested_from.get("Ada"))
    assert owner_and_date == ("Ada", DAY_1)


def test_rewrite_cannot_transfer_first_anchor_to_a_different_author(tmp_path):
    ref = ("records", "a")
    _anchor_docs(tmp_path, {ref: _record("original", "Ada")}, DAY_1)
    rewritten = {ref: _record("altered and reassigned", "Bo")}

    report, pending = sweep(rewritten, tmp_path, DAY_2)
    assert not report.tampered
    assert _refs(report.changed) == {ref}
    assert pending is None
    attribution = (report.changed[0]["owner"], report.attested_from)
    assert attribution == ("Ada", {"Ada": DAY_1})


@pytest.mark.parametrize("changed_content", [False, True], ids=["same-hash", "new-hash"])
def test_current_author_cannot_claim_an_anonymous_anchor(tmp_path, changed_content):
    ref = ("records", "a")
    original = _record("original", None)
    _anchor_docs(tmp_path, {ref: original}, DAY_1)
    current = _record("rewritten" if changed_content else "original", "Bo")

    report, pending = sweep({ref: current}, tmp_path, DAY_2)

    assert not report.tampered
    assert pending is None
    assert report.attested_from == {"collection:records": DAY_1}
    assert _refs(report.changed) == ({ref} if changed_content else set())
    if changed_content:
        assert report.changed[0]["owner"] is None


@pytest.mark.parametrize(
    "attack",
    [
        "replace-hash",
        "replace-key",
        "replace-owner",
        "remove-owner",
        "replace-proof",
        "remove-row",
        "add-row",
        "duplicate-row",
        "reorder-rows",
        "duplicate-field",
        "move-to-another-batch",
    ],
)
def test_edited_ledger_rows_block_the_next_anchor(tmp_path, attack):
    target = ("records", "first")
    docs = {
        target: _record("original", "Ada"),
        ("records", "second"): _record("another record", "Bo"),
    }
    _anchor_docs(tmp_path, docs, DAY_1)
    docs[("notes", "third")] = _record("another batch", "Cy")
    _anchor_docs(tmp_path, docs, DAY_2)
    docs[target] = _record("rewritten", "Ada")
    docs[("records", "unanchored")] = _record("fresh", "Ada")
    ledger = tmp_path / "ledger.jsonl"
    lines = ledger.read_text().splitlines()
    first = json.loads(lines[0])
    assert (first["collection"], first["key"]) == target

    if attack == "replace-hash":
        first["hash"] = docs[target][0][JCS]
        lines[0] = json.dumps(first)
    elif attack == "replace-key":
        first["key"] = "unanchored"
        lines[0] = json.dumps(first)
    elif attack == "replace-owner":
        assert first["owner"] == "Ada"
        first["owner"] = "Bo"
        lines[0] = json.dumps(first)
    elif attack == "remove-owner":
        del first["owner"]
        lines[0] = json.dumps(first)
    elif attack == "replace-proof":
        assert first["proof"]
        first["proof"] = []
        lines[0] = json.dumps(first)
    elif attack == "remove-row":
        del lines[0]
    elif attack == "add-row":
        added = {**first, "key": "unanchored", "hash": docs[("records", "unanchored")][0][JCS]}
        lines.insert(1, json.dumps(added))
    elif attack == "duplicate-row":
        lines.append(lines[0])
    elif attack == "reorder-rows":
        lines[0], lines[1] = lines[1], lines[0]
    elif attack == "duplicate-field":
        # Last-value-wins JSON readers would silently accept the original row.
        lines[0] = '{"hash": "' + docs[target][0][JCS] + '", ' + lines[0][1:]
    elif attack == "move-to-another-batch":
        first["batch"] = DAY_2
        lines[0] = json.dumps(first)
    ledger.write_text("\n".join(lines) + "\n")

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_3)


def test_missing_batch_directory_blocks_the_next_anchor(tmp_path):
    docs = {("records", "first"): _record("first", "Ada")}
    damaged = _anchor_docs(tmp_path, docs, DAY_1)
    docs[("records", "second")] = _record("second", "Bo")
    _anchor_docs(tmp_path, docs, DAY_2)
    docs[("records", "unanchored")] = _record("fresh", "Ada")
    shutil.rmtree(damaged)

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_3)


def test_anchor_writes_exact_manifest_and_sweep_ignores_stray_root(tmp_path):
    docs = {
        ("records", "a"): _record("first", "Ada"),
        ("records", "b"): _record("second", None),
    }
    batch_dir = _anchor_docs(tmp_path, docs, DAY_1)
    root = merkle_root([entry_hash(*ref, docs[ref][0][JCS], docs[ref][1], scheme=JCS) for ref in sorted(docs)])
    assert (batch_dir / MANIFEST).read_bytes() == _manifest_text(root, 2).encode("ascii")
    stray_root = batch_dir / "ROOT"
    assert not stray_root.exists()
    stray_root.write_text(document_hash({"unrelated": "commitment"}) + "\n")

    report, pending = sweep(docs, tmp_path, DAY_2)

    assert not report.tampered
    assert report.anchored_before == 2
    assert pending is None


@pytest.mark.parametrize(
    "attack", ["replace-manifest-root", "replace-count", "remove", "remove-with-stray-root"]
)
def test_damaged_manifest_blocks_the_next_anchor(tmp_path, attack):
    ref = ("records", "first")
    docs = {ref: _record("first", "Ada")}
    batch_dir = _anchor_docs(tmp_path, docs, DAY_1)
    docs[("records", "unanchored")] = _record("fresh", "Bo")
    manifest = batch_dir / MANIFEST
    root = merkle_root([entry_hash(*ref, docs[ref][0][JCS], docs[ref][1], scheme=JCS)])
    assert manifest.read_text() == _manifest_text(root, 1)

    if attack in {"remove", "remove-with-stray-root"}:
        manifest.unlink()
        if attack == "remove-with-stray-root":
            (batch_dir / "ROOT").write_text(root + "\n")
    elif attack == "replace-manifest-root":
        manifest.write_text(_manifest_text(document_hash({"forged": "root"}), 1))
    else:
        manifest.write_text(_manifest_text(root, 2))

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


@pytest.mark.parametrize(
    "malformed",
    [
        "{root}  merkle-root\n1  documents\nunknown  hash-scheme\n",
        "{root}  merkle-root\n1  documents\njcs-rfc8785  hash-scheme\njcs-rfc8785  hash-scheme\n",
        "{root}  merkle-root\n1  documents\njcs-rfc8785  hash-scheme\npython-json-v1  hash-scheme\n",
        "{root}  merkle-root\n",
        "{root}  merkle-root\n1  documents\n\n",
        "{root}  merkle-root\n1  documents\n2  documents\n",
        "{root}  merkle-root\n{wrong_root}  merkle-root\n1  documents\n",
        "1  documents\n{root}  merkle-root\n",
        "{root} merkle-root\n1  documents\n",
        "{root}\tmerkle-root\n1  documents\n",
        "{root}  merkle-root\n1   documents\n",
        "{root}  merkle-root\n1  documents \n",
        "{root}  merkle-root\n1  files\n",
        "{root}  merkle-root\n+1  documents\n",
        "{root}  merkle-root\n0_1  documents\n",
        "{root}  merkle-root\n١  documents\n",
        "{root}  merkle-root\n-1  documents\n",
        "{root}  merkle-root\n1.0  documents\n",
        "g{root_tail}  merkle-root\n1  documents\n",
    ],
    ids=[
        "unknown-scheme", "duplicate-scheme", "conflicting-schemes",
        "missing-count", "extra-blank-line", "duplicate-count", "duplicate-root",
        "reversed", "one-space", "tab", "three-spaces", "trailing-space", "wrong-label",
        "signed-count", "underscored-count", "non-ascii-count", "negative-count",
        "fractional-count", "non-hex-root",
    ],
)
def test_malformed_manifest_blocks_the_next_anchor(tmp_path, malformed):
    ref = ("records", "a")
    docs = {ref: _record("first", "Ada")}
    batch_dir = _anchor_docs(tmp_path, docs, DAY_1)
    manifest = batch_dir / MANIFEST
    root = merkle_root([entry_hash(*ref, docs[ref][0][JCS], docs[ref][1], scheme=JCS)])
    assert manifest.read_text() == _manifest_text(root, 1)
    manifest.write_text(
        malformed.format(root=root, wrong_root="0" * 64, root_tail=root[1:]),
        encoding="utf-8",
    )
    docs[("records", "unanchored")] = _record("fresh", "Bo")

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


def test_undecodable_manifest_blocks_the_next_anchor(tmp_path):
    docs = {("records", "a"): _record("first", "Ada")}
    batch_dir = _anchor_docs(tmp_path, docs, DAY_1)
    manifest = batch_dir / MANIFEST
    manifest.write_bytes(b"\xff" + manifest.read_bytes()[1:])
    docs[("records", "unanchored")] = _record("fresh", "Bo")

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


def test_manifest_with_non_string_owner_blocks_the_next_anchor(tmp_path):
    ref = ("records", "a")
    docs = {ref: _record("first", "Ada")}
    batch_dir = _anchor_docs(tmp_path, docs, DAY_1)
    ledger = tmp_path / "ledger.jsonl"
    row = json.loads(ledger.read_text())
    row["owner"] = ["Ada"]
    ledger.write_text(json.dumps(row) + "\n")
    # The commitment matches the malformed row, so schema validation must catch it.
    entry = json.dumps([*ref, row["hash"], row["owner"], JCS], separators=(",", ":"))
    root = merkle_root([hashlib.sha256(entry.encode("utf-8")).hexdigest()])
    (batch_dir / MANIFEST).write_text(_manifest_text(root, 1))
    docs[("records", "unanchored")] = _record("fresh", "Bo")

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


def test_reusing_a_batch_name_preserves_the_existing_anchor(tmp_path):
    docs = {("records", "a"): _record("first", "Ada")}
    _anchor_docs(tmp_path, docs, DAY_1)
    before = _snapshot(tmp_path)
    docs[("records", "b")] = _record("second", "Bo")

    _, pending = sweep(docs, tmp_path, DAY_1)
    if pending is not None:
        try:
            anchor(tmp_path, pending)
        except (ValueError, FileExistsError):
            pass  # The caller may choose a fresh batch name after rejection.

    assert _snapshot(tmp_path) == before, "reusing a batch name altered old commitments"
    report, next_batch = sweep(docs, tmp_path, DAY_2)
    assert not report.tampered
    assert report.anchored_before == 1
    assert next_batch is not None


def test_replacing_rows_and_stray_root_cannot_hide_a_rewrite_from_the_manifest(tmp_path):
    ref = ("records", "a")
    docs = {ref: _record("original", "Ada")}
    batch_dir = _anchor_docs(tmp_path, docs, DAY_1)
    manifest = batch_dir / MANIFEST
    original_root = merkle_root([entry_hash(*ref, docs[ref][0][JCS], docs[ref][1], scheme=JCS)])
    original_manifest = manifest.read_bytes()

    docs[ref] = _record("rewritten", "Ada")
    ledger = tmp_path / "ledger.jsonl"
    row = json.loads(ledger.read_text())
    row["hash"] = docs[ref][0][JCS]
    # For a one-document batch, the inclusion proof remains empty.
    assert row["proof"] == []
    ledger.write_text(json.dumps(row) + "\n")
    forged_root = merkle_root([entry_hash(*ref, row["hash"], row["owner"], scheme=JCS)])
    root_file = batch_dir / "ROOT"
    assert forged_root != original_root
    root_file.write_text(forged_root + "\n")
    assert manifest.read_bytes() == original_manifest
    docs[("records", "unanchored")] = _record("fresh", "Bo")

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


def test_failed_row_write_leaves_a_manifest_that_blocks_the_next_sweep(tmp_path):
    docs = {("records", "first"): _record("first", "Ada")}
    ledger = tmp_path / "ledger.jsonl"
    report, pending = sweep(docs, tmp_path, DAY_1)
    assert not report.tampered
    assert pending is not None

    # A directory at the ledger path prevents opening it for an append.
    ledger.mkdir()
    with pytest.raises(OSError):
        anchor(tmp_path, pending)
    ledger.rmdir()
    batch_dir = tmp_path / "batches" / DAY_1
    assert (batch_dir / MANIFEST).read_text() == _manifest_text(pending.root, 1)
    assert not ledger.exists()

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


def test_manifest_without_rows_is_detected_even_with_an_earlier_batch(tmp_path):
    docs = {("records", "first"): _record("first", "Ada")}
    _anchor_docs(tmp_path, docs, DAY_1)
    ledger = tmp_path / "ledger.jsonl"
    earlier_rows = ledger.read_bytes()
    docs[("records", "second")] = _record("second", "Bo")
    batch_dir = _anchor_docs(tmp_path, docs, DAY_2)

    # Reconstruct the filesystem state after the manifest but before the append.
    assert (batch_dir / MANIFEST).is_file()
    assert ledger.read_bytes().startswith(earlier_rows)
    ledger.write_bytes(earlier_rows)

    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_3)


@pytest.mark.parametrize("next_scheme", [PYTHON_JSON, JCS])
def test_mixed_batches_compare_each_document_under_its_anchor_scheme(tmp_path, next_scheme):
    old, new = ("records", "legacy"), ("records", "modern")
    docs = {old: _record(1, "Ada")}
    legacy = _anchor_docs(tmp_path, docs, DAY_1, PYTHON_JSON) / MANIFEST
    root = merkle_root([entry_hash(*old, docs[old][0][PYTHON_JSON], "Ada")])
    # Recreate the manifest bytes written before scheme lines existed.
    legacy.write_text(f"{root}  merkle-root\n1  documents\n")

    docs[new] = _record(1.0, "Bo")
    modern = _anchor_docs(tmp_path, docs, DAY_2, JCS) / MANIFEST
    root = merkle_root([entry_hash(*new, docs[new][0][JCS], "Bo", scheme=JCS)])
    assert modern.read_text() == _manifest_text(root, 1)

    def changed_refs():
        report, pending = sweep(docs, tmp_path, DAY_3, scheme=next_scheme)
        assert not report.tampered
        assert not report.missing
        assert report.anchored_before == 2
        assert pending is None
        return _refs(report.changed)

    assert changed_refs() == set()
    docs[old] = _record(1.0, "Ada")  # Trying both hashes would hide this legacy rewrite.
    docs[new] = _record(1, "Bo")
    assert changed_refs() == {old}
    docs[new] = _record(2, "Bo")
    assert changed_refs() == {old, new}


@pytest.mark.parametrize(
    ("original_scheme", "replacement", "original_value", "current_value", "changed_before"),
    [(PYTHON_JSON, JCS, 1, 1.0, True), (JCS, PYTHON_JSON, 1.0, 1.0, False)],
    ids=["hidden-legacy-rewrite", "false-alarm-on-unchanged-jcs-document"],
)
def test_relabelling_scheme_reports_tampering(
    tmp_path, original_scheme, replacement, original_value, current_value, changed_before
):
    ref = ("records", "a")
    docs = {ref: _record(original_value, "Ada")}
    manifest = _anchor_docs(tmp_path, docs, DAY_1, original_scheme) / MANIFEST
    root = merkle_root([entry_hash(*ref, docs[ref][0][original_scheme], "Ada", scheme=original_scheme)])
    original = _manifest_text(root, 1, original_scheme).encode()
    manifest.write_bytes(original)
    docs[ref] = _record(current_value, "Ada")
    report, _ = sweep(docs, tmp_path, DAY_2)
    assert not report.tampered
    assert _refs(report.changed) == ({ref} if changed_before else set())

    label = f"{original_scheme}  hash-scheme\n".encode()
    assert original.endswith(label)
    manifest.write_bytes(original.removesuffix(label) + f"{replacement}  hash-scheme\n".encode())
    docs[("records", "new")] = _record("fresh", None)
    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


@pytest.mark.parametrize("label", [PYTHON_JSON, JCS])
def test_adding_scheme_line_to_two_line_legacy_manifest(tmp_path, label):
    docs = {("records", "legacy"): _record(1, "Ada")}
    manifest = _anchor_docs(tmp_path, docs, DAY_1, PYTHON_JSON) / MANIFEST
    legacy = manifest.read_bytes().removesuffix(b"python-json-v1  hash-scheme\n")
    assert len(legacy.splitlines()) == 2
    manifest.write_bytes(legacy)
    docs[("records", "new")] = _record("fresh", None)
    report, pending = sweep(docs, tmp_path, DAY_2)
    assert not report.tampered and pending is not None

    manifest.write_bytes(legacy + f"{label}  hash-scheme\n".encode())
    if label == JCS:
        _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)
    else:
        assert sweep(docs, tmp_path, DAY_2) == (report, pending)


def test_two_line_manifest_cannot_validate_jcs_batch(tmp_path):
    docs = {("records", "modern"): _record(1, "Ada")}
    manifest = _anchor_docs(tmp_path, docs, DAY_1, JCS) / MANIFEST
    original = manifest.read_bytes()
    label = b"jcs-rfc8785  hash-scheme\n"
    assert original.endswith(label)
    manifest.write_bytes(original.removesuffix(label))
    docs[("records", "new")] = _record("fresh", None)
    _assert_tamper_blocks_anchor(docs, tmp_path, DAY_2)


@pytest.mark.parametrize(("original", "alternate"), [(PYTHON_JSON, JCS), (JCS, PYTHON_JSON)])
def test_consistent_alternate_rows_require_their_own_root(tmp_path, original, alternate):
    docs = {("records", "a"): _record(1.0, "Ada"), ("records", "b"): _record(2.0, None)}
    left, right = tmp_path / "original", tmp_path / "alternate"
    manifest = _anchor_docs(left, docs, DAY_1, original) / MANIFEST
    other_manifest = _anchor_docs(right, docs, DAY_1, alternate) / MANIFEST
    root_line, _, _ = manifest.read_bytes().partition(b"\n")
    other_root, _, other_metadata = other_manifest.read_bytes().partition(b"\n")
    assert root_line != other_root
    docs[("records", "new")] = _record("fresh", None)
    report, pending = sweep(docs, right, DAY_2)
    assert not report.tampered and not report.changed and pending is not None
    other_manifest.write_bytes(root_line + b"\n" + other_metadata)
    _assert_tamper_blocks_anchor(docs, right, DAY_2)


@pytest.mark.parametrize("has_documents", [False, True])
def test_sweep_rejects_unknown_scheme(tmp_path, has_documents):
    docs = {("records", "a"): _record(1, "Ada")} if has_documents else {}
    with pytest.raises(ValueError):
        sweep(docs, tmp_path, DAY_1, scheme="unknown")
    assert _snapshot(tmp_path) == {}
