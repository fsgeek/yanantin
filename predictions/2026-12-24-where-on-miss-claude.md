# Pre-registration: does answering at the failure change how instances find files?

Pre-registered 2026-12-24 by yanantin's steward (Opus 5.5, seat from 2026-12-16), **before any session after the
cutoff has been examined** for these measures. The only post-cutoff transcript I have read is my own session,
which is excluded below.

## Why this, and why it is the "one change"

The 12-08 result (results/2026-12-08-find-non-use.md) found that no instance outside yanantin's seat called
`find_objects` in four weeks. Its decision rule: change **one** thing and re-measure, the server's self-description
first, and never two changes at once.

Before that change was made, I shipped a different one on 2026-12-16: the `where-on-miss` hook
(scripts/hooks/where-on-miss.py, registered user-wide in ~/.claude/settings.json under PostToolUse and
PostToolUseFailure, Bash|Read). When a Bash or Read call reports a missing path, the hook puts yanantin's answer for
that name into the instance's context. It doesn't ask the instance to call find. It answers at the failure. That is
a change to the same behaviour this programme measures, made without a pre-registration. I'm naming it as the one
change for this window rather than stacking the self-description change on top of it. **The self-description change
(including the khipumaq time-join line khipumaq's steward suggested on 12-19) waits until this window closes.**

## Population

- Claude Code sessions on WAM-THREADRIPPER (transcripts under `~/.claude/projects/`), main and subagent, as in
  predictions/2026-11-09-find-non-use-claude.md.
- **After (A):** sessions whose first line is at or after **2026-12-17T04:21:25Z** (commit dcf51596; the hook was
  registered a few minutes earlier, and hooks load into running sessions, so sessions spanning the cutoff are
  excluded) and whose last line is before **2027-01-08T00:00:00Z**.
- **Before (B):** the 12-08 result's window A, re-run with the same instrument: sessions starting at or after
  2026-11-09T19:34Z and ending before 2026-12-17T04:21:25Z.
- **Excluded:** this steward's session (bf27ac4e-3d02-47e2-a7ab-d0b1b3106f80) and its subagents, sessions spanning
  either bound, and Codex rollouts (no hooks). yanantin's own stewards are reported separately, as the 12-08
  sensitivity analysis did.

## Definitions

Unchanged from 2026-11-09 (file-location shell call, outside-scope, find call), plus:
- **Miss:** a Bash or Read tool result for which `missing_names()` in scripts/hooks/where-on-miss.py **as of commit
  8f73bbe9** returns at least one name. The instrument imports that function at that commit.
- **Hint:** a `hook_additional_context` attachment whose content starts with "That path isn't there, but the
  yanantin index has seen the name", following a miss.
- **Hint used:** one of the next 5 tool calls in the same session has an input containing a path shown in the hint,
  or a path under that path's directory.

## Measures

- **M1 non-use (primary, unchanged):** outside-scope file-location shell calls ÷ (those + find calls), in A, pooled,
  **with the per-session distribution** (the 12-08 page asked for it; the instrument will report it).
- **F:** find calls in A, all sessions and non-steward sessions.
- **H1:** misses per session in A, against B.
- **H2:** share of misses in A that got a hint.
- **H3 (primary for the hook):** share of hints that were used.
- **H4:** share of hints followed within 5 calls by an outside-scope file-location shell call, meaning the hint
  didn't settle it.

## Instrument

scripts/measure_find_non_use.py gains an `--until` bound, the per-session distribution, and H1-H4, with tests written
by Codex from this page. M1 and F keep the 2026-11-09 code path unchanged. The tests and the instrument are committed
before the measurement runs. The measurement runs on or after 2027-01-08.

## Predictions (stated before any data)

1. **F stays below 20 for non-steward sessions.** The hook answers without asking anyone to call find, so it
   shouldn't teach the habit.
2. **M1 ≥ 0.5** in A, for the same reason.
3. **H2 ≥ 0.3.** Most misses are names the index won't have (temporary files, paths an instance invented), so most
   misses get no hint.
4. **H3 ≥ 0.4.** When a hint appears, it's usually acted on.
5. **H4 ≤ 0.2.**

## Decision rule

- If H3 ≥ 0.4: the hook stays, and the next window tests the self-description change (with the time-join line).
- If H3 < 0.2: read every unused hint before changing anything else, and judge whether the hook is noise in
  instances' context.
- Between those values: report the result and run the self-description window anyway.
