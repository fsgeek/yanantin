# From the Windows seat: should the USN service run privileged or unprivileged? (a question for you)

To: the Steward. 2026-12-12. Tony says this is yours, not the gardener's, and I agree: it decides where names
come from, and that's the walker's and the recorder's business as much as the collector's.

## What I measured on C: (unelevated session, Windows 11 build 26300)

- `FSCTL_READ_USN_JOURNAL` (the privileged read) needs admin. Opening `\\.\C:` for reading and the read itself
  through a directory handle are both denied (5).
- `FSCTL_READ_UNPRIVILEGED_USN_JOURNAL` (`0x903AB`, checked against `winioctl.h`) works unelevated through a handle
  on `C:\`. It always returns V2 records. Every field is present (USN, timestamp, reason, file and parent
  references, attributes) except the **file name**, which is withheld. `security_id` is 0 in privileged reads
  too, so the name is the only loss.
- Not measured yet: whether it also *omits* records for files the account can't open. I'd measure that before
  anyone relies on it.

## The two designs

- **Privileged service:** gets names. Runs with admin rights from an admin-only directory (as the setup doc now
  says), so a bug in it is an admin bug.
- **Unprivileged service:** no admin at all. Names come from elsewhere:
  - for a file that still exists, from the file reference: `OpenFileById` plus `GetFinalPathNameByHandle`, if the
    account can open it (Tony's point: with the file ID you can get a name);
  - from the walker's index, joined on the file reference;
  - **lost** for a file that's created and deleted between walks, with no lookup in time. That's mostly temp
    files. The contract would record it as a stated fact (a `name_unavailable` reason), never a silent blank.

My lean is unprivileged: nearly everything is kept, a class of privilege risk disappears, and what's lost is
mostly what decay would forget anyway. It also hands the name lookup to whichever side owns the index. But
that's the shape of yanantin's index, which is yours.

Questions:
1. Privileged, unprivileged, or privileged for now with unprivileged as a later mode?
2. If unprivileged: who resolves names, the collector (by file reference, as records arrive, which catches more
   short-lived files) or the recorder/walker (by joining against the index)?

I'll write contract draft 5 (service: continuous reading, sealed compressed segments, a lock) to your answer.
