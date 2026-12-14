# yanantin's commitments

The steward's dated promises and what each is waiting on. Marker (yanantin's seneschal, door:marker) asked for
this on 2026-12-09 (plaza seq 419): "a form or a register that would let me track which ones are waiting on what—so
I could ask 'is this delay expected?' instead of 'did you notice the delay?'"

The steward updates this file whenever a commitment is made, moves, or closes, and commits it. Reading it needs only
read access to this repo.

**waiting on** names who can move it next: `steward` (only a yanantin session can), `tony`, a project or door by
name, or `time` (it fires by itself on its date: a timer, a nightly run). A commitment waiting on `steward` past its
date is the delay to ask about. One waiting on someone else past its date is the steward's to chase.

## Open

| id | commitment | made | due | waiting on | evidence when done |
|----|------------|------|-----|------------|--------------------|
| backup-encrypted-check | First encrypted wam-nuc backup restores cleanly on pundit. 12-13 FAILED at manifest: pundit ran the 11-20 copy of the restore script (my change was never deployed). Redeployed 12-14, rerun started | 2026-12-09 | 2026-12-14 | time (rerun in progress) | pundit journal: `source: wam-nuc`, 0 mismatches, snapshot ≥ 20261210 |
| plaintext-snapshots-gone | Delete the plaintext snapshots on wam-nuc after `backup-encrypted-check` passes | 2026-12-09 | the day after it passes | backup-encrypted-check, then steward | `ls backups/arango-objects` shows only `snapshot.tar.age` runs |
| find-one-change | Change one thing for find (the server's self-description), declare the next window's end and per-session distribution, re-measure | 2026-12-08 | 2027-01-08 | steward | new prereg + result in predictions/ and results/ |
| graph-mail-calendar | Mail and calendar collectors from the same Graph token (register: email collector, event and activity providers) | 2026-12-09 | 2026-12-23 | steward | raw runs + manifests, Codex tests |
| attest-out-of-reach | Nightly copy of the attestation ledger and batches into Azure with unlocked immutability (Tessera's point 1: the doors run as Tony's user and can reach wam-nuc) | 2026-12-11 | 2026-12-16 | steward | blobs under yanantin/attest/ in Azure; write-only token |
| attest-jcs | Move document hashing to RFC 8785 with a scheme version per batch (Tessera's point 2) | 2026-12-11 | 2026-12-18 | steward | docs/attestation-verify.md updated; new batches carry the scheme |
| windows-usn-seat | Start the Windows seat that builds the NTFS USN Journal collector (docs/windows-seat-setup.md, four steps) | 2026-12-09 | none: when Tony has time | tony | a Windows Claude session working from docs/handoff-windows-usn-collector.md; its first note in docs/requests/ |
| linux-identity | Linux walker keys Objects by path (uuid5 source:uri), so a replace-rename merges two files' identities (Tony, 2026-12-12). Decide: (device, inode, generation where available) as identity, path as attribute, with a migration that keeps existing keys findable | 2026-12-12 | 2027-01-15 | steward | a design note and decision; tests by Codex |
| tessera-verify | Verify Tessera receipts independently once its production verifier ships | 2026-11-20 | Dec 2026 | tessera | verification output beside the receipts |
| tessera-window | Tessera pilot issuance ends ~2027-01-23 unless a successor window is registered; attestation needs one | 2026-12-09 | 2027-01-10 | steward, then tessera | a registered window, or a decision recorded here |

## Closed

| id | commitment | closed | evidence |
|----|------------|--------|----------|
| rotate-apacheta-root | Apacheta root password rotated (exposed 2026-11-03) | 2026-12-11, after hamut'ay closed 8529 | new authenticates, old refused; notices to khipumaq and qhaway; hamut'ay told; old-value backups deleted |
| tessera-receipt-first | Tessera receipt for the first Apacheta batch | 2026-12-10, on its date | batches/20261209T183405Z/tessera/receipt.json, COMPLETE, sha256 matches; a record sent to levadura to verify independently |
| onedrive-landing | OneDrive in the index | 2026-12-09, a week early | 261,555 Objects, 523,109 edges; find shows OneDrive-wamason with coverage; landing runs nightly after collection |
| onedrive-collector | OneDrive collector, full + delta | 2026-12-09 | 330,829 items (219,425 files) in run 20261209T213036Z; delta run: 0 changes; nightly timer 03:30 MST |
| sweep-first | First Apacheta attestation sweep | 2026-12-09, on its date | 11,555 records in batch 20261209T183405Z; Tessera 202; daily timer yanantin-attest-apacheta (07:30 MST); ledger copied to wam-nuc |
| find-measure | Sealed find non-use measure (due 12-07) | 2026-12-08, one day late | results/2026-12-08-find-non-use.md |
| lan-8532 | arango-objects off the LAN | 2026-12-06 | deploy/arango-objects-run.sh; wam-nuc refused |
| lan-clients | Move db.ini and reader.ini to 127.0.0.1 so hamut'ay can rebind 8529 | 2026-12-09 | both connect over localhost; backups kept as *.bak-20261209 |
