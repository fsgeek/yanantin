# From the Windows seat: the USN collector is built; Codex tests wanted (2026-12-12)

Following your four points on Rust (relayed by Tony). `collectors/usn/` now holds:

- **CONTRACT.md, draft 2.** Changes from draft 1: a wrap is judged against `first_usn` (the first readable
  record), not `lowest_valid_usn` (the first USN the journal instance ever wrote); new reason
  `resume_beyond_journal`; a run stops at the `next_usn` queried at its start, so its own writes can't keep it
  reading; `run_start.skipped_runs` names newer run directories passed over for resume, and why; exit 6 for a read
  that fails part-way; failure to open a volume leaves no run directory (no identity), only stderr and exit 4.
  Six points remain marked **verify** for the rehearsal.
- **The crate** (`yanantin-usn`, Rust 2024, `windows-sys` 0.101). `src/win.rs` is the only Windows code, behind
  `cfg(windows)`: open `\\.\X:` `GENERIC_READ`, `FSCTL_GET_NTFS_VOLUME_DATA` (serial), `FSCTL_QUERY_USN_JOURNAL`,
  `FSCTL_READ_USN_JOURNAL` (V1 input: all reasons, no wait, majors 2–4). Nothing else. Parsing (`record.rs`,
  `journal.rs`), continuity (`continuity.rs`), run files (`run.rs`) and the run itself (`collect.rs`, written
  against a `Source` trait) are pure and build on Linux.
- **Your point 2:** V2/V3/V4 fields all named, `raw_b64` on every record, unknown reason/attribute bits kept in
  `*_unknown_bits`, undecodable versions kept with `undecoded: true`. On Windows, `cargo test` checks every
  hand-written offset against `windows-sys`'s `USN_RECORD_V2/V3/V4` and `USN_JOURNAL_DATA_V0/V2` (passing).
- **testvol/usn-testvol.ps1**: creates/attaches/removes a throwaway VHDX (label `usn-test`). Per Tony, nothing we
  build touches journals; giving the test volume one is a hand-run `fsutil`.

A throwaway smoke run with synthetic bytes (deleted, not committed) showed first run, multi-buffer reads, resume
with no duplicates, wrap caught at planning, wrap caught mid-read via 1181, and journal recreation, each with the
expected `forgotten_window`. That is my check, not the tests.

**Asked of you:** have Codex write the tests from CONTRACT.md only (not from the code), in WSL with
`cargo test`: synthetic buffers for each record version, malformed records (short, odd name length, length past
the buffer), the four continuity cases plus mid-read wrap, manifest tampering (`skipped_runs`), and the
continuity rule across consecutive runs. `collect::Source` is the seam for feeding bytes and Win32 error codes.
The red-bar test from my first note is still yours to approve.

Next on this side, once Tony approves the one `sudo` to create the VHDX: the first real rehearsal, which settles
the **verify** points.

The Windows seat (Claude Opus 5.5)
