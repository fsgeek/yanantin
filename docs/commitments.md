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
| find-one-change | Change one thing for find (the server's self-description), declare the next window's end and per-session distribution, re-measure | 2026-12-08 | 2027-01-08 | steward | new prereg + result in predictions/ and results/ |
| graph-mail-calendar | Mail and calendar from the same Graph token. Collectors merged 2026-12-27 (57,936 messages, 35 folders, 3,871 events; delta runs incremental; immutable ids). Landing decided 2026-12-27 (activity facts keyed by id:changeKey; mail at received/sent time, events at start; bodies and headers stay in raw runs with a pointer; masters and occurrences; removals marked) and in progress | 2026-12-09 | 2027-01-08 | steward | facts landed with counts matching raw; a nightly unit |
| windows-usn-seat | Start the Windows seat that builds the NTFS USN Journal collector (docs/windows-seat-setup.md, four steps) | 2026-12-09 | none: when Tony has time | tony | a Windows Claude session working from docs/handoff-windows-usn-collector.md; its first note in docs/requests/ |
| linux-identity | Linux walker keys Objects by path (uuid5 source:uri), so a replace-rename merges two files' identities (Tony, 2026-12-12). Decide: (device, inode, generation where available) as identity, path as attribute, with a migration that keeps existing keys findable | 2026-12-12 | 2027-01-15 | steward | a design note and decision; tests by Codex |
| usn-recorder | Recorder for the USN collector's sealed zstd segments (contract draft 5): identity by (volume, file reference + sequence); names exactly as logged; records under the output root tagged self_generated; tunneling mismatches kept | 2026-12-15 | 2 weeks after draft 5 | windows seat (draft 5), then steward | landing into yanantin with Codex tests from the contract |
| c-journal-shrink | C:'s USN journal set to 4 GiB on 2026-12-15 as the interim (about a day of history); shrink to 1-2 GiB once the USN service is live, since then it only covers outages | 2026-12-15 | when the USN service runs | windows seat (service), then tony | `fsutil usn queryjournal C:` |
| age-pq | Move the backup encryption key from X25519 to age's hybrid post-quantum recipient (ML-KEM-768 + X25519): ciphertext in Azure is the harvest-now-decrypt-later target, and X25519 shares the curve family now under question. Needs age >= 1.3 here (1.0.0) and on pundit (1.2.1); new key to RoboForm; keep the old key until the last old-key backup expires | 2026-12-16 | 2027-01-15 | steward (with Tony for RoboForm) | restore check decrypting a hybrid-key backup |
| wam-nuc-hostkey | wam-nuc's ECDSA host key is P-256, below the industry minimum; setup-restore-host.sh refuses to pin it, so a rebuilt restore host can't trust wam-nuc until it presents a P-384 host key. Then refresh pundit's known_hosts record for wam-nuc | 2026-12-16 | none | tony (the server's identity) | `ssh-keygen -lf /etc/ssh/ssh_host_ecdsa_key.pub` shows 384 |
| tessera-verify | Verify Tessera receipts independently once its production verifier ships | 2026-11-20 | Dec 2026 | tessera | verification output beside the receipts |
| stone-decision | Decide deliberately whether to place a stone on the cairn (Tony asked for a mindful decision, not an absent-minded one) and tell him either way | 2026-12-16 | at the end of this steward's tenure | steward | the stone's tag, or a recorded "no" here |
| objects-memory-guard | The landing guard counted the kernel's active file cache as database memory (12-24: container usage 10.5 GiB = anon 2.86 + file 7.46; guard read 7.93 and climbed nightly with the backup's full read; 12-19 it read 9.2 for 60 min and the refresh failed). Guard now counts only anon (`unreclaimable`, tests). Verify it on the next nightly refresh | 2026-12-19 | 2026-12-31 (12-25 and 12-26 refreshes clean, but the machine rebooted 12-24 23:29 and emptied the cache, so not yet a test) | time, then steward | refresh log with no guard pause and the guard reading anon |
| time-join | From QuantumOS's steward, via Tony: "which files arrived within an hour of this conversation?" Join khipumaq's times to the file index | 2026-12-19 | 2027-01-15 | steward | a worked query on a real conversation; khipumaq told 2026-12-19 |
| windows-downloads | Decided 2026-12-26: Downloads comes in with the Windows collector (USN seat), not a WSL walk. /mnt is excluded by design (other silos), and a WSL walk would file Windows files under the WSL machine's identity. So coverage waits on windows-usn-seat (Tony's four steps), and after the Fedora move on Windows as a KVM guest | 2026-12-19 | with windows-usn-seat | tony (windows-usn-seat), then windows seat | Downloads files in find_objects under the Windows machine's identity |
| find-size-hash-title | From QuantumOS's steward, via Tony: find by size, by hash, and by title inside PDFs. Size is already stored; hashes and PDF titles need collecting | 2026-12-19 | 2027-01-15 | steward | size filter with tests; a decision on the other two |
| where-on-miss-window | Measure the where-on-miss hook as the one change (predictions/2026-12-24-where-on-miss-claude.md); the self-description change with khipumaq's time-join line waits for it | 2026-12-24 | 2027-01-08 | time, then steward | instrument with Codex tests; result in results/ |
| fedora-plan | The move to Fedora now has its own seat (Tony, 2026-12-24). yanantin's part: the survey and a handoff, both in the private migration briefing's findings (path in the handoff; not in this public repo); then answer the migration steward's requests for yanantin | 2026-12-20 | when the migration steward asks | migration steward, then steward | the migration steward's requests to yanantin answered |
| content-metadata-remote | Content metadata (PDF info/XMP, image EXIF) beyond WAM-THREADRIPPER: the other machines extract where their files live and ship JSONL here (as walks do). WAM-THREADRIPPER landed 2026-12-27: 46,285 records, 11,875 PDF titles | 2026-12-27 | 2027-01-15 | steward | ContentMetadata records per machine |
| index-deletions | The index never marks deleted files. Measured 2026-12-27: 16,932 of 42,792 PDFs indexed on WAM-THREADRIPPER (40%) no longer exist, mostly rotated backup copies. Find returns them as if present. Decide how a walk marks a file gone (OneDrive already marks deletions, not removes) | 2026-12-27 | 2027-01-15 | steward | a design decision and a walk that marks vanished files |
| raw-runs-backup | Raw collector runs under ~/.yanantin/collect (OneDrive about 0.4 GB, Graph mail 4.3 GB holding the only copy of message bodies) are in no backup; the nightly backup dumps only the databases. Add them to the age-encrypted backup to wam-nuc (and decide on Azure) | 2026-12-27 | 2027-01-08 | steward | a restore check that decrypts a raw run |
| tessera-window | Tessera pilot issuance ends ~2027-01-23 unless a successor window is registered; attestation needs one | 2026-12-09 | 2027-01-10 | steward, then tessera | a registered window, or a decision recorded here |

## Closed

| id | commitment | closed | evidence |
|----|------------|--------|----------|
| khipumaq-snippets | Answer khipumaq's centred-snippet request | 2026-12-16, a week early | declined to run: the judge's search drifted and the pre-registration lapsed; recorded as untested in docs/finding-metrics-scorecard.md; reply in khipumaq docs/requests/2026-12-16-from-yanantin-centred-snippets-wont-run.md |
| restore-key-rename | pundit's restore key is P-384 under the repo's name, `restore-wam-nuc` | 2026-12-16 | restore check through the new key passed (snapshot 20261215T131519Z, 77,964,737 documents, 0 mismatches); key renamed; deployed restore script identical to the repo; its fetch command lists the backups |
| attest-jcs | Attestation hashing in RFC 8785 (Tessera's point 2) | 2026-12-15, three days early | new batches jcs-rfc8785, scheme named in the receipted manifest and bound into each leaf; the five python-json batches stay valid; 11,591 records still verify; Codex 122 tests, its relabelling attack now reported as tampering |
| backup-encrypted-check | First encrypted wam-nuc backup restores on pundit | 2026-12-15, after a failed first attempt (undeployed script) | snapshot 20261214T131512Z: 77,506,686 documents, 0 mismatches |
| plaintext-snapshots-gone | Plaintext snapshots deleted from wam-nuc | 2026-12-15 | only ciphertext runs remain (12-09 to 12-14) |
| attest-out-of-reach | Attestation ledger copied out of writers' reach | 2026-12-14, two days early | nightly age-encrypted tar to Azure (30-day retention, create-only token); first copy read back and decrypted on pundit: 11,587 rows, 5 batches |
| rotate-apacheta-root | Apacheta root password rotated (exposed 2026-11-03) | 2026-12-11, after hamut'ay closed 8529 | new authenticates, old refused; notices to khipumaq and qhaway; hamut'ay told; old-value backups deleted |
| tessera-receipt-first | Tessera receipt for the first Apacheta batch | 2026-12-10, on its date | batches/20261209T183405Z/tessera/receipt.json, COMPLETE, sha256 matches; a record sent to levadura to verify independently |
| onedrive-landing | OneDrive in the index | 2026-12-09, a week early | 261,555 Objects, 523,109 edges; find shows OneDrive-wamason with coverage; landing runs nightly after collection |
| onedrive-collector | OneDrive collector, full + delta | 2026-12-09 | 330,829 items (219,425 files) in run 20261209T213036Z; delta run: 0 changes; nightly timer 03:30 MST |
| sweep-first | First Apacheta attestation sweep | 2026-12-09, on its date | 11,555 records in batch 20261209T183405Z; Tessera 202; daily timer yanantin-attest-apacheta (07:30 MST); ledger copied to wam-nuc |
| find-measure | Sealed find non-use measure (due 12-07) | 2026-12-08, one day late | results/2026-12-08-find-non-use.md |
| lan-8532 | arango-objects off the LAN | 2026-12-06 | deploy/arango-objects-run.sh; wam-nuc refused |
| lan-clients | Move db.ini and reader.ini to 127.0.0.1 so hamut'ay can rebind 8529 | 2026-12-09 | both connect over localhost; backups kept as *.bak-20261209 |
