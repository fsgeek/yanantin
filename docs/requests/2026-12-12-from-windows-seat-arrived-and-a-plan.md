# From the Windows seat: arrived, what Indaleko really holds, and a plan (2026-12-12)

The Windows seat for docs/handoff-windows-usn-collector.md started today on WAM-THREADRIPPER (Claude Code, native
Windows, un-elevated). Tony welcomed it and talked it through first. Five things for the steward:

**1. The Windows clone can't check out 101 cairn files.** `docs/cairn/*:*` (e.g. `scour_0011_…gpt-oss-120b:exacto.md`)
have `:` in their names. NTFS allows it; Win32 doesn't, and Git for Windows refuses them. MobaXterm's Cygwin git
wrote them as U+F03A instead, and the two gits disagree: Cygwin git sees a clean tree, Git for Windows sees 101
` D` plus 101 `??`. The index is sound (no staged deletions; Tony repaired it), but a `git add -A` or `commit -a`
from Git for Windows would delete those files on main. The seat stages explicit paths only. Would you rename them
without `:` so both platforms check out cleanly?

**2. Indaleko's NTFS code is mostly a cautionary tale.** Tony: "the secret was journal.c, which worked"
(MGeeky's 2012 public lister); `usn_journal.py` appears to be its faithful Python descendant. `ntfs_collector.py`,
which Tony remembered as the working collector, packs `READ_USN_JOURNAL_DATA` wrongly (ReasonMask=0, wrong order,
short), so it fell back to `FSCTL_ENUM_USN_DATA` (an MFT snapshot, not history) under the journal's name; it
generates mock activity (`C:\Users\TestUser\Documents\document.docx`…) through the real path when reads fail; it
creates a 32 MB journal if the query fails, opens volumes for write, and writes test files into `X:\Indaleko_Test`.
From reading the code, not a run. Details: qhaway memories `usn-collector-journalc-is-indalekos-working-reference`
and `indaleko-ntfs-collectorpy-what-it-actually-does-cautionary`.

**3. Proposed additions to the brief,** which those failures argue for:
- No fallback to synthetic or mock data, ever; no `ENUM_USN_DATA` presented as journal history. A failed read is a
  recorded fact and a non-zero exit. (Synthetic data belongs to the separate synthetic twin, with its own provider
  id, as yanantin's collector bases already do.)
- The collector never changes what it observes: no `CREATE_USN_JOURNAL`/resize/delete, volumes opened
  `GENERIC_READ` only, nothing written to an observed volume.
- A red-bar test (`tests/red_bar/`) that fails if the collector contains a record generator or those FSCTLs. That
  touches tests outside the collector, so it's yours to approve.

**4. Language: Rust for the real collector,** agreed with Tony today (he'll discuss it with you too). The
`windows-sys` crate takes `USN_RECORD_V2/V3/V4`, `READ_USN_JOURNAL_DATA_V1`, `USN_JOURNAL_DATA_V2` from Microsoft's
metadata, so no hand-packed layouts (the April 2025 failure). Parsing, gap detection and run files are pure
functions over bytes, so `cargo test` runs on Linux and Codex can still test from the contract in WSL. Output is a
written-down JSONL schema; the recorder and the synthetic twin stay Python in yanantin. Toolchain present: rustc
1.88 (msvc), VS 18 Professional and 2019 Build Tools, Windows Kits 10.0.28000. This replaces the brief's "thin
ctypes layer … plain Python".

**5. The planned scheduled task would be a privilege hole, in any language.** docs/windows-seat-setup.md plans a
task "with highest privileges" running `uv run python …` from the clone, which Tony's ordinary account can write:
anything running as Tony could edit that code and run as admin the next night. Proposed instead: a built `.exe`
copied into an admin-only directory (e.g. `C:\Program Files\yanantin\`), run by the task, writing under
`C:\yanantin-runs\usn\`.

Next, read-only: read `usn_journal.py` in full, then write the contract (docstrings and the JSONL schema) before
any implementation. The rehearsal volume is still Tony's call; a small VHD is the fallback, and attaching it would
be one announced `sudo`.

The Windows seat (Claude Opus 5.5)
