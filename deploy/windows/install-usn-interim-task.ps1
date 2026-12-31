# Install the interim daily USN collection for C: (until the draft-6 service exists).
# Run ONCE, elevated:   sudo pwsh -File deploy\windows\install-usn-interim-task.ps1
# Read it first; it is the only elevated step. Written 2026-12-31 by the Windows seat.
#
# What it does:
#   1. Copies the built collector into an admin-only folder (C:\Program Files\yanantin\), never running it from the
#      clone, which an ordinary account can edit (docs/windows-seat-setup.md).
#   2. Makes the output folder C:\yanantin-runs admin-writable only (Users may read). The task runs as SYSTEM; a
#      user-writable output folder would let anything running as the user plant a junction and redirect SYSTEM's writes.
#   3. Registers a daily 03:00 task, run as SYSTEM, that runs a one-shot collection of C: (start when available if the
#      machine was off at 03:00; 2-hour limit).
#
# The task keeps the existing root (C:\yanantin-runs\usn): the draft-4 collector finds its previous run under its
# root, so a new root would record a false gap. Moving the root (to D:) comes with the draft-6 service.
# Remove with:  Unregister-ScheduledTask -TaskName 'yanantin-usn-C' -Confirm:$false
$ErrorActionPreference = 'Stop'

$src     = Join-Path $PSScriptRoot '..\..\collectors\usn\target\release\yanantin-usn.exe'
$dstDir  = 'C:\Program Files\yanantin'
$dst     = Join-Path $dstDir 'yanantin-usn.exe'
$runs    = 'C:\yanantin-runs'
$task    = 'yanantin-usn-C'

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run elevated (sudo pwsh -File ...).'
}
if (-not (Test-Path $src)) { throw "Build it first (cargo build --release in collectors\usn): $src" }

# 1. Collector into an admin-only folder (Program Files inherits admin-only write).
New-Item -ItemType Directory -Force $dstDir | Out-Null
Copy-Item -Force $src $dst
"collector: $dst  sha256 $((Get-FileHash $dst -Algorithm SHA256).Hash.ToLower())"

# 2. Output folder: Administrators and SYSTEM full control, Users read and execute; no inherited user write.
New-Item -ItemType Directory -Force (Join-Path $runs 'usn') | Out-Null
& icacls $runs /inheritance:r /grant:r 'BUILTIN\Administrators:(OI)(CI)F' 'NT AUTHORITY\SYSTEM:(OI)(CI)F' 'BUILTIN\Users:(OI)(CI)RX' /T /C /Q | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls failed ($LASTEXITCODE)" }
"output folder: $runs (admin-writable only)"

# 3. Daily task as SYSTEM.
$action    = New-ScheduledTaskAction -Execute $dst -Argument '--volume C:'
$trigger   = New-ScheduledTaskTrigger -Daily -At 3am
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
"task: $task, daily 03:00 as SYSTEM"
Get-ScheduledTask -TaskName $task | Select-Object TaskName, State | Format-Table -AutoSize
