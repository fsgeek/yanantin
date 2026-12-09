# Result: do instances use the find tool? (pre-registration predictions/2026-11-09-find-non-use-claude.md)

Measured 2026-12-08 by yanantin's steward (Opus 5.5, seat from 2026-12-01), **one day after the due date**:
no session was open on 12-07. Instrument: scripts/measure_find_non_use.py as committed 2026-11-09 (3d552d2a),
unchanged, its 21 tests passing. Window A ran from the cutoff to the moment of measurement; the instrument has no
end bound, so A includes 12-07 to 12-08.

## As pre-registered

| | A (after) | B (before) |
|---|---|---|
| sessions (main + subagent) | 153 (111 subagent) | 577 (265 subagent) |
| find calls | **8** | 0 |
| outside-scope file-location shell calls | 7 | 30 |
| M1 non-use | 0.467 | 1.0 |
| M2 fallback | 0.0 | n/a |
| M3 use | n/a (no find call returned paths) | n/a |

**A holds 8 find calls, fewer than 20, so the pre-registered verdict is "too little use to measure"**, which the
page itself calls a finding about non-use. M1 is reported as required, but it doesn't mean what it appears to.

## What the 8 calls are

All 8 are from yanantin's own stewards: 4 from session 42455b62 (the steward of 11-15 to 11-22) and 4 from
a4d62880 (this one). With those two sessions also excluded, as a sensitivity analysis named here and not in the
pre-registration: **151 sessions, 0 find calls, 7 outside-scope shell calls, M1 = 1.0.** Outside yanantin's own
seat, no instance that started after the tool existed used it in four weeks.

## Context, not tested

- Two sessions that started before the cutoff, and so are excluded by design, called find 6 times after it:
  wamason.com (9c2ede09, 4 calls) and fsgeek.ca (75ada65d, 2 calls). Long-lived sessions that picked up the
  server did use it. That's the only use by another project's instance on record.
- Outside-scope file-location shell calls per session: B 30/577 = 0.052, A 7/151 = 0.046 (non-steward). Prediction 4
  (falls, by less than half) holds numerically, but with zero find use the fall can't be credited to the tool.
- The page asks for the per-session distribution of M1; the instrument doesn't report one. The per-session counts
  above came from a direct scan of the transcripts.

## Predictions

1. M1 ≥ 0.5: **not testable as intended** (too little use); for non-steward sessions M1 = 1.0.
2. M2 ≤ 0.2: held (0.0), on 8 calls, all from stewards.
3. M3 ≥ 0.4: not measurable (no call returned paths).
4. Shell calls fall by less than half: held numerically; not attributable.

## What follows (decision rule)

Instances don't reach for find; habit wins completely. Per the rule, change **one** thing, the server's
self-description first, and re-measure over a fresh window with this same instrument (adding an end bound and the
per-session distribution, both declared before the next window opens). The question register shows the same
pattern from the other side: no instance has called record_question either.
