<#
.SYNOPSIS
    Helpers for working on a game VM's disk from the host while the VM is off.

.DESCRIPTION
    Dot-source this file from an elevated script. Repair-GuestOffline.ps1 has its own
    copies of the first functions and is left as it is: it is the proven deploy path.
#>

function Invoke-DiskPart([string[]]$Commands) {
    # diskpart instead of Get-Disk/Set-Disk: the Storage cmdlets can't see mounted VHDs here
    $script = Join-Path $env:TEMP "maple-diskpart-$PID.txt"
    Set-Content -Path $script -Value $Commands -Encoding ASCII
    try { return (& diskpart.exe /s $script) -join "`n" }
    finally { Remove-Item $script -ErrorAction SilentlyContinue }
}

function Get-DiskVolumes([int]$Number) {
    # [pscustomobject]@{Volume; Letter; Fs} for each volume diskpart lists on this disk
    $detail = Invoke-DiskPart @("select disk $Number", 'detail disk')
    $volumes = @()
    foreach ($line in ($detail -split "`n")) {
        if ($line -match '^\s*Volume\s+(\d+)\s+([A-Z])?\s+.*?\b(NTFS|FAT32|ReFS|RAW)\b') {
            $volumes += [pscustomobject]@{ Volume = [int]$Matches[1]; Letter = $Matches[2]; Fs = $Matches[3] }
        }
    }
    return $volumes
}

function Mount-WindowsDrive([string]$VhdPath, [bool]$ReadOnly, [int]$TimeoutSec = 60) {
    # mount, bring the disk online, and return the root of its Windows volume ('E:\')
    Mount-VHD -Path $VhdPath -ReadOnly:$ReadOnly
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $onlined = $false
    $number = $null
    while ((Get-Date) -lt $deadline) {
        $number = (Get-VHD -Path $VhdPath).DiskNumber
        if ($null -eq $number) { Start-Sleep -Seconds 2; continue }
        if (-not $onlined) {
            $commands = @("select disk $number", 'online disk noerr')
            # a read-only mount keeps the disk's read-only attribute
            if (-not $ReadOnly) { $commands += 'attributes disk clear readonly noerr' }
            Invoke-DiskPart $commands | Out-Null
            $onlined = $true
        }
        foreach ($volume in (Get-DiskVolumes $number | Where-Object Fs -eq 'NTFS')) {
            if (-not $volume.Letter) {
                Invoke-DiskPart @("select volume $($volume.Volume)", 'assign') | Out-Null
                continue  # re-read letters next pass
            }
            $root = "$($volume.Letter):\"
            if (Test-Path (Join-Path $root 'Windows\System32\config\SYSTEM')) { return $root }
        }
        Start-Sleep -Seconds 2
    }
    throw "no Windows volume in $VhdPath after ${TimeoutSec}s (disk=$number)"
}

function Stop-VMWithTimeout([string]$Vm, [int]$TimeoutSec = 120, [int]$GraceSec = 900) {
    # Guest shutdown, then turn off. A guest that installs updates while it shuts down
    # can take many minutes and refuses to be turned off meanwhile: wait for it
    # (-GraceSec) and never leave without knowing the VM is off.
    if ((Get-VM $Vm).State -eq 'Off') { return }
    Write-Host "[$Vm] shutting down guest"
    Stop-VM -Name $Vm -AsJob | Out-Null
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-VM $Vm).State -ne 'Off' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3 }
    if ((Get-VM $Vm).State -eq 'Off') { return }
    Write-Host "[$Vm] guest shutdown timed out; turning off"
    try { Stop-VM -Name $Vm -TurnOff -Force -ErrorAction Stop }
    catch { Write-Host "[$Vm] cannot be turned off while it is $((Get-VM $Vm).State); waiting for its shutdown to finish" }
    $deadline = (Get-Date).AddSeconds($GraceSec)
    while ((Get-VM $Vm).State -ne 'Off' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 5 }
    if ((Get-VM $Vm).State -ne 'Off') { throw "$Vm is still $((Get-VM $Vm).State) after $($TimeoutSec + $GraceSec) s" }
}

function Start-VMWhenOff([string]$Vm, [int]$WaitSec = 900) {
    # start a VM that is off, or that is still on its way there
    $deadline = (Get-Date).AddSeconds($WaitSec)
    while ((Get-VM $Vm).State -notin 'Off', 'Running' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 5 }
    if ((Get-VM $Vm).State -eq 'Off') { Start-VM -Name $Vm }
    return (Get-VM $Vm).State
}

function Get-VolumeFreeGB([string]$Root) {
    # DriveInfo, not Get-Volume: see Invoke-DiskPart
    return (New-Object IO.DriveInfo ($Root.Substring(0, 1))).AvailableFreeSpace / 1GB
}

function Get-VolumeSizeGB([string]$Root) {
    return (New-Object IO.DriveInfo ($Root.Substring(0, 1))).TotalSize / 1GB
}

function Expand-WindowsVolume([string]$Root) {
    # after Resize-VHD: grow the mounted Windows volume into the new space behind it.
    # Returns the volume's size in GB; the caller checks that it grew.
    Invoke-DiskPart @("select volume $($Root.Substring(0, 1))", 'extend') | Out-Null
    return Get-VolumeSizeGB $Root
}

function Copy-Tree([string]$Source, [string]$Target, [string[]]$ExcludeDir = @(), [string[]]$ExcludeFile = @()) {
    # /E whole tree, /COPY:DAT no ACLs (they name another machine's accounts),
    # /XJ no junctions, /R:1 /W:1 no long retries
    $arguments = @($Source, $Target, '/E', '/COPY:DAT', '/DCOPY:DAT', '/XJ', '/R:1', '/W:1', '/MT:16', '/NFL', '/NDL', '/NJH', '/NP')
    if ($ExcludeDir.Count -gt 0) { $arguments += '/XD'; $arguments += $ExcludeDir }
    if ($ExcludeFile.Count -gt 0) { $arguments += '/XF'; $arguments += $ExcludeFile }
    $summary = & robocopy @arguments
    if ($LASTEXITCODE -ge 8) { throw "copy of $Source failed (robocopy $LASTEXITCODE)`n$($summary -join "`n")" }
    $bytes = ($summary | Where-Object { $_ -match '^\s*Bytes\s*:' }) -join ' '
    Write-Host "copied $Source -> $Target ($($bytes.Trim()))"
    $global:LASTEXITCODE = 0
}

function Get-TreeBytes([string]$Path, [string[]]$ExcludeDir = @(), [string[]]$ExcludeFile = @()) {
    # robocopy in list mode: far faster than Get-ChildItem on hundreds of thousands of files
    $arguments = @($Path, 'NUL', '/L', '/E', '/XJ', '/BYTES', '/R:0', '/W:0', '/NFL', '/NDL', '/NJH', '/NP')
    if ($ExcludeDir.Count -gt 0) { $arguments += '/XD'; $arguments += $ExcludeDir }
    if ($ExcludeFile.Count -gt 0) { $arguments += '/XF'; $arguments += $ExcludeFile }
    $summary = & robocopy @arguments
    $global:LASTEXITCODE = 0
    $line = $summary | Where-Object { $_ -match '^\s*Bytes\s*:\s*(\d+)' } | Select-Object -First 1
    if ($line -and $line -match '^\s*Bytes\s*:\s*(\d+)') { return [long]$Matches[1] }
    return 0
}

function Get-DiskPartitions([int]$Number) {
    # [pscustomobject]@{Partition; Type; SizeMb; OffsetMb} in disk order
    $toMb = @{ B = 1 / 1MB; KB = 1 / 1KB; MB = 1; GB = 1KB }
    $text = Invoke-DiskPart @("select disk $Number", 'list partition')
    $partitions = @()
    foreach ($line in ($text -split "`n")) {
        if ($line -match '^\s*Partition\s+(\d+)\s+(\S+)\s+(\d+)\s+(B|KB|MB|GB)\s+(\d+)\s+(B|KB|MB|GB)') {
            $partitions += [pscustomobject]@{
                Partition = [int]$Matches[1]
                Type      = $Matches[2]
                SizeMb    = [double]$Matches[3] * $toMb[$Matches[4]]
                OffsetMb  = [double]$Matches[5] * $toMb[$Matches[6]]
            }
        }
    }
    return $partitions
}

function Get-PartitionLayout([string]$VhdPath) {
    # one line for messages: 'System 260 MB, Reserved 16 MB, Primary 101376 MB, Recovery 750 MB'
    $number = (Get-VHD -Path $VhdPath).DiskNumber
    return (@(Get-DiskPartitions $number) | ForEach-Object { '{0} {1:N0} MB' -f $_.Type, $_.SizeMb }) -join ', '
}

function Remove-RecoveryPartition([string]$VhdPath, [string]$Root, [int]$MaxRecoveryMb = 2048) {
    # Windows Setup puts a small recovery partition right behind the Windows volume, which
    # then cannot grow. This saves the recovery image onto the Windows volume (where
    # 'reagentc /enable' on the guest finds it) and deletes that partition.
    # Only for the layout System, Reserved, Primary, Recovery; anything else is refused.
    $number = (Get-VHD -Path $VhdPath).DiskNumber
    $partitions = @(Get-DiskPartitions $number)
    $layout = Get-PartitionLayout $VhdPath
    if ((($partitions | ForEach-Object { $_.Type }) -join ',') -ne 'System,Reserved,Primary,Recovery') {
        throw "unexpected partition layout ($layout): nothing changed"
    }
    $recovery = $partitions[3]
    if ($recovery.SizeMb -gt $MaxRecoveryMb) { throw "the recovery partition is $([int]$recovery.SizeMb) MB, more than expected: nothing changed" }

    $used = [IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name.Substring(0, 1) }
    $letter = 'Z', 'Y', 'X', 'W', 'V', 'U', 'T' | Where-Object { $used -notcontains $_ } | Select-Object -First 1
    if (-not $letter) { throw 'no free drive letter for the recovery partition' }
    $select = @("select disk $number", "select partition $($recovery.Partition)")
    Invoke-DiskPart ($select + "assign letter=$letter") | Out-Null
    $target = Join-Path $Root 'Windows\System32\Recovery'
    try {
        $source = "${letter}:\Recovery\WindowsRE"
        if (-not (Test-Path $source)) { throw "no Recovery\WindowsRE on the recovery partition ($layout): nothing changed" }
        New-Item -ItemType Directory -Force $target | Out-Null
        foreach ($file in (Get-ChildItem $source -Force -File)) {
            # the guest's own ReAgent.xml stays; only what is missing is added
            $copy = Join-Path $target $file.Name
            if (-not (Test-Path -LiteralPath $copy)) { Copy-Item -LiteralPath $file.FullName -Destination $copy -Force }
        }
    }
    finally {
        Invoke-DiskPart ($select + "remove letter=$letter noerr") | Out-Null
    }
    if (-not (Get-ChildItem $target -Force -Filter 'Winre.wim')) { throw 'the recovery image was not saved to the Windows volume: nothing deleted' }

    Invoke-DiskPart ($select + 'delete partition override') | Out-Null
    $after = Get-PartitionLayout $VhdPath
    if (@(Get-DiskPartitions $number).Count -ne 3) { throw "the recovery partition is still there ($after)" }
    return "recovery partition removed, its image saved to Windows\System32\Recovery (was: $layout; now: $after)"
}
