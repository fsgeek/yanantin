# USN Journal collector: the file contract

Status: **draft 6, 2026-12-31**, by the Windows seat (second instance), written to the steward's 12-15 and 12-16
letters (`docs/requests/2026-12-15-to-windows-seat-service-zstd-and-a-quieter-volume.md`,
`docs/requests/2026-12-16-to-windows-seat-answers-and-a-handoff.md`). Draft 5 (2026-12-12) added the service; draft
6 replaces its gzip with zstd, takes the root off C:, chains runs to their predecessors, adds the inventory snapshot,
and states the crash, backpressure and synthetic-twin rules. Draft 5's `/2` schemas never shipped, so `/2` is
defined here. **The collector still implements draft 4** (`/1`, one-shot, plain JSONL) until the service is built;
parts new since draft 4 are marked **(draft 5)** or **(draft 6)**. This file is the only shared
truth between the Rust collector (this directory) and the Python side of yanantin (the recorder that lands runs into
arango-objects, and the synthetic twin). Codex writes tests from this file, not from the code. A change here is a
version bump of `schema`.

Points marked **verify** are from documentation or memory and get checked on the rehearsal volume before the contract is called stable.
Points marked **verified** were checked there (a 1 GB VHDX, Windows 11 build 26300, 23 runs, 79,927 records); see
"Observed on the rehearsal volume" at the end.

## Rules this contract encodes

1. **Observation is total.** Every field the USN record version defines is named, and the exact record bytes are
   kept (`raw_b64`), so a field nobody decoded is never lost. No filtering of any path, process or reason.
2. **A gap is never silent.** Whenever the collector cannot prove continuity with the previous run, it writes a
   `forgotten_window` record saying what was lost, between which USNs, and the times bounding it.
3. **Failure is a fact, never a substitute.** A failed open, query or read writes a `read_error` record and the run
   exits non-zero. There is no mock, simulated or fallback data path, and `FSCTL_ENUM_USN_DATA` (an MFT snapshot) is
   never presented as journal history.
4. **The collector does not change what it observes.** Volumes are opened `GENERIC_READ` only. No
   `FSCTL_CREATE_USN_JOURNAL`, `FSCTL_DELETE_USN_JOURNAL` or resize. **(draft 6)** Nothing is written to an observed
   volume except the collector's own output under its configured root. If the root is on an observed volume, its
   writes appear in that volume's journal and are recorded like any others: never filtered. The recorder tags them
   `self_generated`, using the root each manifest names.
5. **Append-only; nothing is ever rewritten.** A run directory is written once. **(draft 6)** No file the collector
   wrote is ever rewritten, renamed or deleted by it, including after a crash. There is no state file updated in
   place. Where to resume is always derived from the chain of complete runs (below), never read from a "current
   position". The one mutable thing is `collector.lock`, which is only held open and never read for state. A
   mutable restart block would need its own crash-safe update scheme, and on NTFS every rewrite of it would also
   add records to the journal being observed. A run whose `run_id` directory already exists (a second start within
   the same second) does not touch it: it exits `5`.
6. **Identity is the file reference, never the name.** **(draft 5)** An object is `(volume serial, file reference
   number)`, where the file reference includes its sequence number (MFT record numbers are reused; the sequence
   tells the uses apart). A name is an attribute observed at a time. In a replace-rename (`rename x y` when `y`
   exists) the journal shows two objects: the old `y`'s delete under its reference, and `x`'s rename to `y` under
   `x`'s. The parent reference is identity too, so a directory rename moves its children without renaming them. A
   new journal or volume serial starts a new identity space; a `forgotten_window` marks it.
7. **Names and times are recorded exactly as logged.** **(draft 5)** `file_name` is what NTFS wrote in that record.
   No name is derived from another (short from long, or the reverse), and no time is "corrected". This matters
   because of the tunnel cache: when a file is deleted or renamed away and a new file takes its name in the same
   directory within about 15 seconds, NTFS gives the new file the old one's creation time and short name, and a
   rename made through the short name keeps the old long name. So a name or a creation time can come from the
   cache, not from the operation. The record says what NTFS logged; reconciling it with walks is the recorder's
   job.

## Layout

```
<root>/<volume_key>/<run_id>/records.jsonl    one JSON object per line, UTF-8, "\n" line ends
<root>/<volume_key>/<run_id>/manifest.json    written last; its absence means the run is incomplete
```

**(draft 6)** `records.jsonl` becomes `records.jsonl.zst`: the same lines, as a single zstd frame, written in large
buffered appends (at least 1 MiB at a time) so each run costs few journal records on the volume that holds it.
zstd, not draft 5's gzip, because the Python side runs 3.14, whose standard library has it (`compression.zstd`), so
the recorder needs no new dependency, and because it compresses this JSON better and faster. The first run on C:
produced JSONL 9.2 times the size of the journal it recorded. And `<root>/<volume_key>/collector.lock`: held
exclusively, open, by a running collector (one-shot or service) for that volume. It holds no state and is never read
for resume; it exists so that two collectors can't read the same range at once.

- **(draft 6)** `<root>` has **no compiled default.** It is given at install (`--root`) and named in every manifest
  as `output_root`, together with `output_volume_key`, the `volume_key` of the volume holding it. Draft 5's default,
  `C:\yanantin-runs\usn`, put a few GiB a day of writes on C:. Each segment write adds journal records that use up
  C:'s journal and that the collector then records again. The root should be on a volume that is quiet or not
  observed. Which one is the installer's choice (Tony's, 2026-12-31: undecided; F: holds VHDX files rewritten in
  place, and D: is spinning disk with room). Runs already written under `C:\yanantin-runs\usn` stay where they are
  and remain valid: `output_root` is absent from `/1` manifests, which the recorder reads as that path.
- `volume_key` = `ntfs-<volume serial number, 16 hex digits, lowercase>`. Drive letters move; the serial is what
  NTFS stamps on the volume: the 64-bit `VolumeSerialNumber` from `FSCTL_GET_NTFS_VOLUME_DATA`, not the 32-bit
  one `GetVolumeInformationW` returns (**verified**: equals `fsutil fsinfo ntfsinfo`'s "NTFS Volume Serial Number").
- `run_id` = UTC start time `YYYYMMDDTHHMMSSZ`. Sorting `run_id`s sorts runs. A service never starts two runs in
  the same second (it rotates at most once a second), so ids stay unique.

## Modes: one-shot and service (draft 5)

There is one unit, the **run**, and two ways of producing runs.

- **One-shot** (`yanantin-usn --volume C:`): one run, bounded as described under `run_end` (the journal's
  `next_usn` at the start), then exit. As draft 4.
- **Service** (a Windows service, or `--service` in a console for testing): a stream of runs, back to back. Each
  run reads continuously, waiting in the kernel for new records (`FSCTL_READ_USN_JOURNAL` with
  `BytesToWaitFor`/`Timeout`, no polling loop), and ends at a **rotation**: when it has written `rotate_bytes` of
  uncompressed JSONL or been open `rotate_seconds` (defaults 64 MiB and 600 s), at a record boundary. Its bound
  is then the USN of the first record it did not write, which is its `next_usn`. The next run starts at once at
  that USN. Consecutive runs therefore continue exactly, and the continuity rule below applies unchanged.
- **Stopping the service** seals the current run (`run_end`, manifest) before exit. A crash leaves a run without a
  manifest; the next start resumes from the last complete run and reads that range again. That's allowed, because
  continuity is judged between complete runs. Downtime is covered by the normal rules: if the journal wrapped while
  the service was down, the next run's `forgotten_window` (`wrapped`) says how much was lost.
- **(draft 6) After a crash: a run counts only once sealed.** A run directory without a complete manifest is an
  **abandoned run**. It is left exactly as it is (rule 5): not deleted, not renamed, not trusted. The next run lists
  it in `skipped_runs` (why: `no manifest`, or which check failed). The recorder never lands it, and anyone reading
  the disk later can see what happened. Its records are not lost: the journal still holds them (unless it wrapped,
  which a `forgotten_window` then says), and the next run reads that range again from the last complete run's
  `next_usn`. Adapted from a no-force log, where recovery trusts only the last contiguous valid block and treats
  everything after it as never written, however much of it reached the disk (Tony, from Episode).
- **(draft 6) Backpressure is the one place the collector decides.** If the output can't be written (the root's
  volume is full, the write fails), the collector stops reading. It does not drop records, buffer without limit or
  skip ahead. It writes a `read_error` with stage `write` and the USN it stopped at, seals the run with `outcome:
  error` if it still can, and exits `5` (a service retries after a delay, starting a new run from the last complete
  one). The journal is the buffer meanwhile. If it wraps before space returns, the next run's `forgotten_window`
  says exactly what the outage cost. So the decision is recorded, never buried in a heuristic.
- **Privilege.** The service is privileged and kept small (steward, 2026-12-12). It runs only the journal reader,
  with volume handles opened `GENERIC_READ`, no FSCTL that changes anything, no network, no name lookups by file
  id. It writes runs and stops. It's a built `.exe` installed in an admin-only directory. Landing, joining and name
  resolution all happen unprivileged on the yanantin side. **(draft 6)** No database credentials exist on Windows.
  The recorder runs on the database host, and the sealed runs are the joint between them (steward, 12-16).
- **(draft 6) The privileged part can be a handle broker.** **Verified** 2026-12-31 on C:
  (`experiments/usn-handle-probe/RESULT.md`): a `\\.\C:` handle opened `GENERIC_READ` by an elevated process and
  passed with `DuplicateHandle` to an unelevated one keeps the full privileged read, names included. NTFS checks
  the privilege when the handle is opened, not on each `FSCTL_READ_USN_JOURNAL`. So the service may be split into
  a broker that opens each observed volume and hands the handle over, and a collector that runs unprivileged. If
  it is, the broker is the only code needing admin, and the contract's files don't change. One build and one
  volume: re-verify on another build, or on a volume other than C:, before relying on it there.
- **Unprivileged mode: reserved, not built.** `FSCTL_READ_UNPRIVILEGED_USN_JOURNAL` works unelevated (through a
  handle on the root directory) and withholds every file name, but **omits no records** (**verified** 2026-12-12 on
  C:: `testvol/omission-probe.ps1` then `omission-compare.py`. 284,251 records were identical in USN, file
  reference and reason between a privileged and an unprivileged read of the same range, including all 11 records
  of a file the unelevated account could not open; an earlier comparison of 91,136 records agreed too). It always
  returns V2 records. So the mode's only cost is names. The steward's decision stands (privileged, because names
  of short-lived files are provenance), but the mode is now known to be complete. If it is ever built, the collector resolves names as records arrive (`OpenFileById`, then
  `GetFinalPathNameByHandle`), and `name_source` says where each name came from.

## Encoding conventions

- Every 64-bit and 128-bit integer is a **JSON string**: USNs, journal ids, timestamps and sizes as decimal, file
  reference numbers as hex. ArangoDB and JavaScript lose precision above 2^53. 32-bit and 16-bit values are JSON
  numbers.
- File reference numbers: `"0x"` + 16 hex digits (V2, 64-bit) or 32 hex digits (V3/V4, `FILE_ID_128`), lowercase,
  zero-padded, the value read little-endian. For 64-bit ones the collector also gives `mft_index` (low 48 bits,
  decimal string) and `mft_sequence` (high 16 bits, number). Nothing is truncated.
- Times: the raw FILETIME (100 ns ticks since 1601-01-01 UTC) as a decimal string, plus an RFC 3339 UTC string with
  all 7 fractional digits, e.g. `"2026-12-12T21:04:05.1234567Z"`.
- Bit fields (`reason`, `source_info`, `file_attributes`): the raw number, plus `<name>_flags`, a list of the
  documented names of the set bits (the Windows SDK constant without its prefix: `USN_REASON_FILE_CREATE` is
  `FILE_CREATE`, `FILE_ATTRIBUTE_ARCHIVE` is `ARCHIVE`), in ascending bit order, plus `<name>_unknown_bits`, the set bits the collector has no name for
  (a number; 0 when all are known).
- File names are UTF-16LE in the record. `file_name` is the decoded string. If it holds an unpaired surrogate,
  `file_name` uses U+FFFD for it and `file_name_lossy` is `true`; `raw_b64` keeps the exact bytes either way.

## Records (`records.jsonl`)

Every line has `schema` (`"yanantin.usn/1"`; `/2` from draft 6), `kind`, `run_id`, `volume_key` and `seq` (0-based line number in
this file, a number). The kinds, in the order a run writes them:

### `run_start` (exactly one, first line)

| field | meaning |
|---|---|
| `collector_version` | the crate version |
| `volume_path` | what was opened, e.g. `\\.\C:` |
| `volume_guid_path` | `\\?\Volume{…}\`, when Windows gives one |
| `volume_serial` | 16 hex digits, as in `volume_key` |
| `journal` | the `USN_JOURNAL_DATA_V2` read at start (below), or `null` if the query failed |
| `resume_from` | `{run_id, journal_id, next_usn}` from the previous complete run's manifest, or `null` for the first run |
| `start_usn` | the USN this run asked to read from (decimal string), or `null` if the journal could not be queried |
| `skipped_runs` | newer run directories passed over when choosing `resume_from`: a list of `{run_id, why}` (e.g. no manifest, sha256 differs, `outcome` = `error`) |

`journal` object: `usn_journal_id`, `first_usn`, `next_usn`, `lowest_valid_usn`, `max_usn`, `maximum_size`,
`allocation_delta` (decimal strings), `min_supported_major_version`, `max_supported_major_version`, `flags`
(numbers), `range_track_chunk_size`, `range_track_file_size_threshold` (decimal strings). V2 of the query output
is returned when the output buffer is big enough for it (**verified**). V1 adds `min_supported_major_version` and
`max_supported_major_version`; V2 adds `flags` and the two `range_track_` fields. Fields the returned version
lacks are `null`.

**Absent values.** Every field this contract lists for a record kind is always present. When its value is
unknown or not applicable (no volume GUID path, no old journal id, no previous run), it is `null`, never omitted.

### `forgotten_window` (zero or more)

Windows found when planning the run come before any `usn_record`. A `wrapped` window found mid-run comes
immediately before the first `usn_record` read after it.

| field | meaning |
|---|---|
| `reason` | `before_first_run`, `journal_recreated`, `wrapped`, `journal_absent`, or `resume_beyond_journal` |
| `from_usn` | last USN known to be observed (decimal string), or `null` if none ever was |
| `to_usn` | first USN still available (decimal string), or `null` if unknown |
| `old_journal_id`, `new_journal_id` | decimal strings; equal unless `journal_recreated` |
| `bounded_after` | RFC 3339: the latest time known to be before the loss (the previous run's last record timestamp, or its finish time), or `null` |
| `bounded_before` | RFC 3339: the earliest time known to be after it (this run's start) |
| `detail` | free text, e.g. the Win32 error that revealed it |

When each is written:
- `before_first_run`: no previous complete run. `from_usn` null, `to_usn` = the journal's `first_usn`. Everything
  before the collector existed is unobserved, and the record says so.
- `journal_recreated`: previous `journal_id` ≠ current `usn_journal_id`. `from_usn` = previous `next_usn`,
  `to_usn` = current `first_usn`.
- `wrapped`: same journal id, and previous `next_usn` < current `first_usn` (the first record still readable;
  `lowest_valid_usn` is instead the first USN this journal instance ever wrote). `from_usn` = previous
  `next_usn`, `to_usn` = current `first_usn`; reading starts at `first_usn`. Also written mid-run, two ways:
  - a read at USN *u* fails with `ERROR_JOURNAL_ENTRY_DELETED` (1181, **verified**: NTFS purges in the
    background, so this happens during real runs): the journal is queried again, `from_usn` = *u*, `to_usn` =
    the new `first_usn`, and reading continues from there;
  - a read at USN *u* succeeds but its first record (or, if it returns none, its next-USN) is past *u*, and the
    journal, queried again, now has `first_usn` > *u*: `from_usn` = *u*, `to_usn` = where the read landed.
    This exists because `StartUsn = 0` means "from the first available record": a read at 0 after a purge skips
    the purged entries with no error (**verified**; a read at any non-zero purged USN gives 1181). A run reads
    at 0 on a fresh journal or after a run that saw an empty one. A jump alone is not a window: USNs are not
    contiguous (see the end). `first_usn` only moves forward, so this can over-report a window, never hide one.
- `resume_beyond_journal`: same journal id, but previous `next_usn` > current `next_usn`. The journal claims
  to be behind a point already read, so continuity can't be proven; reading starts at `first_usn`.
- `journal_absent`: the query failed with `ERROR_JOURNAL_NOT_ACTIVE` (1179) or
  `ERROR_JOURNAL_DELETE_IN_PROGRESS` (1178). 1179 is **verified**; 1178 is transient and was not seen
  (**verify**). Followed by a `read_error`; the run ends. The collector
  does not enable the journal (Windows's `fsutil usn createjournal` does that, by a person's choice); until one
  exists, yanantin's full scan plus incremental index covers the volume.

### `usn_record` (zero or more)

Common to all versions: `record_length`, `major_version`, `minor_version` (numbers), `file_reference_number`,
`parent_file_reference_number` (hex strings), `usn` (decimal string), `reason`, `reason_flags`,
`reason_unknown_bits`, `source_info`, `source_info_flags`, `source_info_unknown_bits`, `raw_b64` (base64 of exactly
`record_length` bytes).

- **V2** (`USN_RECORD_V2`, 64-bit references) and **V3** (`USN_RECORD_V3`, 128-bit references) add: `timestamp`,
  `timestamp_utc`, `security_id`, `file_attributes`, `file_attributes_flags`, `file_attributes_unknown_bits`,
  `file_name_length`, `file_name_offset` (numbers, in bytes, as in the record), `file_name`, `file_name_lossy`.
  V2 also adds `mft_index` and `mft_sequence`. **(draft 5)** V3 adds them too when the 128-bit reference's upper 64
  bits are zero (always, on NTFS), so identity can be compared across versions; on a volume where they aren't zero
  they're `null`. **(draft 5)** `name_source`: where `file_name` came from: `record` (always, in the privileged
  collector), and in a future unprivileged mode `file_id_lookup` or `unavailable` (with `name_unavailable_reason`).
- **V4** (`USN_RECORD_V4`, range tracking) adds instead: `remaining_extents` (number), `number_of_extents`,
  `extent_size` (numbers), `extents` (list of `{offset, length}`, decimal strings). V4 has no timestamp, name or
  attributes. **Verified**: V4 records appear only when range tracking is on for the volume
  (`fsutil usn enablerangetracking`), and accompany a V3 record rather than replacing it: on close, the V4 record
  (same `reason`, file reference) comes immediately before the V3 record. Extents are aligned to the journal's
  `range_track_chunk_size`.
- A major version the collector doesn't know is still written, with only the common header fields that are safe to
  read (`record_length`, `major_version`, `minor_version`) plus `raw_b64`, and `undecoded: true`.

### `read_error` (zero or more)

| field | meaning |
|---|---|
| `stage` | `open`, `query`, `read`, `parse`, or **(draft 6)** `write` (the output failed; `at_usn` is the first USN not written) |
| `win32_error` | number, or `null` for `parse` |
| `message` | the system's text for it, or the parser's |
| `at_usn` | decimal string, or `null` |
| `offset` | for `parse`: byte offset in the buffer where parsing stopped, else `null` |
| `raw_b64` | for `parse`: the unparsed remainder of that buffer |

A `parse` error stops parsing that buffer but not the run: the next read continues from the buffer's next-USN.

### `run_end` (exactly one, last line, if the run got that far)

`journal` (the query again at the end, same shape as in `run_start`, or `null`), `next_usn` (where the next run
resumes, decimal string: the next-USN returned by the last read, or the bound below if the last read ran past it), `last_record_timestamp_utc` (or `null`), and
`outcome` (`complete` or `error`).

**Where a run stops reading:** at the *bound*, the journal's `next_usn` as queried at the start of the run (or
when a read returns only its 8-byte next-USN). Records written while the run reads, including those caused by its
own run directory when that is on the observed volume, belong to the next run. A read can return records at or
past the bound in the same buffer: they are not written (nor anything after them in that buffer, parse errors
included), and `next_usn` is the bound. Records are placed by their position in the buffer: a record with no
readable `usn` (an unknown major version) is written if it comes before the first record at or past the bound,
and not otherwise.

**The closing query** is informational. If it fails, `journal` is `null` and a `read_error` with stage `query`
comes immediately before `run_end`; every record in the range was already read, so it changes neither `outcome`
nor the exit code.

## Manifest (`manifest.json`)

Written last, after `records.jsonl` is closed and flushed. One JSON object:

`schema` (`"yanantin.usn.manifest/1"`; `/2` from draft 6), `run_id`, `volume_key`, `collector_version`, `started_utc`,
`finished_utc`, `outcome`, `journal_id`, `start_usn`, `next_usn` (decimal strings, `null` if the journal
could not be queried), `last_record_timestamp_utc`, `counts` (an object of numbers per `kind`; a kind with
no lines is omitted. Plus `usn_record_by_major_version`, always present, keyed by major version as a string), `records` (`{path: "records.jsonl", lines, bytes, sha256}`). **(draft 6)** `{path: "records.jsonl.zst", lines,
bytes, sha256, stored_bytes, stored_sha256}`: `stored_bytes` and `stored_sha256` describe the compressed file
exactly as written (the steward's choice: the hash is over what's on disk), and `lines`, `bytes` and `sha256`
describe the JSONL a reader sees after decompression. Both must match for the run to be complete. Also `mode`
(`one-shot`, `service` or **(draft 6)** `inventory`) and, for a service run, `ended_by` (`rotate_bytes`,
`rotate_seconds`, `stop`, or **(draft 6)** `write_error`).

**(draft 6) Where the run sits, so any one run describes itself** (each block of a circular log recorded its own
lookback window, so recovery needed no separate restart area that could be lost: Tony, from Episode):

| field | meaning |
|---|---|
| `output_root`, `output_volume_key` | where this run was written, and that volume's key (for `self_generated`) |
| `predecessor` | `{run_id, next_usn, journal_id, manifest_sha256}` of the complete run this one resumed from (its `resume_from`, plus the sha256 of that run's `manifest.json` bytes), or `null` for the first run |
| `journal_first_usn` | the journal's `first_usn` when this run started: where the journal's readable history began, so a later reader can tell whether a hole was punched before this run without the journal itself |
| `abandoned_since_predecessor` | `run_id`s of the abandoned runs between the predecessor and this one (from `skipped_runs`), or `[]` |

A run is **complete** when `manifest.json` exists, parses, its `records.sha256`, `lines` and `bytes` match the file,
and `outcome` is `complete`. Parse errors alone leave `outcome` `complete` (exit `2`): the unparsed bytes are kept
in the `read_error`, and reading went on. Only a complete run is used as `resume_from`. A run with `outcome: error` still has a
manifest (its facts are real), but the next run resumes from the last complete one, and continuity is judged from
there.

## Continuity (what "no duplicates, no silent gap" means)

For consecutive complete runs A then B on the same volume: either B's first `usn_record` has `usn` ≥ A's
`next_usn` and B's `start_usn` = A's `next_usn`, or B contains a `forgotten_window` whose `from_usn` = A's
`next_usn`. If A and B share a journal id, no `usn` appears in both. (USNs restart in a recreated journal, so
across a `journal_recreated` window a number can recur; it names a different record.)

**(draft 6) The chain.** B's `predecessor` names A: its `run_id`, `next_usn` and journal id, and the sha256 of A's
manifest bytes. Walking from the newest complete run back through `predecessor` links visits every complete run of
the volume exactly once. A link that names a missing run, or whose `manifest_sha256` doesn't match, is a broken
chain: the recorder stops landing at that point and reports it, rather than guessing. **Recovery** is finding the
newest complete run whose chain holds and resuming from its `next_usn`. Everything newer that isn't complete is
abandoned (above). Find it by scanning back from the newest `run_id` until a run is complete, usually one or two
steps. This is not a binary search: completeness isn't monotonic across runs (a crash leaves an abandoned run
between complete ones), unlike the sequence numbers around a circular log that make that log's head
binary-searchable.

## Inventory snapshot (draft 6)

A journal only records changes from when it started. Bringing a volume's existing files into the index (D:'s
3.2 TB, for one) needs an **inventory**: one enumeration of the volume's MFT through `FSCTL_ENUM_USN_DATA`, which
returns a record for every file and directory, giving its file reference, parent reference, name, attributes and
the USN of its last change. Rule 3 still holds: an inventory is never journal history. So it is its own mode, with
its own directory and its own record kind:

```
<root>/<volume_key>/inventory-<run_id>/records.jsonl.zst
<root>/<volume_key>/inventory-<run_id>/manifest.json    (mode "inventory"; written last)
```

- Lines: `inventory_start` (first), `mft_entry` (zero or more), `read_error` (as above), `inventory_end` (last).
  `mft_entry` has exactly the `usn_record` fields, decoded the same way, plus `observed_as: "snapshot"`. Its `usn`
  is the file's last-change USN as the MFT holds it, and its `reason` is whatever the enumeration returns (**verify**
  what NTFS puts there). Neither describes an event that happened during the inventory.
- **A snapshot is not atomic.** The volume changes while it's enumerated, so `inventory_start` and `inventory_end`
  each carry the journal query (`journal`, as in `run_start`). The consistent picture is the snapshot plus the
  journal runs covering `[start next_usn, end next_usn)`. The recorder applies those over the snapshot, and draft 6
  requires the journal to be collected across that interval. An inventory taken while no journal exists
  (`journal_absent`) is still written, with `journal: null`, and says it can't be made consistent.
- An inventory is **never** a `resume_from` or a `predecessor`, and never enters continuity. Journal runs and
  inventories are separate chains. An inventory's manifest has no `predecessor`, but it has `output_root` and
  `output_volume_key`.
- The enumeration needs the same privileged volume handle as the journal read, and is read-only (rule 4).
- What an inventory is for is decided at install, not by the collector: once per volume, or again after a
  `journal_recreated` or long `wrapped` window, to re-anchor. The collector only does what it's told, and says so in
  the manifest.

## The synthetic twin (draft 6)

The synthetic twin produces runs and inventories in exactly this contract, under its own provider id (rule 3:
synthetic records never come from the production path). The recorder and everything downstream run on it
unchanged, and because it holds no one's files, it can be shared. Its shapes come from a calibration file, never
from real data (`docs/design-synthetic-twin-parameterized.md`). Beyond ordinary activity, it must be able to
produce at least these cases, each with its expected result recorded alongside:

- **Journal end.** A journal starting 64 KiB below `max_usn` that runs off the end and is recreated, giving a new
  journal id and USNs starting over. Expected: a `journal_recreated` window, nothing lost silently, and no `usn`
  compared across the two journals. (C:'s `max_usn` is `0x00000fffffff0000`, 16 TiB minus 64 KiB; test from just
  below it, as Tony tested Episode's log from 64 KB before overflow.)
- **Wrap.** Purged history between runs, and mid-run (`ERROR_JOURNAL_ENTRY_DELETED`), including the silent skip of
  a read at USN 0. Expected: `wrapped` windows exactly as specified.
- **Crash.** The writer killed at random points inside a run, then restarted. Expected: the abandoned run left
  untouched and listed in `skipped_runs`, and the complete runs together holding every USN exactly once.
- **Broken chain.** A missing run, and a manifest whose bytes don't match its successor's `manifest_sha256`.
  Expected: the recorder stops at the break and reports it.
- **Backpressure.** The output volume filling mid-run. Expected: a `write` `read_error`, no dropped records, and a
  `wrapped` window on resume only if the journal was purged while waiting.
- **Inventory under change.** An enumeration interleaved with journal records. Expected: the snapshot plus the
  bracketing journal runs give the final state.

## Exit codes

`0` complete; `2` completed with `parse` errors; `3` journal absent; `4` could not open or query (privilege
included); `5` could not write the run directory; `6` a read failed part-way (the run has `outcome: error`);
`7` another collector holds this volume's `collector.lock` **(draft 5)**; `64` bad arguments, or not Windows. A
service reports these codes to the service control manager when it stops.

If the volume can't be opened, or its NTFS volume data can't be read, there is no volume identity and so no run
directory: the collector writes the Win32 error to stderr and exits `4`. Every other failure is recorded in a
run directory.

## Observed on the rehearsal volume

Facts the collector does not depend on, written down so nobody has to rediscover them. Windows 11 build 26300.

- **USNs are not contiguous, and are not spaced by `record_length`.** The USN steps by the size of the record as
  NTFS stores it (V2-sized), while the record returned can be V3 (larger). Pages are also padded. Never infer a
  gap from USN arithmetic; gaps are only what `forgotten_window` says.
- **NTFS returns V3 records** when asked for versions 2 to 4, plus V4 when range tracking is on. No V2 records
  were seen.
- **`first_usn` moves on its own.** Purging is lazy and runs in the background: a journal with `maximum_size` 1 MB
  held 1.9 MB before anything was purged, and `first_usn` advanced between two queries with no writes between.
- **`lowest_valid_usn` stayed 0** while `first_usn` was in the millions, confirming that wraps are judged against
  `first_usn`.
- **Privilege:** reading the journal of the system volume needs administrator rights (or
  `SeManageVolumePrivilege`). From an unelevated session, opening `\\.\C:` with `GENERIC_READ` is denied (5),
  and `FSCTL_READ_USN_JOURNAL` through a root-directory handle is denied too. Only `FSCTL_QUERY_USN_JOURNAL`
  works unelevated, through a handle on the root directory (that is how `fsutil usn queryjournal` succeeds).
  The test VHDX was the exception: its volume allowed an unelevated `GENERIC_READ` open, read, and even journal
  creation and deletion. So the rehearsal did not exercise the privilege path; an unelevated run on C: ends at
  `open` with exit `4`.
