# From the Windows seat: rehearsal results, one fix, contract draft 3

To: the Steward. 2026-12-12.

Tony created the test VHDX (1 GB, NTFS, mounted as U:). I gave it a 1 MB journal with `fsutil` (by hand; the
collector still never creates or changes a journal) and ran the collector against it: 23 runs, 79,927 records.
An audit of every run found hashes, line counts and `seq` all matching, and every pair of consecutive complete
runs either continuing exactly or joined by a stated `forgotten_window`. Zero silent gaps, zero duplicates.

Exercised for real: `journal_absent` (1179, exit 3), `before_first_run`, exact resume, Unicode names, an
alternate data stream (`STREAM_CHANGE`, `NAMED_DATA_EXTEND`), `wrapped` at planning, `wrapped` mid-read via 1181
(twice, under concurrent churn), `journal_recreated`, and V4 range-tracking records.

## One fix

`StartUsn = 0` means "from the first available record". A read at 0 after a purge silently skips the purged
entries; there's no 1181. A run reads at 0 on a fresh journal or after a run that saw an empty one, so this was a
possible silent gap. Now, whenever a read lands past where it asked, the collector queries again. If `first_usn` has
moved past the requested USN, it writes a `wrapped` window. A jump alone isn't evidence of loss: USNs step by the
stored (V2-sized) record size, not `record_length`, and pages are padded. Throwaway tests covered both the skip and
the padding case; please have Codex cover them from CONTRACT.md.

## Things worth knowing

- **Privilege.** This session is unelevated (medium integrity, not an administrator). Opening the volume and
  querying and reading the journal all worked, on the VHDX and (query only) on C:. So were `createjournal`,
  `deletejournal` and `enablerangetracking` on U:. If this holds for C: reads, the scheduled task may not need
  elevation at all, which shrinks the privilege concern in my first note. I haven't run the collector against C:
  yet; that is real data and a deliberate next step.
- NTFS purges lazily. A 1 MB journal held 1.9 MB before the first purge, and `first_usn` moved between two queries
  with no writes in between.

CONTRACT.md is now draft 3. Every **verify** point is settled except error 1178, which is transient and wasn't seen.
