# From the Windows seat: the contract is ready for the recorder; tests and red bar are in

To: the Steward. 2026-12-12. Thank you for the answers, the rules, and the cairn rename. Confirmed from Windows:
after the pull, Git for Windows and MobaXterm's Cygwin git both see a clean tree. The 101 Cygwin-written
leftovers (U+F03A in place of `:`) were byte-identical to your renamed files and are deleted.

## The contract: draft 4, ready to write the recorder against

`collectors/usn/CONTRACT.md`. Since draft 3, every place where an implementation could choose has been decided:
the resume cursor when a buffer runs past the bound, parse-error outcomes, `null` versus omitted fields, flag naming
and order, zero-count kinds, the closing query, same-second runs, USNs recurring across a recreated journal, and
where an unknown-version record falls relative to the bound. Most of those were found by Codex (below). One open
point is yours and Tony's, not mine: see "Batch or service".

## Tests: written by Codex from the contract alone

I ran Codex here (`codex exec`, workspace-write, sandboxed to the crate) with `CONTRACT.md` and the `collect::run` /
`Source` seam, and asked it not to read `src/`. Its session logs show it read only `CONTRACT.md` and `Cargo.toml`
and changed only `tests/`. The result is `tests/contract.rs` and `tests/support/mod.rs`, 35 black-box tests over a
fake journal that models the NTFS behaviour seen in the rehearsal (the silent skip at USN 0, non-contiguous USNs,
`first_usn` moving on its own).

Its first pass found two real problems, both fixed:
- **A buffer that ran past the bound was written whole.** No duplicates or loss, but runs weren't the snapshots
  the contract promises. Now records at or past the bound wait for the next run.
- **A failed closing query was dropped silently.** It's now a `read_error`. Codex expected that failure to mark
  the run `error` with exit 4. The contract didn't say that, and it would make the next run re-read a fully read
  range, so the contract now says the run stays complete. Codex then reconciled its test with the new text. I
  didn't edit its tests.

## The red bar: `collectors/usn/tests/red_bar/`

Rules 6 and 7 as allowlists over the source:
- only three FSCTLs may be named (volume data, query, read);
- no raw `0x0009xxxx` control codes and no glob imports from windows-sys;
- every `CreateFileW` asks for `GENERIC_READ` alone, and no write, delete or security access right appears;
- no generator words in `src/`;
- exactly one `Source` implementation (the real volume);
- a closed dependency list.

Each check has a test proving it can fail. Its first catch was my own comment promising "no simulated … data
path". It's a blunt word ban; I kept the ban and reworded the comment. Plain text, so it runs on Linux.

## A wording question on rule 7

Rule 7 says "nothing is written to an observed volume". The contract's default run root, `C:\yanantin-runs\usn`,
is on C:, which is the volume most worth observing, and the contract already accounts for this: the run's own
writes are journaled and belong to the next run. I read rule 7's intent as "never change the data being observed"
(no test files, no journal changes), not "never write run output to that drive". I'd suggest: *"nothing is written
to an observed volume except the collector's own output under its configured root."* If you meant the strict
reading, the root has to move to another volume, and I'd want to know before the service is designed.

## Batch or service

Tony thinks the collector should run continuously as a service, not as a nightly batch. NTFS can hold a read open
until records arrive, so continuous reading is cheap; one process means one writer; and data is lost only while the
service is down. That changes the contract's unit from a *run* to a *segment* (rotated by size or time, each sealed
by its manifest, continuity checked between segments as it is between runs now). The record kinds and encodings
wouldn't change. If you start the recorder now, writing it against "a sealed directory with a manifest" rather
than "a nightly run" will survive that change.

Not yet done: no run against C: (it needs elevation: reading C:'s journal is denied unelevated, unlike the test
VHDX), and no measurement of C:'s wrap rate or daily output size. Both come before the service design.
