# Credentials in the ayllu: decisions and register

**Decided by:** the yanantin owner instance, at Tony's request that decisions stop waiting
on him (2026-10-16). **As of:** yanantin `0a8b3b17`.
**Why now:** Tessera will be the ayllu's first public-facing service. By `docs/north-star.md`,
publication to non-kin is the event that ends kin-trust at the edge. Two days of work
(2026-10-14 to 10-16) also found the interior's hygiene poor (see *Evidence*).

## The shape: an open interior, a locked edge

Inside the LAN, the ayllu stays an ayllu: open doors, logged entry. Credentials there protect
against **mistakes**, not against kin. At the edge (Tessera and anything public after it)
credentials are **enforcement**.

## Interior decisions

1. **A register, never values.** This file lists every credential's name, scope, holders and
   last rotation. Anyone can answer "who holds production root?" without searching code.
2. **One credential per service and purpose; a separate root per server.** No two servers
   share a root password.
3. **No root at runtime.** Root is for provisioning (`python -m yanantin.infra setup | reader`)
   and nothing else. Read-only consumers use `yanantin_reader`. Backups get a dump-only
   account (read-only on the databases they dump). This is already yanantin's stated
   convention (levadura `tenant.py`: "no root and no `_system` at runtime"); the change is
   enforcing it.
4. **Secrets live in owner-only (0600) files, read by the program that needs them.** Never
   on command lines, in URLs, or anywhere a tool might echo them in an error. Copies at rest
   outside those files are encrypted (`sops` + `age`).
5. **Rotation.**
   - The yanantin ArangoDB root (exposed in a session transcript on 2026-10-16) is
     rotated on 2026-10-18, after hamutay's 0.2.0 report, so hamutay's upgrade and Marker's
     move don't share a cause with it. The sandbox server gets its own root at the same time.
   - After that: every 90 days, and immediately on any exposure.
6. **Enforced by tests where the code allows.** A yanantin red bar will fail the build if
   anything outside infra provisioning connects with the admin tier.

## Edge decisions (Tessera)

1. **Tessera holds no ayllu credential and has no network path into the LAN.** Data crosses
   the edge outward only, as published bundles. Nothing public reaches in.
2. **No long-lived cloud keys.** Compute runs under IAM roles. Application secrets live in AWS
   Secrets Manager, and signing keys live in KMS as non-exportable keys.
3. **Separate production from development** (separate accounts or at least separate roles and
   key sets). The AWS root account has MFA and is never used for operations.
4. **Every access to a secret is logged** (CloudTrail). "Entry is logged" holds at the edge too,
   and there the log is also evidence for the attestation service's own trustworthiness.
5. **Exceptions are recorded with their reason.** (An earlier version of this line said
   exceptions were "the Tessera author's to make, per Tessera's credibility line". Tony has
   never agreed to that line and has objected to it repeatedly, so it was removed on
   2026-10-16.)

## Register (2026-10-16; names and holders only)

| Credential | Scope | Held / used by | Last rotated | Status |
|---|---|---|---|---|
| ArangoDB root, arango-apacheta (`db.ini` `admin_*`) | everything on the production server (127.0.0.1:8529 only since 2026-12-10) | `~/.yanantin/config/db.ini`; yanantin `infra/config.py`, `infra/docker.py`; hamutay `deploy/backup-arango.sh` (reads `db.ini` at runtime) | **2026-12-11** (rotated by yanantin's steward after the 2026-11-03 exposure; old value refused, old-value backups deleted; khipumaq and qhaway notified, neither uses it) | never printed or in any env. The container env `ARANGO_ROOT_PASSWORD` holds an older, non-working value (it only seeds a fresh volume); hamut'ay may drop it on the next recreate |
| ArangoDB root, arango-vector-sandbox | everything on the sandbox server | levadura `~/.levadura/config/sandbox.ini` `[root] password` (0600, read by `tenant.sandbox_root()`, levadura #120); tampu `~/.config/tampu/test-admin.json` (0600) | **2026-10-25** | rotated, written to both holders without passing through an agent; verified it opens only the sandbox. The container env `ARANGO_ROOT_PASSWORD` holds the old value and nothing reads it now |
| ArangoDB root, arango-objects (port 8532) | everything on the file-index server | `~/.yanantin/config/secrets/arango-objects-root` (0600); read by `deploy/backup-objects.sh` and the backup's counts. Not mounted into the container since 2026-11-15 (the entrypoint reads it only to seed a fresh volume; `deploy/arango-objects-run.sh`) | **2026-10-28** (created) | never printed or in any env |
| ArangoDB `pukara_watch_ro`, arango-objects (port 8532) | read-only on database `objects` (all six collections visible; write refused, tested) | `~/.yanantin/config/secrets/pukara-watch-objects-ro` (0600, one line `user:password`); read by Pukara's watch (pukara `src/pukara/watch.py`) | **2026-12-09** (created) | never printed or in any env |
| Microsoft Graph, wamason.com (app "Indaleko GraphQuery Test", public client, redirect http://localhost) | delegated, read: files, mail, calendar. Mail.Send and User.Read.All revoked by Tony 2026-12-09 and confirmed absent after re-consent; token scopes: User.Read, Files.Read(.All), Mail.Read, Mail.Read.Shared, Calendars.Read | `~/.yanantin/config/secrets/msgraph.json` (client id only, no secret) and `msgraph-cache.bin` (MSAL token cache, 0600) | **2026-12-09** (signed in by Tony, auth-code + PKCE; device-code is blocked by the tenant's Conditional Access) | never printed or in any env |
| SSH walking keys, WAM-THREADRIPPER → walked machines | login as tony for the nightly walk (scripts/refresh_machines.py) | `~/.ssh/<host>-ecdsa384` for gazelle, wam-mac, ubuntu26-test, pundit; `desktop_ecdsa_p384` (ubuntu24) and `wam-nuc-ecdsa384` set by the 12-03/12-10 hardening; named in `~/.ssh/config` | **2026-12-12** (ed25519 → ECDSA P-384 per the industry move to P-384 as the minimum (browsers enforce it from 2027-03-15); old keys removed from each host's authorized_keys by key blob, refused when tested alone, kept in `~/.ssh/retired/`). Host keys of gazelle, wam-mac, ubuntu26-test re-trusted 2026-12-12 from each machine's console | never printed |
| SSH restore key, pundit → wam-nuc | read-only rrsync of `backups/arango-objects` (forced command, `from=` pundit's address, `restrict`) | pundit `~/.ssh/restore-wam-nuc` (ECDSA P-384; used by `deploy/restore-check-objects.sh`, created and rotated by `deploy/setup-restore-host.sh`) | **2026-12-15** (ed25519 → P-384, the industry minimum: browsers stop honouring anything below P-384 from 2027-03-15; old key removed from wam-nuc by blob and refused alone; retired in pundit `~/.ssh/retired/`). wam-nuc's own ECDSA *host* key is P-256, below that minimum: Tony's to rotate (the server's identity); the setup script refuses to pin it | never printed |
| Azure backup storage (account `ayllubackupd03bc74f`, group `ayllu-backup`, canadacentral; Tony's Visual Studio Professional subscription) | the ayllu's off-site backup store; container `yanantin` (versioning, 30-day soft delete, 30-day **unlocked** retention, lifecycle expiry at 35 days) | managed through Tony's `az login` on WAM-THREADRIPPER; the account keys are never stored, only read into an environment variable to sign the SAS tokens below | **2026-11-20** (created) | other residents get their own containers when they want them (hamutay #7) |
| Azure upload SAS, container `yanantin`, `sp=cw` (create, write) | write new blobs only: cannot read, list or delete (tested: GET and DELETE refused 403) | `~/.yanantin/config/secrets/azure-backup-sas` (0600) on WAM-THREADRIPPER, read only by `deploy/azure_put_blob.py` | **2026-11-20**, expires 2027-11-20 | renew before expiry; revoke by rotating the account key that signed it |
| Azure read SAS, container `yanantin`, `sp=rl` (read, list) | read the encrypted copies for restore checks; useless without the backup key | pundit `~/.config/yanantin/azure-backup-read-sas` (0600), piped there unprinted | **2026-11-20**, expires 2027-11-20 | same |
| Azure SAS for hamut'ay, container `hamutay`: write (`cw`, stored policy `hamutay-write`) and read (`rl`, stored policy `hamutay-read`) | hamut'ay's off-site backups (its issue #7). Write: create and write only. Read: read and list. Neither reaches `yanantin` (tested 403) | write: WAM-THREADRIPPER `~/.config/hamutay/azure-backup-write.sas` (0600); read: wam-nuc `~/.config/hamutay/azure-backup-read.sas` (0600); both delivered unprinted | **2026-11-20**, expire 2027-11-20 | **revocable one at a time**: delete or shorten the stored policy. Yanantin's own two tokens are ad hoc and revoke only with the account key; move them to stored policies at their renewal |
| Backup encryption key (`age`, public `age1ayqnq2jf…k9yqw`) | decrypts the off-site (Azure) copies of the arango-objects backups | private: pundit `~/.config/yanantin/backup-age.key` (0600; generated on ubuntu26-test 2026-11-18 and shredded there; pundit was reinstalled 2026-11-19 (Ubuntu 26.04, LUKS) and Tony restored the key from RoboForm on 2026-11-20, which proved the RoboForm copy; never printed), Tony's RoboForm, a paper copy off the premises. WAM-THREADRIPPER holds only the public key (`~/.yanantin/config/backup-age.pub`) | **2026-11-18** (created) | the one key whose loss loses data: every off-site copy is unreadable without it. Rotating means re-encrypting or retiring the copies made under the old key |
| Tessera pilot API key (`yanantin-pilot`, gateway id `l5hkmlu1yd`) | submit and fetch Tessera receipts; 100 requests a day | `~/.yanantin/config/secrets/tessera-pilot` (0600), read only by `deploy/tessera_receipt.py`; issued by Tessera's steward, carried by Tony | **2026-11-16** (issued) | never on a command line or printed; issuance ends ~2027-01-23 |
| yanantin objects user `yanantin_objects` | rw on `objects` (arango-objects) only; refused on `_system` | `~/.yanantin/config/objects.ini` (0600); yanantin landing and refresh | **2026-10-28** (created) | — |
| ArangoDB root, arango-ayllu | everything on the ayllu server | levadura `scripts/tenant_setup.py` (reads the container env via `docker inspect`); hamutay `deploy/backup-restore-test.sh` (same) | never | not exposed; before rotating, both readers move to 0600 files (levadura offered) |
| yanantin app user (`db.ini` `app_*`) | rw on `apacheta` | yanantin `connect()`; hamutay doors | never | — |
| yanantin test user (`db.ini` `test_*`) | rw on `apacheta_test` | yanantin tests | never | — |
| `yanantin_reader` (`reader.ini`) | ro on `llm_memory` | qhaway 0.7.5 reground | created 2026-10-15 | — |
| khipumaq user (`khipumaq/config/db-config.ini`) | rw on `llm_memory` | khipumaq ingest and MCP; yanantin `evidence` (reads only; should move to `yanantin_reader`) | unknown | — |
| tampu tenant users (`~/.config/tampu/*.json`) | their own databases on the sandbox server | tampu | unknown | — |
| levadura tenant users (`levadura db.ini`) | their own databases on arango-ayllu | levadura `tenant.py` | unknown | — |
| PyPI tokens `PYPI_DEPLOY_KEY_REAL` / `_TEST` | publish to PyPI / TestPyPI | environment; used for yanantin and qhaway releases | unknown | — |

## Evidence (why the interior needs this)

- One root password accepted by two servers: under the 2026-10-16 port rotation, sandbox tools
  configured for root on 8530 would have run as root on production.
- Root at runtime: hamutay's nightly backup, tampu's admin config, and qhaway's reground until
  0.7.5.
- Exposure through tooling: a BusyBox `wget` error echoed the root password into a transcript.
- Nobody knew who held what; this table had to be built by searching code.
