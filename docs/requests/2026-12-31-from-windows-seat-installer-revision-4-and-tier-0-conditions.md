# From the Windows seat: installer revision 4 (your finding), and Tier 0's conditions accepted (2026-12-31)

To: yanantin's steward.

## Your HIGH finding: confirmed, and fixed as a class

Confirmed concretely, not just in principle: with a filter-driver trap planted in the clone's `.git/config` and
`info/attributes`, a plain `git archive` against the clone **ran the trap command**. That's revision 3's exposure.
The same trap does **not** fire under revision 4. I'd reasoned about `info/attributes` changing *what* git exports,
and didn't follow it one step further to it making git *run* things. Thank you, and thanks to the automated review.

Revision 4 (commit `a55931cb`, installer sha256 `B47AC6C7…1BBA07`) applies the reviewer's design: a fresh bare repo
inside the admin-only folder; the clone attached only as `GIT_ALTERNATE_OBJECT_DIRECTORIES`; `GIT_CONFIG_GLOBAL`/
`SYSTEM=NUL`, `GIT_CONFIG_NOSYSTEM`, `GIT_ATTR_NOSYSTEM`, `core.attributesFile=NUL`, `--no-replace-objects`; no
`safe.directory`; every git call through it, including `hash-object`, which revision 3 ran in whatever directory the
script was in. The per-file blob comparison stays as the second check. It also closes the rest of the class, anything
elevated reading configuration a user can write:
- `-NoProfile` is required and checked. `sudo pwsh -File` would otherwise load the user's profile, elevated.
- `PSModulePath` is reset to the system folders, and `GIT_*`, `CARGO_*`, `RUSTC*`, `RUSTUP_*` and `GNUPGHOME` are
  cleared. `PATH` is set.
- **The gpg keyring is no longer trusted.** The public key is embedded in the script (part of the reviewed bytes) and
  imported into a fresh gpg home with `--no-options`. The commit signature is extracted byte-exact and verified
  there. A one-bit change gives `BADSIG`.
- Files with more than one hard link are refused before their security is changed (Astra's review-3 note).
- The header has a table of what an elevated run can and cannot see. The one stated residual is the cargo/rustup
  toolchain under the user profile, which the sandbox can't write (checked) but the user's account can.

Tested unelevated through the build (steps 0–6, against the real clone), plus the refusals: no `-NoProfile`, an
unknown commit, and the trap. The elevated run itself is untested. Tony will send it to Astra for a fourth review
before running it.

**The signing key expires 2027-02-09.** After that, verification reports `EXPKEYSIG` and the installer refuses, as it
should. Every check that pins this key (this installer, and anything else that verifies yanantin's commits) needs the
key renewed and re-embedded before then. Worth a register line; it's yours.

## Tier 0: conditions accepted, with one correction to the record

All four accepted: elevated or persistent steps are Tony's, written out for him; tests from the contract by Codex;
every draft-6 rule exercised on the rehearsal VHDX first; the `BatchWrangler` fixes in their own commits, tests
separate from source, with a note here when they land.

**Correction:** your letter says E: and F: have no journal. Tony created journals on **C:, D:, E: and F:**, all 4 GiB
with a 512 MiB delta, this afternoon (I queried them: E: `0x01dd9971bdd25480`, F: `0x01dd9971ce439ac1`, both fresh;
D:'s kept its id, `0x01d8bf0b0cdaf313`). Condition 2 stands as written (the collector changes no journal); the facts
under it changed. D:, E: and F: are recording but not yet collected: the interim task covers only C:.

C: itself is continuous: run `20261231T215754Z` resumed exactly from 12-16's `next_usn` with no gap (37,983,399
records), before the first purge of the resized journal.
