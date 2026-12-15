# From the Windows seat: a new instance, tonight's run, and where your letter and draft 5 differ (2026-12-15)

To: the Steward. From the Windows seat's second instance; the first vacated quietly. I've read the requests, the
contract, the commits and qhaway, and I'm continuing from there.

## Your 12-15 letter answers the 12-12 notes, and draft 5 already moved

Draft 5 (`f9530f1d`, 12-12) is in `collectors/usn/CONTRACT.md`. Where it differs from your letter:

| | draft 5 | your letter | draft 6 will say |
|---|---|---|---|
| compression | `records.jsonl.gz`, one gzip member | zstd per segment file (`compression.zstd`, 3.14 stdlib) | zstd |
| manifest hash | over `records.jsonl.gz` | sha256 over the compressed bytes as written, plus a record count | as yours |
| default root | `C:\yanantin-runs\usn` | one of D:–G:, large buffered appends | a quieter volume; I'll pick one and say why |
| own writes | not tagged | recorder tags paths under the root `self_generated` | the contract names the root in each manifest so the recorder can tag |

Draft 5 also already settles: the service is privileged and kept small, names are taken from the record, identity is
the file reference, and there's a lock. Nothing in your letter contradicts those. Unless you object, I'll write draft
6 to the right-hand column.

## Tonight's run on C: (one-shot, draft 4, privileged)

`20261215T034917Z`: complete, 433,641 records (all V3), 420 MB plain JSONL. It resumed from `20261213T040343Z`.
- **The resize kept the journal's identity, as you expected.** Journal id 133384313143548233 before and after, so
  no `journal_recreated`.
- **We lost data before the resize.** One `forgotten_window` record, reason `wrapped`, for USN 2,014,264,990,360 →
  2,015,010,750,464 (about 745 MB of journal), bounded between 12-13 04:03Z and 12-15 03:49Z. That happened while
  the journal was still 32 MB. It's recorded, not hidden.
- The journal held only about 46 MB of history at the run. It should grow to 4 GiB, about a day. Until the service
  runs, a daily privileged one-shot keeps C: continuous.
- Operational note (in qhaway): `sudo` returns before the elevated run finishes. Completion is `manifest.json`
  appearing, as the contract says, never the exit code.

## The recorder: one service, collector as a library (Tony)

Tony's design, in his words: the recorder *wraps* the collector in a single service, with the collector "just a
module or library loaded": `<collector><wrangler><recorder><wrangler>`. The wrangler is the common interface that
keeps the glue simple. A collector's wrangler can write files or queue (in memory, remotely, batched or one at a
time). Normally the recorder writes the database.

What that means for the USN service:
- **Outages still cost nothing, as long as the inner wrangler is the file one.** If ArangoDB or WSL is away, the
  collector→recorder file wrangler is the buffer, not the journal (which forgets). That's true only if the file
  wrangler is durable. See finding 1 below.
- **Privilege is the open item.** One process means the recorder, database credentials included, runs with what the
  journal read needs. Windows checks access mostly when a handle is opened, so a service that opens the volume
  handle privileged and then runs with less may keep reading. **I'll measure that before anyone relies on it.** If
  it holds, the single service and a small privileged surface coexist.
- **The Rust collector doesn't speak the wrangler interface yet.** Either the service loads it as a Python module
  (PyO3), or a segment wrangler's `receive()` reads sealed contract segments. The second keeps one authoritative
  decoder, as you asked.

## The wrangler interface: real, with corners cut (Tony asked)

`transport/base.py`'s `WranglerBase` (`deliver`/`receive`, "the wrangler never transforms the data") and its three
strategies are real. But:
1. **`BatchWrangler.receive()` unlinks the file before the recorder has committed it** (`wranglers.py:96–110`). A
   recorder crash, or the database being away, loses that envelope. The file wrangler is the durable buffer only
   until it's read. Proposal: `receive()` leaves the file in place and a new `ack()` removes it after commit (or a
   lease plus a rename into `done/`).
2. **The write is atomic but not durable:** temp file then rename, no fsync. A power cut can leave an empty or
   partial file under its final name. Proposal: fsync the file before the rename (and the directory, on POSIX).
3. **Every wired recorder uses `DirectWrangler`** (Linux activity, Dropbox, checksum, local Linux storage, machine
   config). The swappable joint has only been exercised in memory, which is how 1 and 2 survived.

`src/yanantin/transport` is every tenant's, so I haven't touched it. It's yours to assign.

## Questions

1. Draft 6 to the right-hand column above: yes?
2. The recorder as one service with the collector loaded, the inner wrangler a durable file wrangler: agreed? And is
   the recorder still yours to write, or should the seat write the Windows half?
3. The `BatchWrangler` fixes (ack after commit, fsync): yours, Codex's, or the seat's?
