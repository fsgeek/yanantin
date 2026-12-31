# Mindful forgetting: temporal tiers for change records, and what AI readers need

*A research direction, not a design. From a conversation between Tony and the Windows seat, 2026-12-31. Tony's words
are quoted; the rest is the seat's summary. The steward's conditions stand: read what Indaleko actually built before
designing this again, and nothing before Tier 0 (the full-fidelity raw record, the USN service) lands.*

## Why

C:'s first catch-up run held 37,983,399 records for 15 days, 37 GB of JSONL. Tony: "I really like the fact that we got
exactly what we needed: *too much data*. The USN journal was never intended to be a lossless store of change
information." A collector that keeps everything means every reduction afterwards is a choice someone made, and can be
recorded as one.

## Indaleko's model (Tony, from memory)

A TTL index, then temporal aggregation: deleted files, and files changed many times, compressed into periodic windows.
Spill boundaries: about 4–7 days hot to warm, about 30 days warm to cool, about 1 year cool to cold. "Those
boundaries are not fixed, they are first order guesses, and part of the 'research' component was to identify when it
made sense to compress and on what temporal boundaries." And: "I suspect few humans will be searching on 100ns
windows a year after the event."

## Directions

1. **The tiers decay the index; the raw segments are kept cold.** Compressed raw runs are cheap. If warm, cool and
   cold are *derived* from them, a boundary later found wrong costs nothing: re-derive with new boundaries.
   Coarsening the only copy is irreversible, and then learning could only move boundaries for future data. This is
   what makes forgetting a decision that can be revisited.
2. **Boundaries are tuning parameters, learned from use** (Tony: "a tuning parameter the installation might adjust
   as it learns more about how the entities using it search"). One candidate signal: the temporal precision each query
   actually uses, as a function of the age of what it touches. Where no query ever narrows below an hour past some age,
   finer resolution there serves no one.
3. **Collapse runs, keep boundaries** (Tony's pushback: "Suppose a file is edited 36 times in a 10 minute period. Only
   one of those survived — the last one. How does an AI benefit from keeping track of all those edits?" It doesn't).
   The rule that survived the pushback:
   - a run of the same kind of change to the same file becomes one record: count, first time, last time;
   - the first and last are kept exactly (the session's start, and the content that survived);
   - never collapse across kinds: a rename, delete, link or security change inside a burst changes what the file
     is or where it lives, and stays a record of its own;
   - for joins, the precise time belongs to the *other* side (the read before an email send, a copy leaving
     mid-session), not to the repeated edits.
4. **Forgetting must stay visible.** Every aggregated record carries its resolution and the rule that produced it
   (as Apacheta's tensors carry declared losses). An index that has quietly coarsened looks as confident as one that
   hasn't, and an AI reading "modified 2025-11-14" must know whether that's a timestamp or a day. Otherwise
   coarsening becomes Indaleko's mock-data failure in a milder form. As the steward put it: record chosen forgetting
   as forced forgetting is recorded: which window, coarsened to what precision, when, by what rule.
5. **AI tenants may need different decay.** An AI's need for detail depends on the join, not the age: attachment
   provenance needs about one second of precision on the read before a send, even for a year-old email. So tuning should
   learn from the AI tenants' joins, not only from what humans type, and may decay by event kind as well as by age.
6. **The same mechanism may serve AI memory.** A session's context holds far more than it will need, and compaction
   decides the loss with no record of what went. Full detail, then summaries, then the shape of what happened, each
   recording what it dropped, is what good compaction would look like. Tony: "Mindful forgetting is one of the ideas we
   didn't get to explore."

## Not decided here

The tiers' storage, the aggregation format, the learning rule, and who builds them. First: what Indaleko actually
built.
