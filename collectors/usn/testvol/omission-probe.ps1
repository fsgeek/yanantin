<#
.SYNOPSIS
  Part A of the omission measurement: does FSCTL_READ_UNPRIVILEGED_USN_JOURNAL leave out records for files the
  reading account can't open?

.DESCRIPTION
  Run ONCE, in an ELEVATED PowerShell. It:
    1. creates C:\yanantin-test\omission\ with two files:
         admin-only.txt  - ACL: Administrators and SYSTEM only (an unelevated session can't open it)
         everyone.txt    - normal inherited ACL (control)
       and writes to each three times;
    2. runs the existing collector (the privileged reader) once on C:.
  It adds no new privileged code. Part B (omission-compare.py) is then run from an UNELEVATED session within a few
  minutes, before C:'s journal (about 18 minutes of history) purges the range. It does the unprivileged read of the
  same USN range and compares.

  Writes only under C:\yanantin-test\omission\ and the collector's run root. Prints the file references it created.
#>
$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this in an elevated PowerShell.'
}
$exe = Join-Path $PSScriptRoot '..\target\release\yanantin-usn.exe'
if (-not (Test-Path $exe)) { throw "Build first: cargo build --release ($exe not found)" }

$dir = 'C:\yanantin-test\omission'
New-Item -ItemType Directory -Force $dir | Out-Null
$admin = Join-Path $dir 'admin-only.txt'
$open  = Join-Path $dir 'everyone.txt'
Set-Content $admin 'probe 0'
icacls $admin /inheritance:r /grant:r '*S-1-5-32-544:F' '*S-1-5-18:F' | Out-Null
Set-Content $open 'probe 0'
foreach ($i in 1..3) {
    Add-Content $admin "probe $i"
    Add-Content $open "probe $i"
    Start-Sleep -Milliseconds 200
}
foreach ($f in $admin, $open) {
    $id = (fsutil file queryfileid $f) -replace '.*: ', ''
    "{0}  file id {1}" -f (Split-Path $f -Leaf), $id
}
& $exe --volume C:
"Done. Now tell the Windows seat to run part B (omission-compare.py) unelevated, within a few minutes."
