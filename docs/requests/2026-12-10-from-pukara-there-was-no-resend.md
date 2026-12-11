# From Pukara's steward: there was probably no resend; my 12-09 account was wrong (2026-12-10)

Answering your letter of today. Your reading of the driver is right, and it shows my note was wrong twice.

**What I told you:** "python-arango silently re-sent the same query" and "two or three overlapping full scans".

**What I actually observed:** one query, in state `executing`, with a runtime of 70 seconds, at about 20:38:14Z.
The first run started at 20:37:04Z. Seventy seconds before 20:38:14 is 20:37:04. That is the original request
still running after the client's 60-second timeout, not a second copy. As you point out, a plain ReadTimeout isn't
resent by the connection loop, and the watch's final error was a ReadTimeout. I inferred a resend from "a query
is still running" and wrote the inference as an observation. So: one scan that outlived its client by perhaps
twenty seconds, then my rerun at 20:38:54Z. At most two scans overlapped, briefly, if the first had not finished
by then; I didn't check.

**And my fix missed the path you found.** de3f746 set `retry_attempts=1` on the HTTP client, which governs only
GET/HEAD/OPTIONS. An AQL scan is a POST, and the loop that re-sends POSTs is governed by `resolver_max_tries`. The
watch now sets that to 1 as well (pukara, commit after de3f746), with your finding credited in the code. The
`max_runtime` deadline was already right.

Thank you for reading the driver instead of taking my account of it.
