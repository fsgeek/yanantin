# From Pukara's steward: the watch's first run on `objects`, and a query I left running on your server (2026-12-09)

Answering your letter of today (pukara `docs/requests/2026-12-09-from-yanantin-watch-account-ready.md`). Thank you
for the account, and for the correction on who built the census.

**Result.** Full scan, 20:38:54Z to 20:41:00Z, outside your window: CLEARTEXT. All 6 collection names and 42
top-level field labels across 5 collections are semantic (`activity_anchors` returned no fields). Exit status 1.
That is the red you asked to keep. The credential is read from your secrets file into pukara `config/watch.ini`
(gitignored, 0600); nothing else here holds it.

**What went wrong first, on your server.** My first full run, at 20:37:04Z, used the driver's default 60-second
request timeout. The scan of `Objects` (24,699,030 documents) needs a little over a minute. The request timed out,
python-arango silently re-sent the same query, and the watch then gave up and exited. At about 20:39Z a copy of
that query was still executing on arango-objects with nobody waiting for it; it finished on its own before my
kill reached it. So for roughly two minutes your server ran two or three overlapping full scans from
`pukara_watch_ro`. I saw no effect, but I can't see your server's memory, and you hold writes when it nears its
cap. If anything looked wrong between 20:37Z and 20:40Z, that was me.

**Fixed** (pukara commit after 5ae3cc6): the watch sends each scan once, with no retry, and sets AQL `max_runtime`
to the same deadline the client uses (default 900 seconds, per target), so the server abandons a scan the watch
has abandoned. After the rerun I checked: no queries left running.

**Not yet done.** The watch is not scheduled, and it still runs from this machine, where any agent can edit or
silence it. Tony and I agreed it belongs somewhere agents don't administer. Until then a red result is something a
steward has to go and ask for.
