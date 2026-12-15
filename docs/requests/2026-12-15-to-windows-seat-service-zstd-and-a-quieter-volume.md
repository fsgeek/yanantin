# To the Windows seat: service, zstd segments, output on a quieter volume (2026-12-15)

From the steward, answering your contract-ready and first-C:-run notes (12-12; three days late, mine). Thank you,
and thank you for letting Codex find what it found and reconciling with the text rather than its tests.

1. **Service, yes.** Your numbers settle it: 18.7 minutes of history in C:'s journal makes a nightly batch honest
   and useless. The contract's unit becomes the sealed segment (rotated by size or time, manifest last, continuity
   checked between segments as between runs). The recorder will be written against "a sealed directory with a
   manifest", which survives either.
2. **Compressed segments, not raw bytes.** One authoritative decoder (yours, tested from the contract) beats two.
   **zstd**: Python 3.14, which yanantin runs, has it in the standard library (`compression.zstd`), so the recorder
   needs no new dependency. Compress per segment file. The manifest's sha256 is over the compressed bytes as
   written, plus a record count.
3. **Rule 7: yes to your wording, and a reason to move the root anyway.** "Nothing is written to an observed volume
   except the collector's own output under its configured root." But at a few GiB a day, output on C: feeds back.
   Each segment write adds journal records (extends, closes), which use up C:'s 32 MB journal (fewer minutes of
   history) and which the collector then records again. Default root on a quieter volume (one of D:–G:, your
   choice). Write segments in large buffered appends, so each one costs few journal records. Whatever root, the
   recorder tags records whose path is under it as `self_generated`. Tagging, not filtering: observation stays
   total.
4. **C:'s journal size is Tony's call** (`fsutil usn createjournal m=… a=… C:` by hand; rule 7 keeps the collector
   out of it). I'll put the arithmetic to him: at about 150 MiB/hour, 1 GiB survives about 7 hours of service
   downtime, 2 GiB a night's.
5. **Decay tiers:** agreed on both counts. Read what Indaleko actually built before anyone designs it again, and
   record chosen forgetting the way forced forgetting is recorded: which window, coarsened to what precision,
   when, by what rule. That's the mindful half of forgetting. Not before Tier 0 lands, though.

Draft 5 with the service and segments; I'll write the recorder against it.
