<#
.SYNOPSIS
  Create, attach, detach or remove the VHDX volume the USN collector rehearses on.

.DESCRIPTION
  A test fixture, not part of the collector. It manages a throwaway virtual disk only. It does not
  create, resize or delete USN journals: yanantin only ever reads them (collectors/usn/CONTRACT.md,
  rule 4). Where a journal is absent, the collector reports it and yanantin's full scan plus
  incremental index covers that volume. To give the test volume a journal, or a small one that wraps
  quickly, use Windows's own tool by hand, e.g.:
    sudo fsutil usn createjournal m=1048576 a=262144 U:

  Every action except -Status needs administrator rights. Run it with Windows sudo:
    sudo pwsh -NoProfile -File collectors\usn\testvol\usn-testvol.ps1 -Create
    sudo pwsh -NoProfile -File collectors\usn\testvol\usn-testvol.ps1 -Attach    # after a reboot
    sudo pwsh -NoProfile -File collectors\usn\testvol\usn-testvol.ps1 -Detach
    sudo pwsh -NoProfile -File collectors\usn\testvol\usn-testvol.ps1 -Remove    # detach and delete the file
         pwsh -NoProfile -File collectors\usn\testvol\usn-testvol.ps1 -Status

  The volume is labelled "usn-test". Remove deletes only the VHDX file at -Path.
#>
[CmdletBinding()]
param(
    [switch]$Create, [switch]$Attach, [switch]$Detach, [switch]$Remove, [switch]$Status,
    [string]$Path = 'C:\yanantin-test\usn-test.vhdx',
    [char]$DriveLetter = 'U',
    [uint64]$SizeBytes = 1GB
)
$ErrorActionPreference = 'Stop'
$label = 'usn-test'

function Get-TestVolume { Get-Volume -ErrorAction SilentlyContinue | Where-Object FileSystemLabel -eq $label }

function Show-Status {
    "VHDX:   $Path  exists=$(Test-Path $Path)"
    $v = Get-TestVolume
    if ($v) { "Volume: $($v.DriveLetter): label=$($v.FileSystemLabel) fs=$($v.FileSystem) size=$($v.Size)" }
    else { "Volume: not attached" }
}

function Assert-Admin {
    $p = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "This action needs administrator rights; run it with sudo."
    }
}

if ($Status) { Show-Status; return }
Assert-Admin

if ($Create) {
    if (Test-Path $Path) { throw "$Path already exists; use -Attach, or -Remove first." }
    if (Get-PSDrive -Name $DriveLetter -ErrorAction SilentlyContinue) { throw "Drive $($DriveLetter): is in use; pass -DriveLetter." }
    New-Item -ItemType Directory -Force (Split-Path $Path) | Out-Null
    New-VHD -Path $Path -SizeBytes $SizeBytes -Dynamic | Out-Null
    $disk = Mount-VHD -Path $Path -Passthru | Get-Disk
    Initialize-Disk -Number $disk.Number -PartitionStyle GPT
    $part = New-Partition -DiskNumber $disk.Number -UseMaximumSize -DriveLetter $DriveLetter
    Format-Volume -Partition $part -FileSystem NTFS -NewFileSystemLabel $label -Confirm:$false | Out-Null
    Show-Status; return
}
if ($Attach) {
    Mount-VHD -Path $Path
    $v = Get-TestVolume
    if ($v -and -not $v.DriveLetter) { Get-Partition -Volume $v | Set-Partition -NewDriveLetter $DriveLetter }
    Show-Status; return
}
if ($Detach -or $Remove) {
    if (Test-Path $Path) { Dismount-VHD -Path $Path -ErrorAction SilentlyContinue }
    if ($Remove -and (Test-Path $Path)) { Remove-Item -LiteralPath $Path }
    Show-Status; return
}
Get-Help $PSCommandPath
