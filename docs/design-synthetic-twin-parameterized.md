# The synthetic twin is parameterized: shape from a calibration file, never from the data

*A research direction, not a design. From a conversation between Tony and the Windows seat, 2026-12-15. Tony's
words are quoted; the rest is the seat's summary, for the Steward and whoever builds a synthetic twin.*

## Why

- **Synthetic data can be shared; real data can't.** "Synthetic data can be shared with others - no PII. For
  Yanantin that is important. Someday we might get it to a point where we can run real benchmarks." File metadata
  is a diary even without contents: one night's USN run on C: was 433,641 records of names, paths and times.
- **Tony's corpus is one person's.** 28.5 million files, "a rather diverse collection", but he "wasn't permitted to
  run a user study." A benchmark calibrated from one person's collection would carry that person in its shape.
- **The synthetic twin already exists in principle:** the paired real/synthetic collectors of
  `docs/handoff-collector-recorder-architecture.md`, and rule 6 of `docs/handoff-windows-usn-collector.md` (mock
  data only in a separate twin with its own provider id, never on a production path).

## The approach: parameterize

"Parameterization is precisely the right approach. Even when we figure out our parameter model is wrong, it'll be
better than what we have right now."

1. **Generators read a calibration file; they contain no calibration.** Distributions (size, depth, fan-out, type
   mix, copies across custodians), name templates and an activity model are all parameters. Today the file is
   written by hand and deliberately resembles no one. For testing, shapes needn't fit anything ("we can use
   different shapes for testing").
2. **Twins emit the same contracts as the real collectors** (for USN: the same segments and manifest), with their
   own provider id. The recorder, find and everything downstream run unchanged on shareable data.
3. **A future user study supplies a calibration file, nothing more.** The study becomes a one-file change, not a
   prerequisite. The protocol can be written, and reviewed by an ethics board, before any data exists.

## The open research question (Tony)

"Imagine we ran a user study and gathered statistical information about the distribution and usage patterns.
Maybe even patterns in the *names*. Then the question is if we could generate data with the right *shape* but not
use anything about the actual data itself."

The seat's notes toward an answer, unverified and to be checked before anyone builds on them:
- **"Nothing" is impossible; a bound is provable.** Differential privacy gives the promise that the calibration
  barely changes whether or not any one participant took part. Count per **person**, not per file: someone with
  2 million files must weigh no more than someone with 2,000.
- **Prior art on shape without privacy:** *Impressions* (Agrawal et al., FAST '09) generated file-system images
  from distributions. The five-year Windows metadata study (Agrawal, Bolosky, Douceur, Lorch, FAST '07) measured
  such distributions. The seat's recollection is that neither modelled names or temporal activity, nor gave formal
  privacy guarantees.
- **Names, as templates:** `IMG_####.JPG`, `<word>_final_v#.docx`, `<date> <title>.pdf`, ` (1)` suffixes. A
  template counts only if enough *different* participants used it. It's filled from public vocabularies, so the
  pattern survives and no real name passes through.
- **Time is the hard part.** Journals are sequences (save bursts, syncs, builds, installs, idle). Start with a small
  set of activity types, and privately estimate how often each occurs and how they follow one another.
- **Coarsening is chosen forgetting.** Buckets below a threshold are dropped or merged before they reach a
  calibration file, and the rule, threshold and what was coarsened are recorded with it, as the collector records
  the journal's own forgetting.

## Not decided here

Who builds the generators, where they live, and the calibration file's format. This note keeps the direction from
living only in one conversation.
