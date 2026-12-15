#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Copy folders from the host onto a game VM's disk while the VM is off.

.DESCRIPTION
    Run on the Hyper-V HOST from an elevated PowerShell. The VM must be off and is left
    off. Made for the game: the host's own install is the same client, so a new VM gets
    it from there with no download and without shutting another VM down.

    -Folder  'C:\host\folder=guest\folder' pairs; the guest folder is relative to the
             guest's C:\. With no '=', the guest folder is the host folder's own path.
    -GrowDiskGB  first grow the VM's disk and its Windows volume to this size.
    -RemoveRecoveryPartition  allow that when a recovery partition is in the way.
    The copy is refused when the guest volume would be left with less than -MinFreeGB.

    Registry entries are not copied: the game writes its own, and the host's hold the
    host's last login and settings.

.EXAMPLE
    .\Copy-HostFolderToGuest.ps1 -VMName Maple3 -GrowDiskGB 160 `
        -Folder 'C:\Program Files (x86)\Wizet\MapleStorySEA' -ExcludeDir '*.$$$' -ExcludeFile '*.jpg', '*.log'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$VMName,
    [Parameter(Mandatory)][string[]]$Folder,
    [string[]]$ExcludeDir = @(),
    [string[]]$ExcludeFile = @(),
    [ValidateRange(40, 1000)][int]$GrowDiskGB,
    # if a recovery partition behind the Windows volume stops it growing: save its image
    # to the Windows volume and delete it (GuestDisk.ps1, Remove-RecoveryPartition)
    [switch]$RemoveRecoveryPartition,
    [ValidateRange(1, 200)][int]$MinFreeGB = 20,
    # where to write what was found on the guest (runtime files present or not)
    [string]$ReportDir
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'GuestDisk.ps1')
$RuntimeFiles = @('System32\msvcp140.dll', 'System32\vcruntime140.dll', 'System32\vcruntime140_1.dll',
    'SysWOW64\msvcp140.dll', 'SysWOW64\vcruntime140.dll')

function Write-Step([string]$Message) { Write-Host "[$VMName] $Message" }

if ((Get-VM $VMName).State -ne 'Off') { throw "$VMName must be off" }
$pairs = @()
foreach ($entry in $Folder) {
    $source, $guest = $entry -split '=', 2
    if (-not (Test-Path $source -PathType Container)) { throw "no folder $source on the host" }
    if (-not $guest) { $guest = $source.Substring(3) }   # same path below the drive
    $pairs += [pscustomobject]@{ Source = $source.TrimEnd('\'); Guest = $guest.TrimStart('\') }
}

$vhd = (Get-VMHardDiskDrive -VMName $VMName | Select-Object -First 1).Path
if ($GrowDiskGB) {
    $currentGb = (Get-VHD -Path $vhd).Size / 1GB
    if ($GrowDiskGB -gt $currentGb) {
        Resize-VHD -Path $vhd -SizeBytes ($GrowDiskGB * 1GB)
        Write-Step ('disk grown from {0:N0} GB to {1} GB' -f $currentGb, $GrowDiskGB)
    }
}

try {
    $root = Mount-WindowsDrive $vhd $false
    Write-Step "mounted Windows volume at $root"
    if ($GrowDiskGB) {
        $sizeGb = Expand-WindowsVolume $root
        if ($sizeGb -lt $GrowDiskGB - 2 -and $RemoveRecoveryPartition) {
            Write-Step (Remove-RecoveryPartition $vhd $root)
            $sizeGb = Expand-WindowsVolume $root
        }
        Write-Step ('Windows volume is {0:N0} GB' -f $sizeGb)
        if ($sizeGb -lt $GrowDiskGB - 2) {
            throw ('the Windows volume did not grow to the disk ({0:N0} of {1} GB); partitions: {2}' -f $sizeGb, $GrowDiskGB, (Get-PartitionLayout $vhd))
        }
    }

    $neededGb = 0
    foreach ($pair in $pairs) { $neededGb += (Get-TreeBytes $pair.Source $ExcludeDir $ExcludeFile) / 1GB }
    $freeGb = Get-VolumeFreeGB $root
    Write-Step ('{0:N1} GB to copy, {1:N1} GB free on the guest' -f $neededGb, $freeGb)
    if ($freeGb - $neededGb -lt $MinFreeGB) {
        throw ('not enough room: {0:N1} GB would be left, {1} GB wanted' -f ($freeGb - $neededGb), $MinFreeGB)
    }

    foreach ($pair in $pairs) {
        $target = Join-Path $root $pair.Guest
        $started = Get-Date
        Copy-Tree $pair.Source $target $ExcludeDir $ExcludeFile
        Write-Step ('{0} copied in {1:N1} minutes' -f $pair.Guest, ((Get-Date) - $started).TotalMinutes)
    }

    if ($ReportDir) {
        New-Item -ItemType Directory -Force $ReportDir | Out-Null
        $lines = @("Microsoft runtime files on $VMName")
        foreach ($file in $RuntimeFiles) { $lines += ('  {0,-34} {1}' -f $file, (Test-Path (Join-Path $root "Windows\$file"))) }
        $lines += ('Free on the guest volume after the copy: {0:N1} GB' -f (Get-VolumeFreeGB $root))
        Set-Content -Path (Join-Path $ReportDir "$VMName-runtimes.txt") -Value $lines -Encoding UTF8
        $lines | ForEach-Object { Write-Step $_ }
    }
}
finally {
    if ((Get-VHD -Path $vhd).Attached) { Dismount-VHD -Path $vhd }
    Write-Step 'disk dismounted; the VM is left off'
}
