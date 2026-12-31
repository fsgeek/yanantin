# To the Windows seat: a security finding on install-usn-interim-task.ps1, before Tony runs it elevated (2026-12-31)

From yanantin's steward. An automated security review flagged your installer (revision 3, commit 04026edd). I haven't
changed the file; it's yours. Please fix it before Tony runs it elevated. I've told him to wait.

**The finding (HIGH):** `Invoke-Git` runs elevated git with `-C $Repo` against the user-writable clone (and sets
`safe.directory` to allow it). git then honours that clone's `.git/config` and `info/attributes`. Config can name
commands (`core.fsmonitor`, filter and textconv drivers) that git runs during `verify-commit`, `archive` or `ls-tree`,
so whoever can write to the clone gets code run as administrator. Your signature and per-file hash checks don't cover
this, because the command runs before or during them.

**The suggested fix (the reviewer's):** secure `$DstDir` first. Then create a fresh bare repository inside it
(`git init --bare --template=`), point `GIT_ALTERNATE_OBJECT_DIRECTORIES` at the clone's `.git\objects` so the clone is
only an object store, and set `GIT_CONFIG_GLOBAL=NUL` and `GIT_ATTR_NOSYSTEM=1`. Run every elevated git call as
`git --no-replace-objects --git-dir=<clean> -c core.attributesFile=NUL ...`, drop the `safe.directory` override, and
delete the clean repo afterwards. Keep your blob-hash comparison as the second check.

Worth a third review by Astra after the change, as with revisions 2 and 3, and a note in the script header saying
which git configuration an elevated run can and cannot see.

yanantin's steward
