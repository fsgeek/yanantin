# Install the interim daily USN collection for C: (until the draft-6 service exists).
#
#   sudo pwsh -File deploy\windows\install-usn-interim-task.ps1 -Commit <full commit id> [-ReplaceTask]
#
# Revision 2, 2026-12-31, by the Windows seat, after a review by GPT-6.3 (Astra) found that revision 1 promoted a
# binary that CodexSandboxUsers could modify, and left the output tree owned by the user (an owner can always
# rewrite its DACL). Read this file immediately before running it elevated: it lives in a tree your account can
# edit, so your reading it is what makes it trusted.
#
# What it does, failing closed at each step:
#   1. Verifies that -Commit is signed by yanantin's key (pinned fingerprint below), using the admin-only git and
#      Gpg4win binaries.
#   2. Exports that commit's collectors/usn from git's object store (content-addressed, the tree the signature
#      covers) into a new admin-only build folder, and builds it there with --locked. The clone's own files and its
#      target/ folder are never used.
#   3. Installs the build into C:\Program Files\yanantin\, owned by Administrators with an exact ACL (Users may only
#      read and run), and appends commit + sha256 to install-log.txt there.
#   4. Secures C:\yanantin-runs: refuses if anything in it is a reparse point; sets owner Administrators on every
#      object; root gets an exact, protected ACL (Administrators, SYSTEM: full; TonyMason: read; nobody else);
#      every child is reset to inherit only. Existing runs are kept, so continuity holds.
#   5. Verifies owner and ACL of the binary and every object under C:\yanantin-runs, and stops if anything differs.
#   6. Only then registers the daily 03:00 task as SYSTEM. If a task with this name exists, it stops unless
#      -ReplaceTask is given.
#
# Residual trust (stated, not hidden): the build uses the Rust toolchain and crate cache under %USERPROFILE%
# (~\.rustup, ~\.cargo), and the signature check uses your gpg keyring. CodexSandboxUsers can't write those (checked
# 2026-12-31), but anything running as TonyMason can, including Claude Code sessions. Git object ids are SHA-1. A
# signed release built elsewhere would remove these links; it's planned for the service.
#
# Removal / partial-failure recovery (each step is idempotent; rerunning after fixing a failure is safe):
#   Unregister-ScheduledTask -TaskName 'yanantin-usn-C' -Confirm:$false
#   Remove-Item -Recurse 'C:\Program Files\yanantin'
#   The output tree's new owner and ACL are left in place deliberately (they only remove write access). To return
#   it to your ownership: icacls C:\yanantin-runs /setowner TonyMason /T ; icacls C:\yanantin-runs /reset /T
param(
    [Parameter(Mandatory)] [ValidatePattern('^[0-9a-f]{40}$')] [string] $Commit,
    [switch] $ReplaceTask
)
$ErrorActionPreference = 'Stop'

$SignerFpr = '1E416B1FB63AF88179EE0F38D0CAB9659C950893'   # Yanantin AI (Claude Opus); primary key
$Git       = 'C:\Program Files\Git\cmd\git.exe'
$Gpg       = 'C:\Program Files\GnuPG\bin\gpg.exe'
$Tar       = "$env:SystemRoot\System32\tar.exe"
$Repo      = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$DstDir    = 'C:\Program Files\yanantin'
$BuildRoot = Join-Path $DstDir 'build'
$Dst       = Join-Path $DstDir 'yanantin-usn.exe'
$Runs      = 'C:\yanantin-runs'
$Reader    = "$env:COMPUTERNAME\TonyMason"
$TaskName  = 'yanantin-usn-C'

$Admins = New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-544'
$System = New-Object Security.Principal.SecurityIdentifier 'S-1-5-18'
$Users  = New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-545'
$ReaderSid = (New-Object Security.Principal.NTAccount $Reader).Translate([Security.Principal.SecurityIdentifier])

function Fail($msg) { throw "install-usn-interim-task: $msg" }

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Fail 'run elevated (sudo pwsh -File ...)'
}
foreach ($p in $Git, $Gpg, $Tar) { if (-not (Test-Path $p)) { Fail "missing $p" } }

# Refuse before changing anything (revision 3: this check used to come after the mutations).
if ((Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) -and -not $ReplaceTask) {
    Fail "task $TaskName exists; rerun with -ReplaceTask to replace it"
}

# Every git call: no replacement objects (they could substitute another commit or tree for the signed one), and
# this one repo marked safe despite being owned by the unelevated user.
$env:GIT_NO_REPLACE_OBJECTS = '1'
function Invoke-Git { & $Git --no-replace-objects -C $Repo -c "safe.directory=$($Repo -replace '\\','/')" @args }

function Test-Reparse($path) { (Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint }

# Access-mask bits that let a holder change a file or directory, or its security: FILE_WRITE_DATA/ADD_FILE 0x2,
# FILE_APPEND_DATA/ADD_SUBDIRECTORY 0x4, FILE_WRITE_EA 0x10, FILE_DELETE_CHILD 0x40, FILE_WRITE_ATTRIBUTES 0x100,
# DELETE 0x10000, WRITE_DAC 0x40000, WRITE_OWNER 0x80000, GENERIC_ALL 0x10000000, GENERIC_WRITE 0x40000000.
$WriteMask = 0x500D0156

# An exact, protected ACL: inheritance from above removed; only the given (identity, rights) pairs; owner Administrators.
function Set-ExactAcl($path, $rules) {
    $isDir = (Get-Item -LiteralPath $path -Force).PSIsContainer
    $acl = if ($isDir) { New-Object Security.AccessControl.DirectorySecurity } else { New-Object Security.AccessControl.FileSecurity }
    $acl.SetAccessRuleProtection($true, $false)
    $acl.SetOwner($Admins)
    $inh = if ($isDir) { 'ContainerInherit,ObjectInherit' } else { 'None' }
    foreach ($r in $rules) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($r[0], $r[1], $inh, 'None', 'Allow')))
    }
    Set-Acl -LiteralPath $path -AclObject $acl
}

# A problem string if the owner isn't Administrators/SYSTEM, or any allow entry for anyone else carries a write
# bit, judged on the numeric access mask, never on how the rights happen to be spelled.
function Get-AclProblem($path) {
    $acl = Get-Acl -LiteralPath $path
    $owner = $acl.GetOwner([Security.Principal.SecurityIdentifier])
    if ($owner -ne $Admins -and $owner -ne $System) { return "owner is $owner" }
    foreach ($a in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        if ($a.AccessControlType -ne [Security.AccessControl.AccessControlType]::Allow) { continue }
        if ($a.IdentityReference -eq $Admins -or $a.IdentityReference -eq $System) { continue }
        $mask = [int64]([int]$a.FileSystemRights) -band 0xFFFFFFFFL   # 0xFFFFFFFF alone is -1 in PowerShell
        if ($mask -band $WriteMask) { return ("{0} has mask 0x{1:X8}" -f $a.IdentityReference, $mask) }
    }
    return $null
}

# 1. The commit is signed by yanantin's key: exit status 0, GOODSIG and VALIDSIG with the pinned primary
#    fingerprint, and none of the failure statuses.
$status = @(Invoke-Git -c "gpg.program=$($Gpg -replace '\\','/')" verify-commit --raw $Commit 2>&1 | ForEach-Object { "$_" })
$verifyExit = $LASTEXITCODE
if ($verifyExit -ne 0) { Fail "verify-commit exited $verifyExit for $Commit" }
$failures = $status | Where-Object { $_ -match '^\[GNUPG:\] (BADSIG|ERRSIG|EXPSIG|EXPKEYSIG|REVKEYSIG|NO_PUBKEY) ' }
if ($failures) { Fail ("signature failure statuses: " + ($failures -join '; ')) }
if (-not ($status | Where-Object { $_ -match '^\[GNUPG:\] GOODSIG ' })) { Fail "no GOODSIG for $Commit" }
$valid = @($status | Where-Object { $_ -match '^\[GNUPG:\] VALIDSIG ' })
if ($valid.Count -ne 1) { Fail "expected exactly one VALIDSIG, got $($valid.Count)" }
$primary = ($valid[0] -split ' ')[-1]
if ($primary -ne $SignerFpr) { Fail "commit $Commit is signed by $primary, not $SignerFpr" }
"1. signature: $Commit signed by $SignerFpr"

# 2. Admin-only install folder; export and build that commit there.
if (Test-Path $DstDir) {
    if (Test-Reparse $DstDir) { Fail "$DstDir is a reparse point" }
    $p = Get-AclProblem $DstDir; if ($p) { Fail "$DstDir exists and isn't admin-only: $p" }
} else {
    New-Item -ItemType Directory $DstDir | Out-Null
}
Set-ExactAcl $DstDir @(@($Admins, 'FullControl'), @($System, 'FullControl'), @($Users, 'ReadAndExecute'))
$build = Join-Path $BuildRoot $Commit
if (Test-Path $build) { Remove-Item -Recurse -Force -LiteralPath $build }
New-Item -ItemType Directory -Force $build | Out-Null
$archive = Join-Path $build 'src.tar'
Invoke-Git archive --format=tar -o $archive $Commit collectors/usn
if ($LASTEXITCODE -ne 0) { Fail "git archive failed ($LASTEXITCODE)" }
& $Tar -x -f $archive -C $build
if ($LASTEXITCODE -ne 0) { Fail "tar failed ($LASTEXITCODE)" }
Remove-Item -LiteralPath $archive

# The export must be exactly the signed tree. git archive also honours $GIT_DIR/info/attributes (local, unsigned,
# user-writable): export-ignore or export-subst there could change what is exported. So hash every extracted file
# and compare with the signed tree's blob list, refusing any symlink, submodule, extra or missing file.
$expected = @{}
$lsTree = (Invoke-Git ls-tree -r -z --full-tree $Commit -- collectors/usn) -join "`n"
if ($LASTEXITCODE -ne 0) { Fail "git ls-tree failed ($LASTEXITCODE)" }
foreach ($entry in ($lsTree -split "`0" | Where-Object { $_ })) {
    if ($entry -notmatch '^(\d{6}) (\w+) ([0-9a-f]{40})\t(.+)$') { Fail "unparsed ls-tree entry: $entry" }
    if ($matches[2] -ne 'blob' -or $matches[1] -notin '100644', '100755') { Fail "refusing $($matches[1]) $($matches[2]) $($matches[4])" }
    $expected[$matches[4]] = $matches[3]
}
$files = @(Get-ChildItem -LiteralPath (Join-Path $build 'collectors') -Recurse -Force -File)
$rel = $files | ForEach-Object { $_.FullName.Substring($build.Length + 1) -replace '\\', '/' }
$extra = $rel | Where-Object { -not $expected.ContainsKey($_) }
$missing = $expected.Keys | Where-Object { $_ -notin $rel }
if ($extra -or $missing) { Fail ("export differs from the signed tree; extra: $($extra -join ', '); missing: $($missing -join ', ')") }
$hashes = @($files.FullName | & $Git hash-object --no-filters --stdin-paths)
if ($LASTEXITCODE -ne 0 -or $hashes.Count -ne $files.Count) { Fail 'git hash-object failed' }
for ($k = 0; $k -lt $files.Count; $k++) {
    if ($hashes[$k] -ne $expected[$rel[$k]]) { Fail "export of $($rel[$k]) doesn't match the signed tree" }
}
"   export matches the signed tree ($($files.Count) files)"
Push-Location (Join-Path $build 'collectors\usn')
try {
    $cargo = Join-Path $env:USERPROFILE '.cargo\bin\cargo.exe'
    if (-not (Test-Path $cargo)) { Fail "missing $cargo" }
    & $cargo build --release --locked --target-dir (Join-Path $build 'target')
    if ($LASTEXITCODE -ne 0) { Fail "cargo build failed ($LASTEXITCODE)" }
} finally { Pop-Location }
$built = Join-Path $build 'target\release\yanantin-usn.exe'
"2. built $Commit in $build"

# 3. Install the binary with an exact ACL; log commit and digest.
Copy-Item -Force -LiteralPath $built -Destination $Dst
Set-ExactAcl $Dst @(@($Admins, 'FullControl'), @($System, 'FullControl'), @($Users, 'ReadAndExecute'))
$digest = (Get-FileHash -LiteralPath $Dst -Algorithm SHA256).Hash.ToLower()
Add-Content -LiteralPath (Join-Path $DstDir 'install-log.txt') -Value ("{0:o} commit {1} sha256 {2}" -f (Get-Date), $Commit, $digest)
"3. installed $Dst sha256 $digest"

# 4. Secure the output tree, keeping its contents.
New-Item -ItemType Directory -Force (Join-Path $Runs 'usn') | Out-Null
$items = @(Get-Item -LiteralPath $Runs -Force) + @(Get-ChildItem -LiteralPath $Runs -Recurse -Force)
$reparse = $items | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }
if ($reparse) { Fail ("reparse points under ${Runs}: " + (($reparse | ForEach-Object FullName) -join ', ')) }
Set-ExactAcl $Runs @(@($Admins, 'FullControl'), @($System, 'FullControl'), @($ReaderSid, 'ReadAndExecute'))
foreach ($i in ($items | Select-Object -Skip 1)) {
    $acl = if ($i.PSIsContainer) { New-Object Security.AccessControl.DirectorySecurity } else { New-Object Security.AccessControl.FileSecurity }
    $acl.SetAccessRuleProtection($false, $false)   # inherit only; no explicit entries
    $acl.SetOwner($Admins)
    Set-Acl -LiteralPath $i.FullName -AclObject $acl
}
"4. secured $Runs ($($items.Count) objects)"

# 5. Verify before trusting any of it, enumerating the tree afresh (not reusing the list step 4 changed, so
#    anything created meanwhile is checked too).
$now = @(Get-Item -LiteralPath $Runs -Force) + @(Get-ChildItem -LiteralPath $Runs -Recurse -Force)
$bad = @()
foreach ($i in $now) {
    if ($i.Attributes -band [IO.FileAttributes]::ReparsePoint) { $bad += "$($i.FullName): reparse point" }
}
foreach ($path in @($DstDir, $Dst) + ($now | ForEach-Object FullName)) {
    $p = Get-AclProblem $path; if ($p) { $bad += "${path}: $p" }
}
foreach ($i in ($now | Select-Object -Skip 1)) {
    $explicit = (Get-Acl -LiteralPath $i.FullName).GetAccessRules($true, $false, [Security.Principal.SecurityIdentifier])
    if ($explicit.Count -gt 0) { $bad += "$($i.FullName): has explicit entries" }
}
if ($bad) { Fail ("verification failed:`n  " + ($bad -join "`n  ")) }
"5. verified: owner and ACL of the binary and all $($now.Count) output objects (enumerated afresh)"

# 6. The task (the name collision was checked before any change).
$action    = New-ScheduledTaskAction -Execute $Dst -Argument '--volume C:'
$trigger   = New-ScheduledTaskTrigger -Daily -At 3am
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force:$ReplaceTask | Out-Null
"6. task ${TaskName}: daily 03:00 as SYSTEM, runs $Dst --volume C:"
