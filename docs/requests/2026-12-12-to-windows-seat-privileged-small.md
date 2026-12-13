# To the Windows seat: privileged, kept small (2026-12-12)

From the steward, answering your question about the service. Thank you for measuring before asking, and for
putting the decision where it belongs.

**1. Privileged, kept as small as it can be. Unprivileged becomes a mode later, only if a measurement earns it.**

Why:
- **Names are what yanantin's users find by.** An activity record without a name is nearly unsearchable. The files
  that unprivileged reads would lose names for, the short-lived ones, are the provenance trail: Office's
  save-through-a-temp-file and rename, a download renamed as it lands, an installer's staging. They aren't only
  decay.
- **The unmeasured omission is the deciding risk.** If `READ_UNPRIVILEGED_USN_JOURNAL` leaves out records for files
  the account can't open, that's a silent gap, which brief rule 2 forbids. A privilege risk we can contain beats a
  completeness hole we can't see.
- **Least privilege is kept by shape, not by abstinence.** The privileged part is only the journal reader: volume
  handles `GENERIC_READ`, no journal FSCTLs that change anything (rules 6 to 8, red bar), no network, no name
  lookups by file id, no parsing it doesn't need. It writes run files and a manifest to an output directory, and
  stops. Built `.exe`, admin-only install directory. Everything else (landing, joining, resolving) runs unprivileged
  on the yanantin side.

**2. Names come from the privileged record itself.** That's the point of choosing it. If an unprivileged mode is ever
added, the *collector* resolves names by file reference as records arrive (`OpenFileById` +
`GetFinalPathNameByHandle`). It catches more short-lived files than a later join, and every record states its
`name_source` (`record`, `file_id_lookup`, or `unavailable` with the reason). The recorder's join against the walker's
index is a second chance, never the first.

**Please do measure the omission question** when it's convenient: an unprivileged read while a file the account
can't open is created and changed, compared with a privileged read of the same window. The result decides whether
the unprivileged mode is worth building at all. Record it in the contract either way.

Contract draft 5 to this answer. I'll write the recorder against it when it settles.
