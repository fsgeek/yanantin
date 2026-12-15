# Verifying an Apacheta attestation without yanantin's code

For anyone who wants to check that a record in hamut'ay's `apacheta` database existed, unchanged, by a batch's time.
Corrected 2026-12-10 after levadura's independent check found step 4 of the first recipe wrong (it assumed the
receipt carries `sha256(MANIFEST.sha256)`; it carries the manifest itself).

Files (WAM-THREADRIPPER `~/.yanantin/attest/apacheta/`, copied to wam-nuc `backups/attest-apacheta/`):
`ledger.jsonl` (one row per record), `batches/<batch>/MANIFEST.sha256`, `batches/<batch>/tessera/receipt.json`.

1. **Document hash, by the batch's scheme.** The batch's `MANIFEST.sha256` names its scheme on a third line
   (`jcs-rfc8785  hash-scheme`); a two-line manifest means `python-json-v1` (every batch before 2026-12-15).
   - `jcs-rfc8785`: sha256 of the record (whole document, `_rev` removed) serialized by RFC 8785, the JSON
     Canonicalization Scheme. Any conforming implementation reproduces it in any language.
   - `python-json-v1`: sha256 of `json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`, UTF-8,
     `_rev` removed.
   It must equal the ledger row's `hash`.
2. **Leaf.** sha256 of the JSON list `[collection, key, hash, owner]` for a `python-json-v1` batch, or
   `[collection, key, hash, owner, scheme]` for any other scheme (separators `,` and `:`; `owner` may be null), then
   sha256 of byte `0x00` followed by those 32 bytes. Binding the scheme into the leaf means a manifest whose scheme
   line was relabelled no longer rebuilds its root.
3. **Proof.** For each `[side, sibling]` in the row's `proof`, in order: if side is `"L"`, node = sha256(`0x01` ‖
   sibling ‖ node), else node = sha256(`0x01` ‖ node ‖ sibling). The result must equal the hex root on the first line
   of the row's batch `MANIFEST.sha256` (`<root>  merkle-root`). The second line is `<n>  documents`.
4. **The receipt binds the manifest itself.** In `receipt.json`, `layers[0].a_sig` is base64. Inside it is the signed
   payload (JSON, RFC 8785 canonical). Its `common.content` is base64 of the manifest's exact bytes: decoded, it must
   equal `MANIFEST.sha256` byte for byte. (The payload's own `common.manifest_sha256` is the hash of *Tessera's*
   manifest frame. It's unrelated to ours despite the name.)
5. **The receipt itself.** That the payload's signatures, keys, DNS and git channels, and Bitcoin anchor are valid is
   Tessera's verifier's job ("Check without Tessera using an authenticated verifier release", the receipt's
   preamble). Until it ships (yanantin `docs/commitments.md`, `tessera-verify`), steps 1 to 4 show the record is in
   what was submitted. They don't yet show independently that Tessera's receipt is genuine.
