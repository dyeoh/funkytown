#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Fix a GPU-PV game VM you can't get into, by editing its disk offline from the host.

.DESCRIPTION
    Run on the Hyper-V HOST from an elevated PowerShell. For each VM:
      1. Shuts the VM down (guest shutdown, then forced after -ShutdownTimeoutSec).
      2. Mounts its system VHDX and copies the guest fix scripts to
         C:\ProgramData\Maple\setup\ inside it.
      3. Offline registry edits (no security relaxation):
           - Remote Desktop: fDenyTSConnections=0, TermService start = Automatic
           - HKLM RunOnce 'MapleGuestFix' -> Invoke-GuestFix.ps1
             (the autologon account is an admin, so HKLM RunOnce runs elevated once)
      4. Dismounts and starts the VM.

    At the next autologon, Invoke-GuestFix.ps1 (runs once, logs to
    C:\ProgramData\Maple\setup\guest-fix.log):
      - powercfg: monitor/standby/hibernate timeouts 0 (fixes the ~5 min capture freeze)
      - disables the lock screen, enables the Remote Desktop firewall rule
      - runs Set-HeadlessDisplay.ps1 (1920x1080 + tscon-on-disconnect task)

    Deliberately NOT done: allowing blank-password network logons
    (LimitBlankPasswordUse) or disabling NLA. Give the account a password
    instead if you need RDP/PowerShell Direct.

.EXAMPLE
    .\Repair-GuestOffline.ps1 -VMName Maple, Maple2
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string[]]$VMName,
    [int]$ShutdownTimeoutSec = 120
)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$payload = @('Invoke-GuestFix.ps1', 'Set-HeadlessDisplay.ps1') | ForEach-Object { Join-Path $here $_ }
$guestDir = 'ProgramData\Maple\setup'
$runOnceCmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\ProgramData\Maple\setup\Invoke-GuestFix.ps1'

function Write-Step([string]$Vm, [string]$Message) { Write-Host "[$Vm] $Message" }

function Stop-VMWithTimeout([string]$Vm) {
    if ((Get-VM $Vm).State -eq 'Off') { return }
    Write-Step $Vm 'shutting down guest'
    Stop-VM -Name $Vm -AsJob | Out-Null
    $deadline = (Get-Date).AddSeconds($ShutdownTimeoutSec)
    while ((Get-VM $Vm).State -ne 'Off' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3 }
    if ((Get-VM $Vm).State -ne 'Off') {
        Write-Step $Vm 'guest shutdown timed out; turning off'
        Stop-VM -Name $Vm -TurnOff -Force
    }
}

function Get-VolumeMap {
    # volume GUID path -> list of mount points, parsed from `mountvol` (no Storage/CIM
    # dependency: on this host Get-Disk can't see freshly mounted VHDs)
    $map = @{}
    $current = $null
    foreach ($line in (& mountvol.exe)) {
        $text = $line.Trim()
        if ($text -like '\?\Volume{*}\') { $current = $text; $map[$current] = @(); continue }
        if ($current -and $text -match '^[A-Z]:\') { $map[$current] += $text }
    }
    return $map
}

function Get-FreeDriveLetter {
    $used = [IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name.Substring(0, 1) }
    foreach ($letter in [char[]]'MNOPQRSTUVWXYZ') { if ($used -notcontains [string]$letter) { return "${letter}:" } }
    throw 'no free drive letter'
}

function Invoke-DiskPart([string[]]$Commands) {
    # diskpart instead of Get-Disk/Set-Disk: the Storage cmdlets can't see mounted VHDs here
    $script = Join-Path $env:TEMP "maple-diskpart-$PID.txt"
    Set-Content -Path $script -Value $Commands -Encoding ASCII
    try { return (& diskpart.exe /s $script) -join "`n" }
    finally { Remove-Item $script -ErrorAction SilentlyContinue }
}

function Set-DiskOnline([int]$Number) {
    # SAN policy can attach mounted VHDs offline/read-only, which hides their volumes
    Invoke-DiskPart @("select disk $Number", 'online disk noerr', 'attributes disk clear readonly noerr') | Out-Null
}

function Get-WindowsDrive([string]$VhdPath, [int]$TimeoutSec = 60) {
    # Mount, then watch for the new volumes the VHDX brings and find the one holding Windows.
    $before = (Get-VolumeMap).Keys
    Mount-VHD -Path $VhdPath
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $onlined = $false
    while ((Get-Date) -lt $deadline) {
        $number = (Get-VHD -Path $VhdPath).DiskNumber
        if (-not $onlined -and $null -ne $number) {
            Set-DiskOnline $number
            $onlined = $true
        }
        $map = Get-VolumeMap
        foreach ($volume in ($map.Keys | Where-Object { $before -notcontains $_ })) {
            $mounts = $map[$volume]
            if (-not $mounts) {
                $letter = Get-FreeDriveLetter
                & mountvol.exe $letter $volume | Out-Null
                $mounts = @("$letter\")
            }
            foreach ($root in $mounts) {
                if (Test-Path (Join-Path $root 'Windows\System32\config\SYSTEM')) { return $root }
            }
        }
        Start-Sleep -Seconds 2
    }
    $vhd = Get-VHD -Path $VhdPath
    $newVolumes = ((Get-VolumeMap).Keys | Where-Object { $before -notcontains $_ }) -join ', '
    $detail = ''
    if ($null -ne $vhd.DiskNumber) {
        $detail = Invoke-DiskPart @("select disk $($vhd.DiskNumber)", 'detail disk')
    }
    throw "no Windows volume in $VhdPath after ${TimeoutSec}s (attached=$($vhd.Attached) disk=$($vhd.DiskNumber) new volumes: $newVolumes)`n$detail"
}

function Set-OfflineRegistry([string]$Root) {
    $sys = 'HKLM\MAPLE_OFFLINE_SYS'
    $soft = 'HKLM\MAPLE_OFFLINE_SOFT'
    reg load $sys (Join-Path $Root 'Windows\System32\config\SYSTEM') | Out-Null
    reg load $soft (Join-Path $Root 'Windows\System32\config\SOFTWARE') | Out-Null
    try {
        $select = Get-ItemProperty 'Registry::HKEY_LOCAL_MACHINE\MAPLE_OFFLINE_SYS\Select'
        $cs = 'ControlSet{0:D3}' -f $select.Current
        reg add "$sys\$cs\Control\Terminal Server" /v fDenyTSConnections /t REG_DWORD /d 0 /f | Out-Null
        reg add "$sys\$cs\Services\TermService" /v Start /t REG_DWORD /d 2 /f | Out-Null
        reg add "$soft\Microsoft\Windows\CurrentVersion\RunOnce" /v MapleGuestFix /t REG_SZ /d $runOnceCmd /f | Out-Null
    }
    finally {
        [gc]::Collect()
        [gc]::WaitForPendingFinalizers()
        reg unload $soft | Out-Null
        reg unload $sys | Out-Null
    }
}

foreach ($vm in $VMName) {
    $vhd = (Get-VMHardDiskDrive -VMName $vm | Select-Object -First 1).Path
    if (-not $PSCmdlet.ShouldProcess("$vm ($vhd)", 'shut down, edit disk offline, start')) { continue }
    Stop-VMWithTimeout $vm
    $ok = $false
    try {
        $root = Get-WindowsDrive $vhd
        Write-Step $vm "mounted Windows volume at $root"
        $dest = Join-Path $root $guestDir
        New-Item -ItemType Directory -Force $dest | Out-Null
        Copy-Item $payload $dest -Force
        Set-OfflineRegistry $root
        Write-Step $vm 'copied fix scripts and set RDP + RunOnce'
        $ok = $true
    }
    catch {
        Write-Warning "[$vm] repair failed: $_"
    }
    finally {
        if ((Get-VHD -Path $vhd).Attached) { Dismount-VHD -Path $vhd }
        # always bring the VM back, repaired or not
        Start-VM -Name $vm
    }
    if ($ok) {
        Write-Step $vm 'started; the fix runs at the next autologon (log: C:\ProgramData\Maple\setup\guest-fix.log)'
    }
    else {
        Write-Step $vm 'started UNCHANGED (see warning above)'
    }
}
