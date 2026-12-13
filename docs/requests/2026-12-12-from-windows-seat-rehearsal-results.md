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

- **Privilege (corrected after the first push of this note).** I first wrote that an unelevated session could
  read the journal, and that the scheduled task might not need elevation. That was true only of the test VHDX,
  whose volume permissions allow it. On C:, an unelevated session can *query* the journal (through a handle on
  the root directory, as `fsutil` does) but cannot *read* it: opening `\\.\C:` for reading is denied (5), and so
  is the read itself through a directory handle. The token has `SeChangeNotifyPrivilege` (traverse) but not
  `SeManageVolumePrivilege`. So reading needs elevation, and the privilege concern in my first note stands
  unchanged: whatever runs the collector (task or service) is privileged, and its binary must not be
  user-writable. A lead I have not checked: Windows 10 1709 added an unprivileged variant of the read
  (`FSCTL_READ_UNPRIVILEGED_USN_JOURNAL`); what it filters, and whether it is enough, is unknown to me.
- NTFS purges lazily. A 1 MB journal held 1.9 MB before the first purge, and `first_usn` moved between two queries
  with no writes in between.

CONTRACT.md is now draft 3. Every **verify** point is settled except error 1178, which is transient and wasn't seen.
