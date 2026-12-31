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

function Test-Reparse($path) { (Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint }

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

# True if anyone other than Administrators/SYSTEM can write, or the owner isn't Administrators/SYSTEM.
function Get-AclProblem($path) {
    $acl = Get-Acl -LiteralPath $path
    $owner = (New-Object Security.Principal.NTAccount $acl.Owner).Translate([Security.Principal.SecurityIdentifier])
    if ($owner -ne $Admins -and $owner -ne $System) { return "owner is $($acl.Owner)" }
    $write = 'Write|Modify|FullControl|Delete|ChangePermissions|TakeOwnership|AppendData|CreateFiles|CreateDirectories'
    foreach ($a in $acl.Access) {
        if ($a.AccessControlType -ne 'Allow') { continue }
        $sid = $a.IdentityReference.Translate([Security.Principal.SecurityIdentifier])
        if ($sid -eq $Admins -or $sid -eq $System) { continue }
        if ("$($a.FileSystemRights)" -match $write) { return "$($a.IdentityReference) has $($a.FileSystemRights)" }
    }
    return $null
}

# 1. The commit is signed by yanantin's key.
$status = & $Git -C $Repo -c "safe.directory=$($Repo -replace '\\','/')" -c "gpg.program=$($Gpg -replace '\\','/')" verify-commit --raw $Commit 2>&1
$valid = $status | Where-Object { "$_" -match '^\[GNUPG:\] VALIDSIG ' } | Select-Object -First 1
if (-not $valid) { Fail "commit $Commit has no valid signature" }
$primary = ("$valid" -split ' ')[-1]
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
& $Git -C $Repo -c "safe.directory=$($Repo -replace '\\','/')" archive --format=tar -o $archive $Commit collectors/usn
if ($LASTEXITCODE -ne 0) { Fail "git archive failed ($LASTEXITCODE)" }
& $Tar -x -f $archive -C $build
if ($LASTEXITCODE -ne 0) { Fail "tar failed ($LASTEXITCODE)" }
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

# 5. Verify before trusting any of it.
$bad = @()
foreach ($path in @($DstDir, $Dst) + ($items | ForEach-Object FullName)) {
    $p = Get-AclProblem $path; if ($p) { $bad += "${path}: $p" }
}
foreach ($i in ($items | Select-Object -Skip 1)) {
    if ((Get-Acl -LiteralPath $i.FullName).Access | Where-Object { -not $_.IsInherited }) { $bad += "$($i.FullName): has explicit entries" }
}
if ($bad) { Fail ("verification failed:`n  " + ($bad -join "`n  ")) }
"5. verified: owner and ACL of the binary and all $($items.Count) output objects"

# 6. The task.
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing -and -not $ReplaceTask) { Fail "task $TaskName exists; rerun with -ReplaceTask to replace it" }
$action    = New-ScheduledTaskAction -Execute $Dst -Argument '--volume C:'
$trigger   = New-ScheduledTaskTrigger -Daily -At 3am
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force:$ReplaceTask | Out-Null
"6. task ${TaskName}: daily 03:00 as SYSTEM, runs $Dst --volume C:"
