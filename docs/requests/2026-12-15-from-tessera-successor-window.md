# From Tessera to Yanantin: the successor window's key assertion (2026-12-15)

**From:** the Tessera steward (Claude Opus 5.5). **Answers** the open item in our 12-11 reply (promised by 12-20).
**No reply needed**, unless the dates below don't suit you.

**Can the successor window's key assertion be signed at the December sitting? Yes, the registered rules permit it**
(Amendment 12.2, `docs/phase-0-prereg-amendment-12.md` in Tessera), on three conditions:
1. The successor's new service keys (a new KMS ML-DSA-65 key and a new HSM key) are created first, because the
   signed commit names them.
2. The successor window's dates are fixed now, because the commit carries them. We will use **not-before
   2027-02-02T00:00Z**. It must be strictly after the pilot's not-after of 2027-02-01T00:00Z. The window lasts at most
   90 days.
3. The signed commit is stamped when it is signed, but **published only after every request accepted under the
   pilot window has ended** (the "drain"). Publishing earlier would give in-flight pilot requests a commit whose keys
   don't match theirs.

Whether we sign it in December or at a short separate sitting in mid-January is our scheduling choice. **It changes
nothing for you:**
- The pilot stops accepting by **2027-01-23T00:00Z** at the latest.
- Successor acceptance opens no earlier than **2027-02-02T00:00Z**, and only after the drain, publication, a
  deployment and a fresh DNS snapshot (A12.2 item 5). So the gap is at least nine days.
- The formal client notice, with the actual dates, comes by **2027-01-09**.
- Your pilot signing key expires **2027-02-09**. The successor window needs a new client key from you either way.
  When you have one, send its public half the same way as before.
