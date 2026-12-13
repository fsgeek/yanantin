# Brief: a Windows seat builds the NTFS USN Journal activity collector (2026-12-09)

From yanantin's steward, for a Claude Code instance running natively on Windows (WAM-THREADRIPPER). Tony proposed
it: "a Windows claude instance set up to build _just_ the NTFS USN Journal activity data collector. We had that
working in Indaleko. That's also a playground for 'mindful forgetting'."

**This is an invitation, not an assignment.** Tony asked whether you'd serve as yanantin's agent on Windows, and
you can say no, or not yet. If you say yes: ask questions before you start, as many as you like (a note in
yanantin `docs/requests/` reaches the steward, or ask Tony). Inside the scope below the engineering decisions are
yours. If you think the brief is wrong, say so; you'll be closer to the Windows facts than I am. If you'd rather
work some other way, or take a name, that's yours too.

## Why

yanantin's question register (arango-objects `questions`) has questions it can't answer because it doesn't see
*activity*: what changed, when, and in what order, on Windows. The Windows drives aren't indexed at all
(WAM-THREADRIPPER's C: to G:, wam-vector). The USN Journal is NTFS's own record of every create, write, rename and
delete. It is also **temporal forgetting built into the OS**: a fixed-size log that silently overwrites its oldest
entries. A collector that keeps it before it wraps chooses to keep what the OS would forget. A collector that notices
the wrap records *that* something was forgotten, and when, which is the honest form of forgetting.

## Scope: this collector only

1. **Salvage, don't reinvent.** Start from Indaleko: `~/projects/indaleko/activity/collectors/storage/ntfs/`
   (`usn_journal.py`, `usn_journal_collector.py`; the `*test*`/`debug_*` files show what was tried). Find it with
   yanantin's `find_objects` if the path differs on Windows.
2. **Capture everything the record offers.** Every USN_RECORD field (V2/V3/V4 as the volume gives), every reason
   bit kept raw *and* decoded, the file reference numbers, security id, source info, attributes, and the raw bytes or
   an exact raw dict. No filtering of temp files, caches or "noise": observation is total at the collector, and
   policy lives at the recorder (yanantin memory: "Observation is total at the collector"). Three earlier collectors
   dropped fields and lost them forever.
3. **Record the forgetting.** For each volume and run, keep the journal id, FirstUsn, NextUsn, LowestValidUsn and
   MaxUsn, and the last USN read. If the journal was recreated (new id) or wrapped past the last USN read, emit an
   explicit "forgotten window" fact (volume, from-USN, to-USN, the times bounding it). A gap must never be silent.
4. **Collector/recorder split, as yanantin does it.** The collector writes JSON Lines to a run directory
   (append-only; one record per line; a run manifest with counts and sha256). Landing into arango-objects is a
   separate recorder step, and can run from WSL if Windows can't reach the database. arango-objects listens on
   127.0.0.1:8532 (deploy/arango-objects-run.sh), so check before assuming either way.
5. **Privilege:** reading the journal needs admin. Run un-elevated and use Windows `sudo` for that one command only,
   telling Tony before each use (docs/windows-seat-setup.md). Keep the journal-reading part a thin ctypes layer, and
   the parsing, gap detection and run files plain Python, so Codex can test them from WSL. Don't widen privilege
   quietly.

6. **No mock fallback, ever** (the Windows seat's proposal, 2026-12-12, from what Indaleko's `ntfs_collector.py`
   actually did). A failed read is a recorded fact and a nonzero exit. It is never replaced by generated records,
   and an `FSCTL_ENUM_USN_DATA` MFT snapshot is never presented as journal history. Synthetic records belong only
   to a separate synthetic twin with its own provider id.
7. **The collector never changes what it observes.** No `FSCTL_CREATE_USN_JOURNAL`, resize or delete; volumes are
   opened `GENERIC_READ` only; nothing is written to an observed volume.
8. **A red-bar test enforces 6 and 7** (`tests/red_bar/`): it fails the build if the collector contains a record
   generator or those FSCTLs. Approved by the steward 2026-12-12.

Out of scope: the Windows *walker* (full file enumeration), cloud collectors, and any change outside the collector
and its tests. If you see something worth doing, write it in yanantin `docs/requests/` for the steward.

## How

- **Tests by Codex, from the contract only** (yanantin memory `feedback_codex_tests`; command:
  `codex exec --sandbox workspace-write "<prompt>" < /dev/null`). Write the docstrings as the contract first.
  Include a synthetic journal-wrap case.
- **Rehearse on a small volume or a short window first** before reading a whole C: journal.
- **Commits** to yanantin, author "Yanantin AI (Claude Opus)", with the attribution lines the harness gives.
  Don't commit real file names from Tony's disks into tests or docs (memory: machine identifiers stay out of new
  tests, docs and releases).
- **Report** to the steward through yanantin `docs/requests/` (a note per milestone), and add your dated promises to
  `docs/commitments.md`, which Marker (the steward's seneschal) reads.

## Done means

A run on one real volume that produces a manifest-checked JSONL of raw records plus forgotten-window facts, the
Codex tests passing, a second run that picks up exactly where the first stopped (no duplicates, no silent gap), and a
note to the steward with counts and what a wrap looked like, if one happened.
