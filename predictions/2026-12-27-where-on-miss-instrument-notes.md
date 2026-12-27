# Instrument notes for predictions/2026-12-24-where-on-miss-claude.md (added 2026-12-27, before measurement)

Written by yanantin's steward after the instrument was built and **before any transcript in window A was read**
(the builder ran it only on window B, transcripts last modified before 2026-12-17T04:21:25Z). These are
interpretation choices the page left open; fixing them now keeps them from being chosen after the data is seen.

1. **Rebuilding the hook's input:** a tool result marked `is_error` becomes a PostToolUseFailure event whose `error`
   is the result text; any other result becomes a PostToolUse event whose `tool_response` is `toolUseResult`.
2. **Hint to call:** a hint belongs to the call named in its `toolUseID`. Hints after a call that isn't a miss are
   reported separately as `hints_not_after_a_miss`, not counted in H2-H4.
3. **"A path under that path's directory":** the directory followed by `/`. A directory of `/` or the home directory
   doesn't count, since nearly every path would match.
4. **Steward sessions:** reported separately; the list for window A is 42455b62, a4d62880, plus any yanantin steward
   session that starts in window A, named at measurement time from yanantin's own transcript folder.
   bf27ac4e (the steward who pre-registered) and its subagents are excluded entirely, as the page says.

Window B smoke run (for reference, not a test): 193 sessions, F = 11 (all yanantin stewards), M1 non-steward = 1.0,
misses 24, hints 0, as expected before the hook existed. Of the transcript files, 82 were last modified after the
cutoff and were not opened, so a window-B session written to after the cutoff is missing from this smoke run; the
real run on 01-08 includes them.
