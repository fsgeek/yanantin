# Install the interim daily USN collection for C: (until the draft-6 service exists).
#
#   sudo pwsh -NoProfile -File deploy\windows\install-usn-interim-task.ps1 -Commit <full commit id> [-ReplaceTask]
#
# Revision 5, 2027-01-01, by the Windows seat: Astra's review 4 found that cargo reads .cargo\config.toml in every
# ancestor of the build directory up to C:\, and Authenticated Users can create C:\.cargo. Revision 5 guards C:\.cargo,
# refuses any ancestor cargo/rustup configuration or workspace manifest, pins the toolchain, and also clears the MSVC
# variables (LINK, CL, LIB, INCLUDE...), which could link foreign code into the binary that then runs as SYSTEM.
# Revision 4, 2026-12-31. History: revision 1 promoted a binary the sandbox could modify and left
# the output tree user-owned (GPT-6.3 "Astra", review 1). Revision 2 built from a signed commit (Astra, review 2:
# exit status, ordering, masks, replacement objects; she approved revision 3 in review 3). Revision 4 answers the
# steward's HIGH finding: revision 3 ran elevated git against the user-writable clone, whose .git/config and
# info/attributes can name commands (filter drivers, core.fsmonitor) that git runs, as administrator, before any check
# here could see them. Revision 4 fixes the whole class: nothing elevated reads configuration a user can write.
# Read this file immediately before running it elevated: it lives in a tree your account can edit.
#
# WHAT AN ELEVATED RUN CAN AND CANNOT SEE
#   PowerShell profile          not loaded: -NoProfile is required (checked).
#   PowerShell modules          system folders only ($PSHOME\Modules and Windows PowerShell's); PSModulePath reset first.
#   Environment                 every GIT_*, CARGO_*, RUSTC*, RUSTFLAGS, RUSTDOCFLAGS, RUSTUP_*, GNUPGHOME variable
#                               cleared, and MSVC's LINK, _LINK_, CL, _CL_, LIB, LIBPATH, INCLUDE; PATH set.
#   Ancestor cargo/rustup files .cargo\config[.toml], rust-toolchain[.toml], and a [workspace] Cargo.toml in any
#                               ancestor of the build directory up to C:\: refused if present. C:\.cargo (creatable
#                               by any authenticated user) is pre-created admin-owned and empty, and LEFT IN PLACE:
#                               removing it reopens the hole for the next elevated build. The toolchain is pinned
#                               with RUSTUP_TOOLCHAIN (rustup's own default), which outranks any toolchain file.
#   The clone's .git/config,    never read. git runs against a fresh bare repo inside the admin-only install folder,
#     info/attributes, hooks    with the clone's objects attached read-only as an alternate object store.
#   Global/system git config    off: GIT_CONFIG_GLOBAL=NUL, GIT_CONFIG_SYSTEM=NUL, GIT_CONFIG_NOSYSTEM=1,
#                               GIT_ATTR_NOSYSTEM=1, core.attributesFile=NUL, --no-replace-objects.
#   Your gpg keyring, gpg.conf  never read. The public key is embedded below (part of the reviewed bytes), imported
#                               into a fresh gpg home with --no-options, and the commit signature is checked there.
#   The clone's object store    read, as data: every object is content-addressed, the commit is signature-checked, and
#                               the export is re-hashed file by file against the signed tree.
#   RESIDUAL: the Rust toolchain and crate cache (%USERPROFILE%\.rustup, .cargo, including .cargo\config.toml), which
#   the build runs. CodexSandboxUsers can't write them (checked 2026-12-31); your account can, and so can anything
#   running as you, including Claude Code. Also: git object ids are SHA-1, and git parses the clone's packfiles. A
#   signed release built outside your profile removes these links; it's planned for the service.
#
# KEY EXPIRY: the embedded key expires 2027-02-09. After that, verification reports EXPKEYSIG and this script refuses.
# Renew the key (and re-embed it here, with a new review) before then.
#
# Steps, failing closed: 0 hygiene; 1 refuse a task-name collision; 2 secure the install folder; 3 verify the
# commit's signature; 4 export and re-hash; 5 build; 6 install; 7 secure the output tree (no reparse points, single
# hard links); 8 verify everything afresh; 9 register the task. The work folder is deleted at the end either way.
#
# Removal: Unregister-ScheduledTask -TaskName 'yanantin-usn-C' -Confirm:$false ; Remove-Item -Recurse 'C:\Program Files\yanantin'
# (Leave C:\.cargo: it's empty, admin-owned, and protects any later elevated cargo build on this machine.)
# After a failure, nothing past the failing step ran. Steps 2 and 7 change security; rerunning redoes them. The
# output tree's Administrators ownership is left in place deliberately. To return it to your ownership:
#   icacls C:\yanantin-runs /setowner TonyMason /T ; icacls C:\yanantin-runs /reset /T
param(
    [Parameter(Mandatory)] [ValidatePattern('^[0-9a-f]{40}$')] [string] $Commit,
    [switch] $ReplaceTask
)
$ErrorActionPreference = 'Stop'

# ---- 0. Hygiene, before anything else ------------------------------------------------------------------------------
$env:PSModulePath = "$PSHOME\Modules;$env:SystemRoot\System32\WindowsPowerShell\v1.0\Modules"
if (-not ([Environment]::GetCommandLineArgs() | Where-Object { $_ -match '^-(NoProfile|nop)$' })) {
    throw 'install-usn-interim-task: run with pwsh -NoProfile (a profile would run, elevated, before this script)'
}
Get-ChildItem env: | Where-Object { $_.Name -match '^(GIT_|CARGO_|RUSTC|RUSTFLAGS|RUSTDOCFLAGS|RUSTUP_|GNUPGHOME$|LINK$|_LINK_$|CL$|_CL_$|LIB$|LIBPATH$|INCLUDE$)' } |
    ForEach-Object { Remove-Item -LiteralPath "env:$($_.Name)" }   # LINK/CL/LIB/INCLUDE: MSVC options and search paths
$env:PATH = "$env:USERPROFILE\.cargo\bin;$env:SystemRoot\System32;$env:SystemRoot"

$SignerFpr = '1E416B1FB63AF88179EE0F38D0CAB9659C950893'   # Yanantin AI (Claude Opus); primary key
$SignerKey = @'
-----BEGIN PGP PUBLIC KEY BLOCK-----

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
=M5Du
-----END PGP PUBLIC KEY BLOCK-----
'@

$Git      = 'C:\Program Files\Git\cmd\git.exe'
$Gpg      = 'C:\Program Files\GnuPG\bin\gpg.exe'
$Tar      = "$env:SystemRoot\System32\tar.exe"
$Fsutil   = "$env:SystemRoot\System32\fsutil.exe"
$Cargo    = "$env:USERPROFILE\.cargo\bin\cargo.exe"
$Repo     = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Objects  = Join-Path $Repo '.git\objects'
$DstDir   = 'C:\Program Files\yanantin'
$Dst      = Join-Path $DstDir 'yanantin-usn.exe'
$Runs     = 'C:\yanantin-runs'
$Reader   = "$env:COMPUTERNAME\TonyMason"
$TaskName = 'yanantin-usn-C'

$Admins = New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-544'
$System = New-Object Security.Principal.SecurityIdentifier 'S-1-5-18'
$Users  = New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-545'
$ReaderSid = (New-Object Security.Principal.NTAccount $Reader).Translate([Security.Principal.SecurityIdentifier])

# Access-mask bits that let a holder change a file or directory or its security: FILE_WRITE_DATA/ADD_FILE 0x2,
# FILE_APPEND_DATA/ADD_SUBDIRECTORY 0x4, FILE_WRITE_EA 0x10, FILE_DELETE_CHILD 0x40, FILE_WRITE_ATTRIBUTES 0x100,
# DELETE 0x10000, WRITE_DAC 0x40000, WRITE_OWNER 0x80000, GENERIC_ALL 0x10000000, GENERIC_WRITE 0x40000000.
$WriteMask = 0x500D0156

function Fail($msg) { throw "install-usn-interim-task: $msg" }

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Fail 'run elevated (sudo pwsh -NoProfile -File ...)'
}
foreach ($p in $Git, $Gpg, $Tar, $Fsutil, $Cargo, $Objects) { if (-not (Test-Path -LiteralPath $p)) { Fail "missing $p" } }

function Test-Reparse($path) { (Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint }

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

# A problem string if the owner isn't Administrators/SYSTEM, or any allow entry for anyone else carries a write bit
# (judged on the numeric mask).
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

# ---- 1. Refuse a task-name collision before changing anything ------------------------------------------------------
# Enumerate all tasks with errors fatal, so a failed query can't look like an absent task.
$existing = @(Get-ScheduledTask -ErrorAction Stop | Where-Object { $_.TaskName -eq $TaskName -and $_.TaskPath -eq '\' })
if ($existing.Count -and -not $ReplaceTask) { Fail "task $TaskName exists; rerun with -ReplaceTask to replace it" }
"1. no task-name collision"

# ---- 2. The admin-only install folder, and a work folder inside it -------------------------------------------------
if (Test-Path -LiteralPath $DstDir) {
    if (Test-Reparse $DstDir) { Fail "$DstDir is a reparse point" }
    $p = Get-AclProblem $DstDir; if ($p) { Fail "$DstDir exists and isn't admin-only: $p" }
} else {
    New-Item -ItemType Directory $DstDir | Out-Null
}
Set-ExactAcl $DstDir @(@($Admins, 'FullControl'), @($System, 'FullControl'), @($Users, 'ReadAndExecute'))
$Work = Join-Path $DstDir ("work-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $Work | Out-Null
"2. install folder secured; work folder $Work"

try {
    # ---- clean git: a fresh bare repo; the clone is only an alternate object store ---------------------------------
    $Clean = Join-Path $Work 'clean.git'
    $env:GIT_CONFIG_GLOBAL = 'NUL'; $env:GIT_CONFIG_SYSTEM = 'NUL'; $env:GIT_CONFIG_NOSYSTEM = '1'
    $env:GIT_ATTR_NOSYSTEM = '1'; $env:GIT_NO_REPLACE_OBJECTS = '1'
    & $Git init -q --bare '--template=' $Clean
    if ($LASTEXITCODE -ne 0) { Fail "git init failed ($LASTEXITCODE)" }
    $env:GIT_ALTERNATE_OBJECT_DIRECTORIES = $Objects
    $GitBase = @('--no-replace-objects', "--git-dir=$Clean", '-c', 'core.attributesFile=NUL')

    # Run git and return its stdout as exact bytes (signatures verify only byte-exact data).
    function Invoke-GitBytes([string[]] $GitArgs) {
        $psi = New-Object Diagnostics.ProcessStartInfo $Git
        foreach ($a in $GitBase + $GitArgs) { $psi.ArgumentList.Add($a) }
        $psi.RedirectStandardOutput = $true; $psi.UseShellExecute = $false; $psi.WorkingDirectory = $Work
        $proc = [Diagnostics.Process]::Start($psi)
        $ms = New-Object IO.MemoryStream
        $proc.StandardOutput.BaseStream.CopyTo($ms); $proc.WaitForExit()
        if ($proc.ExitCode -ne 0) { Fail "git $($GitArgs -join ' ') exited $($proc.ExitCode)" }
        , $ms.ToArray()
    }
    # Pipeline input is forwarded to git's stdin explicitly (a function doesn't do that on its own).
    function Invoke-Git {
        Push-Location $Work
        try { if ($MyInvocation.ExpectingInput) { $input | & $Git @GitBase @args } else { & $Git @GitBase @args } }
        finally { Pop-Location }
    }

    # ---- 3. The commit's signature, against the embedded key only --------------------------------------------------
    $GpgHome = Join-Path $Work 'gnupg'
    New-Item -ItemType Directory $GpgHome | Out-Null
    $keyFile = Join-Path $Work 'signer.asc'
    [IO.File]::WriteAllText($keyFile, $SignerKey)
    & $Gpg --no-options --homedir $GpgHome --batch --quiet --import $keyFile 2>$null
    if ($LASTEXITCODE -ne 0) { Fail "importing the embedded key failed ($LASTEXITCODE)" }
    $pubs = @(& $Gpg --no-options --homedir $GpgHome --batch --with-colons --fingerprint 2>$null)
    $primaries = @(for ($k = 0; $k -lt $pubs.Count; $k++) { if ($pubs[$k] -like 'pub:*') { ($pubs[$k + 1] -split ':')[9] } })
    if ($primaries.Count -ne 1 -or $primaries[0] -ne $SignerFpr) { Fail "embedded key isn't exactly $SignerFpr" }

    $commitBytes = Invoke-GitBytes @('cat-file', 'commit', $Commit)
    $text = [Text.Encoding]::Latin1.GetString($commitBytes)         # Latin-1 maps bytes 1:1, so nothing is altered
    $hdrEnd = $text.IndexOf("`n`n"); if ($hdrEnd -lt 0) { Fail 'commit object has no header end' }
    $hdr = $text.Substring(0, $hdrEnd + 1); $body = $text.Substring($hdrEnd + 1)
    if ([regex]::Matches($hdr, '(?m)^gpgsig').Count -ne 1) { Fail 'expected exactly one gpgsig header' }
    $m = [regex]::Match($hdr, "(?m)^gpgsig (.*)\n((?: .*\n)*)")
    $sig = $m.Groups[1].Value + "`n" + (($m.Groups[2].Value -split "`n" | Where-Object { $_ -ne '' } | ForEach-Object { $_.Substring(1) }) -join "`n") + "`n"
    $payload = $hdr.Remove($m.Index, $m.Length) + $body
    $sigFile = Join-Path $Work 'commit.sig'; $payloadFile = Join-Path $Work 'commit.payload'
    [IO.File]::WriteAllBytes($sigFile, [Text.Encoding]::Latin1.GetBytes($sig))
    [IO.File]::WriteAllBytes($payloadFile, [Text.Encoding]::Latin1.GetBytes($payload))
    $status = @(& $Gpg --no-options --homedir $GpgHome --batch --status-fd 1 --verify $sigFile $payloadFile 2>$null | ForEach-Object { "$_" })
    if ($LASTEXITCODE -ne 0) { Fail "signature verification exited $LASTEXITCODE for $Commit" }
    $failures = $status | Where-Object { $_ -match '^\[GNUPG:\] (BADSIG|ERRSIG|EXPSIG|EXPKEYSIG|REVKEYSIG|NO_PUBKEY) ' }
    if ($failures) { Fail ("signature failure statuses: " + ($failures -join '; ')) }
    if (-not ($status | Where-Object { $_ -match '^\[GNUPG:\] GOODSIG ' })) { Fail "no GOODSIG for $Commit" }
    $valid = @($status | Where-Object { $_ -match '^\[GNUPG:\] VALIDSIG ' })
    if ($valid.Count -ne 1) { Fail "expected exactly one VALIDSIG, got $($valid.Count)" }
    if (($valid[0] -split ' ')[-1] -ne $SignerFpr) { Fail "commit $Commit isn't signed by $SignerFpr" }
    "3. signature: $Commit signed by $SignerFpr (embedded key, fresh gpg home)"

    # ---- 4. Export the signed tree and re-hash it ------------------------------------------------------------------
    $build = Join-Path $Work 'src'
    New-Item -ItemType Directory $build | Out-Null
    $archive = Join-Path $Work 'src.tar'
    Invoke-Git archive --format=tar -o $archive $Commit collectors/usn
    if ($LASTEXITCODE -ne 0) { Fail "git archive failed ($LASTEXITCODE)" }
    & $Tar -x -f $archive -C $build
    if ($LASTEXITCODE -ne 0) { Fail "tar failed ($LASTEXITCODE)" }
    $expected = @{}
    $lsTree = [Text.Encoding]::UTF8.GetString((Invoke-GitBytes @('ls-tree', '-r', '-z', '--full-tree', $Commit, '--', 'collectors/usn')))
    foreach ($entry in ($lsTree -split "`0" | Where-Object { $_ })) {
        if ($entry -notmatch '^(\d{6}) (\w+) ([0-9a-f]{40})\t(.+)$') { Fail "unparsed ls-tree entry: $entry" }
        if ($matches[2] -ne 'blob' -or $matches[1] -notin '100644', '100755') { Fail "refusing $($matches[1]) $($matches[2]) $($matches[4])" }
        $expected[$matches[4]] = $matches[3]
    }
    $files = @(Get-ChildItem -LiteralPath (Join-Path $build 'collectors') -Recurse -Force -File)
    $rel = @($files | ForEach-Object { $_.FullName.Substring($build.Length + 1) -replace '\\', '/' })
    $extra = $rel | Where-Object { -not $expected.ContainsKey($_) }
    $missing = $expected.Keys | Where-Object { $_ -cnotin $rel }
    if ($extra -or $missing) { Fail ("export differs from the signed tree; extra: $($extra -join ', '); missing: $($missing -join ', ')") }
    $hashes = @($files.FullName | Invoke-Git hash-object --no-filters --stdin-paths)
    if ($LASTEXITCODE -ne 0 -or $hashes.Count -ne $files.Count) { Fail 'git hash-object failed' }
    for ($k = 0; $k -lt $files.Count; $k++) {
        if ($hashes[$k] -ne $expected[$rel[$k]]) { Fail "export of $($rel[$k]) doesn't match the signed tree" }
    }
    "4. export matches the signed tree ($($files.Count) files)"

    # ---- 5. Build (the stated residual: the toolchain under your profile) ------------------------------------------
    # Cargo and rustup search the build directory and EVERY ancestor up to the volume root, whatever CARGO_HOME says,
    # for .cargo\config[.toml] (can name a rustc-wrapper or linker: a command run elevated), rust-toolchain[.toml]
    # (can name a toolchain path: an arbitrary rustc), and a [workspace] Cargo.toml (can [patch] a dependency).
    # Authenticated Users can create directories in C:\ (not files), and write inside what they create, so
    # C:\.cargo is the reachable one (Astra, review 4). It's guarded by an admin-owned, empty C:\.cargo that stays.
    $srcDir = Join-Path $build 'collectors\usn'
    $rootAcl = Get-Acl -LiteralPath 'C:\'
    foreach ($a in $rootAcl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        if ($a.AccessControlType -ne [Security.AccessControl.AccessControlType]::Allow) { continue }
        if ($a.IdentityReference -eq $Admins -or $a.IdentityReference -eq $System) { continue }
        if ($a.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly) { continue }
        $mask = [int64]([int]$a.FileSystemRights) -band 0xFFFFFFFFL
        # 0x50000002 = ADD_FILE (0x2), GENERIC_ALL (0x10000000), GENERIC_WRITE (0x40000000)
        if ($mask -band 0x50000002) { Fail ("{0} can create files in C:\ (mask 0x{1:X8}); a root Cargo.toml or rust-toolchain file can't be ruled out" -f $a.IdentityReference, $mask) }
    }
    $guard = 'C:\.cargo'
    try { New-Item -ItemType Directory -Path $guard -ErrorAction Stop | Out-Null; $created = $true } catch { $created = $false }
    if (-not (Test-Path -LiteralPath $guard -PathType Container)) { Fail "$guard couldn't be created and isn't a directory" }
    if (Test-Reparse $guard) { Fail "$guard is a reparse point" }
    if ($created) {
        Set-ExactAcl $guard @(@($Admins, 'FullControl'), @($System, 'FullControl'), @($Users, 'ReadAndExecute'))
    } else {
        $p = Get-AclProblem $guard; if ($p) { Fail "$guard exists and isn't admin-only ($p); remove it and rerun" }
    }
    if (@(Get-ChildItem -LiteralPath $guard -Force).Count) { Fail "$guard isn't empty" }
    $dir = Get-Item -LiteralPath $srcDir
    while ($dir) {
        foreach ($name in '.cargo\config', '.cargo\config.toml', 'rust-toolchain', 'rust-toolchain.toml') {
            if (Test-Path -LiteralPath (Join-Path $dir.FullName $name)) { Fail "found $(Join-Path $dir.FullName $name): cargo/rustup would read it" }
        }
        if ($dir.FullName -ne $srcDir -and (Test-Path -LiteralPath (Join-Path $dir.FullName 'Cargo.toml'))) { Fail "found $(Join-Path $dir.FullName 'Cargo.toml'): cargo could adopt the package into it" }
        $dir = $dir.Parent
    }
    $env:CARGO_HOME = "$env:USERPROFILE\.cargo"; $env:RUSTUP_HOME = "$env:USERPROFILE\.rustup"
    $default = ((& "$env:USERPROFILE\.cargo\bin\rustup.exe" default) -split ' ')[0]   # rustup's global setting (RUSTUP_HOME)
    if ($default -notmatch '^[\w.-]+$') { Fail "unexpected rustup default: $default" }
    $env:RUSTUP_TOOLCHAIN = $default   # outranks any directory override or toolchain file
    Push-Location $srcDir
    try {
        & $Cargo build --release --locked --target-dir (Join-Path $Work 'target')
        if ($LASTEXITCODE -ne 0) { Fail "cargo build failed ($LASTEXITCODE)" }
    } finally { Pop-Location }
    $built = Join-Path $Work 'target\release\yanantin-usn.exe'
    "5. built $Commit"

    # ---- 6. Install ------------------------------------------------------------------------------------------------
    Copy-Item -Force -LiteralPath $built -Destination $Dst
    Set-ExactAcl $Dst @(@($Admins, 'FullControl'), @($System, 'FullControl'), @($Users, 'ReadAndExecute'))
    $digest = (Get-FileHash -LiteralPath $Dst -Algorithm SHA256).Hash.ToLower()
    Add-Content -LiteralPath (Join-Path $DstDir 'install-log.txt') -Value ("{0:o} commit {1} sha256 {2} installer revision 4" -f (Get-Date), $Commit, $digest)
    "6. installed $Dst sha256 $digest"
} finally {
    if ($Work -and (Test-Path -LiteralPath $Work)) { Remove-Item -Recurse -Force -LiteralPath $Work }
}

# ---- 7. Secure the output tree, keeping its contents ---------------------------------------------------------------
if (Test-Path -LiteralPath $Runs) {
    if (Test-Reparse $Runs) { Fail "$Runs is a reparse point" }
} else {
    New-Item -ItemType Directory $Runs | Out-Null
}
$items = @(Get-Item -LiteralPath $Runs -Force) + @(Get-ChildItem -LiteralPath $Runs -Recurse -Force)
$reparse = $items | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }
if ($reparse) { Fail ("reparse points under ${Runs}: " + (($reparse | ForEach-Object FullName) -join ', ')) }
foreach ($f in ($items | Where-Object { -not $_.PSIsContainer })) {
    $links = @(& $Fsutil hardlink list $f.FullName)
    if ($LASTEXITCODE -ne 0) { Fail "fsutil hardlink list failed for $($f.FullName)" }
    if ($links.Count -ne 1) { Fail "$($f.FullName) has $($links.Count) hard links; changing its security would change every name" }
}
Set-ExactAcl $Runs @(@($Admins, 'FullControl'), @($System, 'FullControl'), @($ReaderSid, 'ReadAndExecute'))
foreach ($i in ($items | Select-Object -Skip 1)) {
    $acl = if ($i.PSIsContainer) { New-Object Security.AccessControl.DirectorySecurity } else { New-Object Security.AccessControl.FileSecurity }
    $acl.SetAccessRuleProtection($false, $false)   # inherit only; no explicit entries
    $acl.SetOwner($Admins)
    Set-Acl -LiteralPath $i.FullName -AclObject $acl
}
New-Item -ItemType Directory -Force (Join-Path $Runs 'usn') | Out-Null
"7. secured $Runs ($($items.Count) objects; no reparse points; single hard links)"

# ---- 8. Verify everything afresh -----------------------------------------------------------------------------------
$now = @(Get-Item -LiteralPath $Runs -Force) + @(Get-ChildItem -LiteralPath $Runs -Recurse -Force)
$bad = @()
foreach ($i in $now) { if ($i.Attributes -band [IO.FileAttributes]::ReparsePoint) { $bad += "$($i.FullName): reparse point" } }
foreach ($path in @($DstDir, $Dst) + ($now | ForEach-Object FullName)) {
    $p = Get-AclProblem $path; if ($p) { $bad += "${path}: $p" }
}
foreach ($i in ($now | Select-Object -Skip 1)) {
    $explicit = (Get-Acl -LiteralPath $i.FullName).GetAccessRules($true, $false, [Security.Principal.SecurityIdentifier])
    if ($explicit.Count -gt 0) { $bad += "$($i.FullName): has explicit entries" }
}
if (@(Get-ChildItem -LiteralPath $DstDir -Force | Where-Object { $_.Name -like 'work-*' }).Count) { $bad += "$DstDir still holds a work folder" }
if ($bad) { Fail ("verification failed:`n  " + ($bad -join "`n  ")) }
"8. verified: install folder, binary, and all $($now.Count) output objects (enumerated afresh)"

# ---- 9. The task -----------------------------------------------------------------------------------------------------
$action    = New-ScheduledTaskAction -Execute $Dst -Argument '--volume C:'
$trigger   = New-ScheduledTaskTrigger -Daily -At 3am
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force:$ReplaceTask | Out-Null
"9. task ${TaskName}: daily 03:00 as SYSTEM, runs $Dst --volume C:"
