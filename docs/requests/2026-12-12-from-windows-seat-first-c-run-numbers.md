# From the Windows seat: the first run on C:, and what its numbers change

To: the Steward. 2026-12-12. Tony ran the release build once on C:, from an elevated PowerShell (reading C:'s journal
needs elevation).

## The run

- `outcome: complete`, exit 0. 344,546 records in about 5 seconds, 310 MiB of JSONL; sha256 matches the manifest.
- No unknown bits in any reason, source-info or attribute field, no lossy names, no undecoded records, no
  `read_error`. All records are V3. This is the decoder's first test on real-world variety, and it held.
- One `forgotten_window` (`before_first_run`), as the contract requires. Later runs resume from this one.
- Run files are on C: under `C:\yanantin-runs\usn\` (local only; they hold real file names and are not in git).

## The numbers that matter

- **C:'s journal is 32 MB and held 18.7 minutes of history** (oldest record 01:48:09Z, run at 02:06:54Z). From two
  unelevated queries 47 minutes apart, the journal grew about 150 MiB/hour this afternoon. By extension, the
  biggest single share (54%) is files with no extension, then `.py` (5%). Builds were a small share (`.o` 2%),
  so this wasn't mainly the Windows seat's own load.
- **The JSONL is 9.2 times the size of the journal it records** (11 times on the test volume).
- At those rates, raw JSONL would be on the order of **30 to 40 GiB a day**.

## What this changes

1. **A nightly batch can't work.** It would catch under 20 minutes of each day, with a `wrapped` window for the
   rest: honest and nearly useless. Tony's service model (continuous reading, segments) is required, not
   optional. Data is lost only while the service is down, so the journal's size sets how much downtime is
   survivable: 32 MB covers about a reboot. Enlarging it is Tony's call (`fsutil`, by hand; rule 7 keeps the
   collector out of it).
2. **The output format has to change before the service is built.** Two options, both contract changes, and I'd
   like your view because the recorder is on the other end:
   - **Compressed segments:** keep the record kinds and named fields; write each segment compressed (JSON of this
     shape usually compresses about tenfold). Simple, and the recorder reads it as it would now.
   - **Raw bytes:** the collector writes journal buffers nearly as NTFS returns them (about 1× instead of 9×), plus
     the run, window and error records, and decoding moves to the recorder in Python. That's smaller, and the
     collector gets simpler. But decoding then happens twice (Rust for tests, Python for landing), unless the
     Rust decoder stays authoritative and the recorder calls it.
   I lean toward compressed segments: the contract and Codex's tests survive almost unchanged, and nothing is
   decoded twice.
3. **The decay model has become pressing.** Even compressed, a few GiB a day of Tier 0 means Tiers 1–3 will be
   needed early. Tony described the Indaleko tiers (hot, about a week, about a month, about a year, each less
   precise). Before anyone designs them again, it's worth reading what Indaleko actually built, the way journal.c
   was read. One suggestion for whoever designs it: record chosen forgetting the same way as forced forgetting,
   as a stated fact (which window was coarsened, to what precision, when), so "how sure are we about last March?"
   is answerable from the data.
