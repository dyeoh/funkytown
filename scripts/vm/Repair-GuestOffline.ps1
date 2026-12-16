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
    [int]$ShutdownTimeoutSec = 120,
    # how long to wait for a guest that is still shutting down after that (e.g. installing
    # updates) and cannot be turned off
    [int]$ShutdownGraceSec = 900,
    # script (in scripts/vm) to run once, elevated, at the next autologon
    [ValidateSet('Invoke-GuestFix.ps1', 'Invoke-GuestDiag.ps1', 'Invoke-GuestInputFix.ps1', 'Invoke-GuestInstall.ps1', 'Invoke-GuestNewVm.ps1', 'Invoke-GuestAppSetup.ps1', 'Invoke-GuestDebloat.ps1', 'None')][string]$RunOnce = 'Invoke-GuestFix.ps1',
    # bot files (paths relative to -BotSource) to copy into C:unkytown on the guest
    [string[]]$BotFile = @(),
    [string]$BotSource = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
    # copy each -BotFile only if the guest's copy equals that file at one of these git refs
    # in -BotSource (line endings ignored), so an unexpected guest version is never overwritten
    [string[]]$BaseRef,
    # where to save guest copies of -BotFile that differ from -BaseRef (for review)
    [string]$ExportDir,
    # folders (relative to C:\funkytown on the guest) copied as they are to -ExportDir\<vm>\,
    # e.g. resources\routines: what was edited on the VM, to bring back into the repo
    [string[]]$ExportFolder = @(),
    # copy the -BotFile set only if EVERY file passes the -BaseRef check (files
    # that depend on each other, e.g. a caller and the function it now expects)
    [switch]$AllOrNothing,
    # host folders to mirror into the guest's bot folder, 'C:\host\path=relative\guest\path'
    # (e.g. the wheelhouse); the guest folder is replaced
    [string[]]$GuestFolder = @(),
    # our own pure-Python wheels (maple_*-py3-none-any.whl) to put into the guest's
    # environment while the VM is off: the package is replaced on disk, with no install
    # step on the guest that could race the bot's start
    [string[]]$GuestWheel = @(),
    # write build_stamp.json (version, commit, what was deployed) into the guest's bot
    # folder; the bot reports it in /version
    [switch]$WriteStamp,
    # put back the backups of an earlier deploy (its yyyyMMddHHmmss stamp, from the log
    # or the .bak-<stamp> files); copies nothing else
    [string]$Restore,
    # machine env vars to set on the guest, NAME=value (NAME= removes it)
    [string[]]$GuestEnv = @(),
    # e.g. '1920x1080': GPU-PV guests keep the UEFI GOP mode unless the VM video is pinned
    [ValidatePattern('^\d{3,4}x\d{3,4}$')][string]$Resolution,
    # fixed memory for the VM, set while it is off (GPU-PV needs fixed memory)
    [ValidateRange(2, 64)][int]$MemoryGB,
    # fixed page file on the guest's C:, from its next start. With less memory the automatic
    # page file can end up smaller than what the game reserves.
    [ValidateRange(1024, 65536)][int]$PageFileMb,
    # room that must stay free on the guest's C: beside the new page file
    [ValidateRange(1, 100)][int]$PageFileHeadroomGB = 5
)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$payload = @('Invoke-GuestFix.ps1', 'Invoke-GuestDiag.ps1', 'Invoke-GuestInputFix.ps1', 'Invoke-GuestInstall.ps1', 'Invoke-GuestNewVm.ps1', 'Invoke-GuestAppSetup.ps1', 'Invoke-GuestDebloat.ps1', 'guest_input_probe.py', 'Set-HeadlessDisplay.ps1') | ForEach-Object { Join-Path $here $_ }
$guestDir = 'ProgramData\Maple\setup'
$runOnceCmd = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File C:\ProgramData\Maple\setup\$RunOnce"

function Write-Step([string]$Vm, [string]$Message) { Write-Host "[$Vm] $Message" }

function Get-BaseBlobs([string]$Rel) {
    # blob ids of $Rel at each -BaseRef that has it (rev-parse --quiet: no stderr, so
    # ErrorActionPreference=Stop can't turn "not in this ref" into a terminating error)
    $gitRel = $Rel.Replace('\', '/')
    return @($BaseRef | ForEach-Object { & git -C $BotSource rev-parse --verify --quiet "${_}:$gitRel" } | Where-Object { $_ })
}

function Get-GuestBlobs([string]$Target) {
    # blob id of the guest file as-is and with CRLF -> LF (checkouts may use either);
    # byte-level, so no text decoding can mangle non-ASCII characters
    $bytes = [IO.File]::ReadAllBytes($Target)
    $latin1 = [Text.Encoding]::GetEncoding(28591)  # byte <-> char 1:1
    $lf = $latin1.GetBytes($latin1.GetString($bytes).Replace("`r`n", "`n"))
    $tmp = Join-Path $env:TEMP "maple-blob-$PID.bin"
    try {
        return @($bytes, $lf) | ForEach-Object {
            [IO.File]::WriteAllBytes($tmp, $_)
            (& git hash-object --no-filters $tmp).Trim()
        }
    }
    finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}

function Test-GuestFileAtBase([string]$Rel, [string]$Target) {
    if (-not $BaseRef) { return $true }
    $base = Get-BaseBlobs $Rel
    # a guest without the file is at base when some BaseRef lacks it too (a new file)
    if (-not (Test-Path $Target)) { return $base.Count -lt @($BaseRef).Count }
    return [bool](Get-GuestBlobs $Target | Where-Object { $base -contains $_ })
}

function Export-GuestFile([string]$Vm, [string]$Root, [string]$Rel) {
    # save the guest's copy for review when it is not the expected base version
    $target = Join-Path $Root (Join-Path 'funkytown' $Rel)
    if (-not $ExportDir -or -not (Test-Path $target)) { return }
    $out = Join-Path (Join-Path $ExportDir $Vm) $Rel
    New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
    Copy-Item $target $out -Force
    Write-Step $Vm "exported guest copy to $out"
}

function Export-GuestFolders([string]$Vm, [string]$Root) {
    # read-only on the guest: whole folders out to the host, compiled caches left behind
    foreach ($rel in $ExportFolder) {
        $source = Join-Path $Root (Join-Path 'funkytown' $rel)
        if (-not (Test-Path $source)) { Write-Warning "[$Vm] no $rel on the guest"; continue }
        if (-not $ExportDir) { throw '-ExportFolder needs -ExportDir' }
        $out = Join-Path (Join-Path $ExportDir $Vm) $rel
        New-Item -ItemType Directory -Force $out | Out-Null
        $files = @(Get-ChildItem -Path $source -Recurse -File | Where-Object { $_.FullName -notmatch '\\__pycache__\\' })
        foreach ($file in $files) {
            $target = Join-Path $out $file.FullName.Substring($source.Length).TrimStart('\')
            New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
            Copy-Item -LiteralPath $file.FullName -Destination $target -Force
        }
        Write-Step $Vm "exported $($files.Count) file(s) of $rel to $out"
    }
}

function Copy-GuestFolders([string]$Vm, [string]$Root) {
    # whole folders that are build outputs, not repository files (no base check applies)
    foreach ($pair in $GuestFolder) {
        $source, $rel = $pair -split '=', 2
        if (-not $rel -or -not (Test-Path $source)) { throw "-GuestFolder '$pair': want 'existing host folder=guest relative path'" }
        $target = Join-Path $Root (Join-Path 'funkytown' $rel)
        if (Test-Path $target) { Remove-Item -Recurse -Force $target }
        New-Item -ItemType Directory -Force $target | Out-Null
        Copy-Item -Path (Join-Path $source '*') -Destination $target -Recurse -Force
        $count = @(Get-ChildItem -Path $target -Recurse -File).Count
        Write-Step $Vm "copied folder $rel ($count files)"
    }
}

function Install-GuestWheels([string]$Vm, [string]$Root) {
    # A pure-Python wheel is a zip of the package folder and its .dist-info: unpacking it
    # into site-packages is the whole install. Third-party and compiled wheels are not
    # handled here (they may carry scripts or data): those go through Invoke-GuestInstall.
    if (-not $GuestWheel) { return }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $site = Join-Path $Root 'funkytown\.venv\Lib\site-packages'
    if (-not (Test-Path $site)) { throw "no environment at $site" }
    foreach ($wheel in $GuestWheel) {
        $file = Split-Path -Leaf $wheel
        if ($file -notmatch '^(maple_[a-z_]+)-[^-]+-py3-none-any\.whl$') { throw "-GuestWheel takes our own pure-Python wheels only, not $file" }
        $dist = $Matches[1]
        $zip = [System.IO.Compression.ZipFile]::OpenRead((Resolve-Path $wheel).Path)
        try { $tops = @($zip.Entries | ForEach-Object { ($_.FullName -split '/')[0] } | Sort-Object -Unique) }
        finally { $zip.Dispose() }
        $old = @($tops | ForEach-Object { Join-Path $site $_ }) + @(Get-ChildItem -Path $site -Directory -Filter "$dist-*.dist-info" | ForEach-Object { $_.FullName })
        foreach ($path in ($old | Sort-Object -Unique)) { if (Test-Path $path) { Remove-Item -Recurse -Force $path } }
        [System.IO.Compression.ZipFile]::ExtractToDirectory((Resolve-Path $wheel).Path, $site)
        Write-Step $Vm "installed wheel $file ($($tops -join ', '))"
    }
}

function Write-BuildStamp([string]$Vm, [string]$Root) {
    # what is on this VM, answerable from the bot's /version alone; always after a restore,
    # so the stamp never goes on describing files that were put back
    if (-not $WriteStamp -and -not $Restore) { return }
    $version = ((Select-String -Path (Join-Path $BotSource 'pyproject.toml') -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -Last 1).Matches.Groups[1].Value)
    $stamp = [ordered]@{
        version     = $version
        commit      = (& git -C $BotSource rev-parse --short HEAD).Trim()
        branch      = (& git -C $BotSource rev-parse --abbrev-ref HEAD).Trim()
        dirty       = [bool](& git -C $BotSource status --porcelain --untracked-files=no)
        deployed_at = (Get-Date).ToUniversalTime().ToString('o')
        lock_sha256 = (Get-FileHash -Algorithm SHA256 (Join-Path $BotSource 'uv.lock')).Hash.ToLower()
        files       = @($BotFile)
        folders     = @($GuestFolder | ForEach-Object { ($_ -split '=', 2)[1] })
        wheels      = @($GuestWheel | ForEach-Object { Split-Path -Leaf $_ })
        restored    = $Restore  # set when this run put back the files of that earlier deploy
    }
    $json = $stamp | ConvertTo-Json -Depth 3
    [System.IO.File]::WriteAllText((Join-Path $Root 'funkytown\build_stamp.json'), $json, (New-Object System.Text.UTF8Encoding($false)))
    Write-Step $Vm "wrote build stamp ($version @ $($stamp.commit))"
}

function Restore-BotFiles([string]$Vm, [string]$Root) {
    # every file an earlier deploy replaced has a copy beside it: <file>.bak-<stamp>
    $backups = @(Get-ChildItem -Path (Join-Path $Root 'funkytown') -Recurse -File -Filter "*.bak-$Restore")
    if (-not $backups) { throw "no backups with stamp $Restore on $Vm" }
    foreach ($backup in $backups) {
        $target = $backup.FullName.Substring(0, $backup.FullName.Length - ".bak-$Restore".Length)
        Copy-Item -LiteralPath $backup.FullName -Destination $target -Force
    }
    Write-Step $Vm "restored $($backups.Count) file(s) from the deploy of $Restore (files that deploy added are left in place)"
}

function Copy-BotFiles([string]$Vm, [string]$Root) {
    if (-not $BotFile) { return }
    if ($AllOrNothing) {
        # files that depend on each other must not land half-applied
        $refused = @($BotFile | Where-Object { -not (Test-GuestFileAtBase $_ (Join-Path $Root (Join-Path 'funkytown' $_))) })
        if ($refused) {
            Write-Warning "[$Vm] -AllOrNothing: $($refused -join ', ') differ from ${BaseRef}; copying NONE of the bot files"
            foreach ($rel in $refused) { Export-GuestFile $Vm $Root $rel }
            return
        }
    }
    $stamp = Get-Date -Format yyyyMMddHHmmss
    Write-Step $Vm "backups of this deploy carry the stamp $stamp (undo with -Restore $stamp)"
    $done = @()  # (target, backup or $null) of files already written, for rollback
    try {
        foreach ($rel in $BotFile) {
            $target = Join-Path $Root (Join-Path 'funkytown' $rel)
            if (-not (Test-GuestFileAtBase $rel $target)) {
                Write-Warning "[$Vm] $rel on guest differs from ${BaseRef}; NOT copied"
                Export-GuestFile $Vm $Root $rel
                continue
            }
            $backup = $null
            if (Test-Path $target) {
                $backup = "$target.bak-$stamp"
                Copy-Item $target $backup -Force
            }
            New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null  # new files may need new folders
            Copy-Item (Join-Path $BotSource $rel) $target -Force
            $done += , @($target, $backup)
            Write-Step $Vm "deployed bot file $rel"
        }
    }
    catch {
        if ($AllOrNothing) { Undo-BotFiles $Vm $done }
        throw
    }
}

function Undo-BotFiles([string]$Vm, [object[]]$Done) {
    # -AllOrNothing: a copy failed midway, so put back every file already written
    foreach ($entry in $Done) {
        $target, $backup = $entry
        if ($backup) { Copy-Item $backup $target -Force } else { Remove-Item $target -Force }
    }
    Write-Warning "[$Vm] rolled back $($Done.Count) bot file(s) after a failed copy"
}

function Stop-VMWithTimeout([string]$Vm) {
    if ((Get-VM $Vm).State -eq 'Off') { return }
    Write-Step $Vm 'shutting down guest'
    Stop-VM -Name $Vm -AsJob | Out-Null
    $deadline = (Get-Date).AddSeconds($ShutdownTimeoutSec)
    while ((Get-VM $Vm).State -ne 'Off' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3 }
    if ((Get-VM $Vm).State -eq 'Off') { return }
    Write-Step $Vm 'guest shutdown timed out; turning off'
    # a guest that installs updates while it shuts down refuses to be turned off: wait
    try { Stop-VM -Name $Vm -TurnOff -Force -ErrorAction Stop }
    catch { Write-Step $Vm "cannot be turned off while it is $((Get-VM $Vm).State); waiting for its shutdown to finish" }
    $deadline = (Get-Date).AddSeconds($ShutdownGraceSec)
    while ((Get-VM $Vm).State -ne 'Off' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 5 }
    if ((Get-VM $Vm).State -ne 'Off') { throw "$Vm is still $((Get-VM $Vm).State) after $($ShutdownTimeoutSec + $ShutdownGraceSec) s" }
}

function Start-VMWhenOff([string]$Vm) {
    # the VM must come back whatever happened: also when it is still shutting down
    $deadline = (Get-Date).AddSeconds($ShutdownGraceSec)
    while ((Get-VM $Vm).State -notin 'Off', 'Running' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 5 }
    if ((Get-VM $Vm).State -eq 'Off') { Start-VM -Name $Vm }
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

function Get-WindowsDrive([string]$VhdPath, [int]$TimeoutSec = 60) {
    # Mount, bring the disk online, then look at THIS disk's NTFS volumes (giving them a
    # letter if they have none) for the Windows registry hives.
    Mount-VHD -Path $VhdPath
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $onlined = $false
    $number = $null
    while ((Get-Date) -lt $deadline) {
        $number = (Get-VHD -Path $VhdPath).DiskNumber
        if ($null -eq $number) { Start-Sleep -Seconds 2; continue }
        if (-not $onlined) { Set-DiskOnline $number; $onlined = $true }
        foreach ($vol in (Get-DiskVolumes $number | Where-Object Fs -eq 'NTFS')) {
            if (-not $vol.Letter) {
                Invoke-DiskPart @("select volume $($vol.Volume)", 'assign') | Out-Null
                continue  # re-read letters next pass
            }
            $root = "$($vol.Letter):\"
            if (Test-Path (Join-Path $root 'Windows\System32\config\SYSTEM')) { return $root }
        }
        Start-Sleep -Seconds 2
    }
    $detail = ''
    if ($null -ne $number) { $detail = Invoke-DiskPart @("select disk $number", 'detail disk') }
    throw "no Windows volume in $VhdPath after ${TimeoutSec}s (disk=$number)`n$detail"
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
        foreach ($pair in $GuestEnv) {
            # machine-wide env var, seen by the bot after this boot (e.g. FUNKYTOWN_WALKER=closed_loop)
            $name, $value = $pair -split '=', 2
            $envKey = "$sys\$cs\Control\Session Manager\Environment"
            if ($value) { reg add $envKey /v $name /t REG_SZ /d $value /f | Out-Null }
            elseif (Get-ItemProperty -LiteralPath "Registry::$($envKey -replace '^HKLM', 'HKEY_LOCAL_MACHINE')" -Name $name -ErrorAction SilentlyContinue) {
                reg delete $envKey /v $name /f | Out-Null  # only if set: reg.exe failing is fatal under Stop
            }
        }
        if ($PageFileMb) {
            $memoryKey = "$sys\$cs\Control\Session Manager\Memory Management"
            reg add $memoryKey /v PagingFiles /t REG_MULTI_SZ /d "C:\pagefile.sys $PageFileMb $PageFileMb" /f | Out-Null
        }
        if ($RunOnce -ne 'None') { reg add "$soft\Microsoft\Windows\CurrentVersion\RunOnce" /v "Maple-$($RunOnce -replace '\.ps1$','')" /t REG_SZ /d $runOnceCmd /f | Out-Null }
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
    $ok = $false
    try {
        # inside the try: if the shutdown fails, the finally below still starts the VM
        Stop-VMWithTimeout $vm
        if ($Resolution) {
            $w, $h = $Resolution -split 'x'
            Set-VMVideo -VMName $vm -ResolutionType Single -HorizontalResolution ([int]$w) -VerticalResolution ([int]$h)
            Write-Step $vm "video pinned to $Resolution"
        }
        $root = Get-WindowsDrive $vhd
        Write-Step $vm "mounted Windows volume at $root"
        $dest = Join-Path $root $guestDir
        New-Item -ItemType Directory -Force $dest | Out-Null
        Copy-Item $payload $dest -Force
        Export-GuestFolders $vm $root
        if ($Restore) {
            Restore-BotFiles $vm $root
        }
        else {
            Copy-GuestFolders $vm $root
            Install-GuestWheels $vm $root
            Copy-BotFiles $vm $root
        }
        Write-BuildStamp $vm $root
        if ($PageFileMb) {
            # a page file that does not fit makes Windows fall back to a temporary one
            $existing = Get-Item -LiteralPath (Join-Path $root 'pagefile.sys') -Force -ErrorAction SilentlyContinue
            $existingBytes = 0
            if ($existing) { $existingBytes = $existing.Length }
            $freeBytes = (New-Object IO.DriveInfo ($root.Substring(0, 1))).AvailableFreeSpace
            $neededBytes = $PageFileMb * 1MB + $PageFileHeadroomGB * 1GB
            Write-Step $vm ('guest volume: {0:N1} GB free, page file now {1:N1} GB' -f ($freeBytes / 1GB), ($existingBytes / 1GB))
            if ($freeBytes + $existingBytes -lt $neededBytes) {
                throw ('not enough room on the guest for a {0} MB page file ({1:N1} GB free, {2:N1} GB page file now)' -f $PageFileMb, ($freeBytes / 1GB), ($existingBytes / 1GB))
            }
        }
        Set-OfflineRegistry $root
        if ($PageFileMb) { Write-Step $vm "page file fixed at $PageFileMb MB from this start" }
        if ($MemoryGB) {
            # after the disk edits: a failed repair starts the VM with the memory it had
            Set-VMMemory -VMName $vm -DynamicMemoryEnabled $false -StartupBytes ($MemoryGB * 1GB)
            Write-Step $vm "memory fixed at $MemoryGB GB"
        }
        Write-Step $vm "copied fix scripts and set RDP + RunOnce ($RunOnce)"
        $ok = $true
    }
    catch {
        Write-Warning "[$vm] repair failed: $_"
    }
    finally {
        if ((Get-VHD -Path $vhd).Attached) { Dismount-VHD -Path $vhd }
        # always bring the VM back, repaired or not
        Start-VMWhenOff $vm
    }
    if ($ok) {
        Write-Step $vm 'started; the fix runs at the next autologon (log: C:\ProgramData\Maple\setup\guest-fix.log)'
    }
    else {
        Write-Step $vm 'started UNCHANGED (see warning above)'
    }
}
