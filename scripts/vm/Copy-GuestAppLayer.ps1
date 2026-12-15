#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Copy the bot, its Python and the game from one game VM's disk to another's, offline.

.DESCRIPTION
    Run on the Hyper-V HOST from an elevated PowerShell. -From is shut down and its disk
    opened READ-ONLY; -To must already be off. Both guests use the same paths and the
    same account name, so what runs on -From runs on -To.

    Copied to the same place on -To:
      C:\funkytown          the bot and its .venv, without per-VM state (-BotExcludeDir)
      the Python the .venv points at (home in .venv\pyvenv.cfg), and uv.exe
      the folder holding the game's exe (found by name near the disk's root)
    Written for the one-time guest script Invoke-GuestAppSetup.ps1 to use:
      C:\ProgramData\Maple\setup\Funkytown.task.xml   -From's bot start task
      C:\ProgramData\Maple\setup\Interception\        the input driver's installer (from the host)
      C:\funkytown\.settings\config.json              only the -SettingsKey parts of -From's
                                                      file; never logins, presets or devices
    Reported to -ReportDir on the host: what fills -From's disk, the programs installed
    on each guest, and the environment variables -From's bot sees.

    -From is started again at the end unless -LeaveFromOff is given (for a deploy to it
    in the same shutdown). -To is left off: Repair-GuestOffline.ps1 starts it with
    -RunOnce Invoke-GuestAppSetup.ps1.

.EXAMPLE
    .\Copy-GuestAppLayer.ps1 -From Maple2 -To Maple3 -ReportDir C:\temp\maple3
.EXAMPLE
    .\Copy-GuestAppLayer.ps1 -From Maple3 -ProbeOnly -ReportDir C:\temp\probe   # look only
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$From,
    [string]$To,
    [Parameter(Mandatory)][string]$ReportDir,
    [string]$Account = 'funkytown',
    # per-VM state and things that are rebuilt: never copied
    [string[]]$BotExcludeDir = @('.settings', 'logs', '__pycache__', '.git', '.pytest_cache', '.deploy_backup'),
    [string[]]$BotExcludeFile = @('*.log', '*.pyc', '.update_pending', '.env', '.env.*'),
    [string]$GameExe = 'MapleStory.exe',
    [string]$InterceptionBundle = (Join-Path $env:USERPROFILE 'Downloads\InterceptionBundle\Interception'),
    # parts of -From's config.json that are the same on every VM
    [string[]]$SettingsKey = @('api_server', 'rune_solver', 'updater'),
    [int]$ShutdownTimeoutSec = 120,
    [switch]$LeaveFromOff,
    # mount -From read-only, write the reports, copy nothing
    [switch]$ProbeOnly
)

$ErrorActionPreference = 'Stop'
$GameSearchDepth = 6
$SizeReportTop = 12
$SetupDir = 'ProgramData\Maple\setup'

function Write-Step([string]$Message) { Write-Host "[$From -> $To] $Message" }

# --- disk helpers (the same method as Repair-GuestOffline.ps1) -------------------------
function Invoke-DiskPart([string[]]$Commands) {
    # diskpart instead of Get-Disk/Set-Disk: the Storage cmdlets can't see mounted VHDs here
    $script = Join-Path $env:TEMP "maple-diskpart-$PID.txt"
    Set-Content -Path $script -Value $Commands -Encoding ASCII
    try { return (& diskpart.exe /s $script) -join "`n" }
    finally { Remove-Item $script -ErrorAction SilentlyContinue }
}

function Get-DiskVolumes([int]$Number) {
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
    # mount, bring the disk online, and return the root of its Windows volume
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
                continue
            }
            $root = "$($volume.Letter):\"
            if (Test-Path (Join-Path $root 'Windows\System32\config\SYSTEM')) { return $root }
        }
        Start-Sleep -Seconds 2
    }
    throw "no Windows volume in $VhdPath after ${TimeoutSec}s (disk=$number)"
}

function Stop-VMWithTimeout([string]$Vm) {
    if ((Get-VM $Vm).State -eq 'Off') { return }
    Write-Step "shutting down $Vm"
    Stop-VM -Name $Vm -AsJob | Out-Null
    $deadline = (Get-Date).AddSeconds($ShutdownTimeoutSec)
    while ((Get-VM $Vm).State -ne 'Off' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3 }
    if ((Get-VM $Vm).State -ne 'Off') {
        Write-Step "$Vm did not shut down in time; turning off"
        Stop-VM -Name $Vm -TurnOff -Force
    }
}

# --- copy and report helpers -----------------------------------------------------------
function Copy-Tree([string]$Source, [string]$Target, [string[]]$ExcludeDir = @(), [string[]]$ExcludeFile = @()) {
    # /E whole tree, /COPY:DAT no ACLs (they name the other guest's accounts),
    # /XJ no junctions, /R:1 /W:1 no long retries on a read-only source
    $arguments = @($Source, $Target, '/E', '/COPY:DAT', '/DCOPY:DAT', '/XJ', '/R:1', '/W:1', '/MT:16', '/NFL', '/NDL', '/NJH', '/NP')
    if ($ExcludeDir.Count -gt 0) { $arguments += '/XD'; $arguments += $ExcludeDir }
    if ($ExcludeFile.Count -gt 0) { $arguments += '/XF'; $arguments += $ExcludeFile }
    $summary = & robocopy @arguments
    if ($LASTEXITCODE -ge 8) { throw "copy of $Source failed (robocopy $LASTEXITCODE)`n$($summary -join "`n")" }
    $bytes = ($summary | Where-Object { $_ -match '^\s*Bytes\s*:' }) -join ' '
    Write-Step "copied $Source -> $Target ($($bytes.Trim()))"
}

function Get-TreeBytes([string]$Path) {
    # robocopy in list mode: far faster than Get-ChildItem on hundreds of thousands of files
    $summary = & robocopy $Path 'NUL' /L /E /XJ /BYTES /R:0 /W:0 /NFL /NDL /NJH /NP
    $line = $summary | Where-Object { $_ -match '^\s*Bytes\s*:\s*(\d+)' } | Select-Object -First 1
    if ($line -and $line -match '^\s*Bytes\s*:\s*(\d+)') { return [long]$Matches[1] }
    return 0
}

function Write-SizeReport([string]$Root, [string]$Vm) {
    # what fills the disk: the root's folders, then one level into the largest ones
    $lines = @("Disk use on $Vm, largest first (GB)")
    $top = @(Get-ChildItem $Root -Directory -Force -ErrorAction SilentlyContinue | ForEach-Object {
            [pscustomobject]@{ Path = $_.FullName; Bytes = (Get-TreeBytes $_.FullName) }
        } | Sort-Object Bytes -Descending | Select-Object -First $SizeReportTop)
    foreach ($folder in $top) {
        $lines += ('{0,8:N1}  {1}' -f ($folder.Bytes / 1GB), $folder.Path.Substring($Root.Length))
    }
    foreach ($folder in ($top | Select-Object -First 3)) {
        $lines += ''
        $lines += "Inside $($folder.Path.Substring($Root.Length)):"
        $inner = @(Get-ChildItem $folder.Path -Directory -Force -ErrorAction SilentlyContinue | ForEach-Object {
                [pscustomobject]@{ Path = $_.FullName; Bytes = (Get-TreeBytes $_.FullName) }
            } | Sort-Object Bytes -Descending | Select-Object -First $SizeReportTop)
        foreach ($item in $inner) {
            $lines += ('{0,8:N1}  {1}' -f ($item.Bytes / 1GB), $item.Path.Substring($Root.Length))
        }
    }
    $files = @(Get-ChildItem $Root -File -Force -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 5)
    $lines += ''
    $lines += 'Largest files in the root:'
    foreach ($file in $files) { $lines += ('{0,8:N1}  {1}' -f ($file.Length / 1GB), $file.Name) }
    $out = Join-Path $ReportDir "$Vm-disk-use.txt"
    Set-Content -Path $out -Value $lines -Encoding UTF8
    Write-Step "disk use of $Vm written to $out"
}

function Write-RegistryReport([string]$Root, [string]$Vm) {
    # installed programs and machine environment, read from COPIES of the hives so the
    # guest's own files are never opened for writing
    $work = Join-Path $env:TEMP "maple-hives-$PID"
    New-Item -ItemType Directory -Force $work | Out-Null
    $lines = @()
    try {
        Copy-Item (Join-Path $Root 'Windows\System32\config\SOFTWARE') (Join-Path $work 'SOFTWARE')
        Copy-Item (Join-Path $Root 'Windows\System32\config\SYSTEM') (Join-Path $work 'SYSTEM')
        reg load 'HKLM\MAPLE_REPORT_SOFT' (Join-Path $work 'SOFTWARE') | Out-Null
        reg load 'HKLM\MAPLE_REPORT_SYS' (Join-Path $work 'SYSTEM') | Out-Null
        try {
            $lines += "Programs installed on $Vm"
            foreach ($view in 'Microsoft\Windows\CurrentVersion\Uninstall', 'WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall') {
                $key = "Registry::HKEY_LOCAL_MACHINE\MAPLE_REPORT_SOFT\$view"
                if (-not (Test-Path $key)) { continue }
                Get-ChildItem $key | ForEach-Object { Get-ItemProperty $_.PSPath } | Where-Object DisplayName |
                    Sort-Object DisplayName | ForEach-Object { $lines += "  $($_.DisplayName)  $($_.DisplayVersion)" }
            }
            $select = Get-ItemProperty 'Registry::HKEY_LOCAL_MACHINE\MAPLE_REPORT_SYS\Select'
            $controlSet = 'ControlSet{0:D3}' -f $select.Current
            $environment = Get-ItemProperty "Registry::HKEY_LOCAL_MACHINE\MAPLE_REPORT_SYS\$controlSet\Control\Session Manager\Environment"
            $lines += ''
            $lines += "Machine environment variables on $Vm (bot-related)"
            foreach ($property in $environment.PSObject.Properties) {
                if ($property.Name -match '^(FUNKYTOWN|RUNE|PYTHON|PERFORMANCE|MAPLE)') { $lines += "  $($property.Name)=$($property.Value)" }
            }
            $memory = Get-ItemProperty "Registry::HKEY_LOCAL_MACHINE\MAPLE_REPORT_SYS\$controlSet\Control\Session Manager\Memory Management"
            $lines += ''
            $lines += "Page file setting on ${Vm}: $($memory.PagingFiles -join ' | ')"
        }
        finally {
            # the registry provider can hold a handle past one collection; and one failed
            # unload must not skip the other
            foreach ($pass in 1, 2) {
                [gc]::Collect()
                [gc]::WaitForPendingFinalizers()
            }
            foreach ($hive in 'HKLM\MAPLE_REPORT_SOFT', 'HKLM\MAPLE_REPORT_SYS') {
                & cmd.exe /c "reg unload $hive >nul 2>&1"
                if ($LASTEXITCODE -ne 0) { Write-Warning "could not unload $hive; unload it by hand with: reg unload $hive" }
            }
        }
    }
    finally {
        Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    }
    $out = Join-Path $ReportDir "$Vm-programs.txt"
    Set-Content -Path $out -Value $lines -Encoding UTF8
    Write-Step "programs and environment of $Vm written to $out"
}

function Invoke-Report([string]$What, [scriptblock]$Body) {
    # reports are for reading afterwards: a failed one must not stop the copy
    try { & $Body }
    catch { Write-Warning "report '$What' failed: $($_.Exception.Message)" }
}

function Find-GameFolder([string]$Root) {
    $skip = @('Windows', '$Recycle.Bin', 'System Volume Information', 'ProgramData', 'Users', 'funkytown')
    $found = @()
    foreach ($folder in (Get-ChildItem $Root -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $skip -notcontains $_.Name })) {
        $found += @(Get-ChildItem $folder.FullName -Recurse -Depth $GameSearchDepth -Filter $GameExe -File -ErrorAction SilentlyContinue)
    }
    if ($found.Count -eq 0) { return $null }
    foreach ($exe in $found) { Write-Step "game exe: $($exe.FullName) ($($exe.LastWriteTime))" }
    return ($found | Sort-Object LastWriteTime -Descending | Select-Object -First 1).DirectoryName
}

function Get-VenvHome([string]$Root) {
    # the folder of the Python the bot's .venv was made from, as a path on this mount
    $config = Join-Path $Root 'funkytown\.venv\pyvenv.cfg'
    if (-not (Test-Path $config)) { throw "no .venv on ${From}: $config" }
    $line = Get-Content $config | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1
    if (-not $line) { throw "no 'home' in $config" }
    $guestPath = ($line -split '=', 2)[1].Trim()
    if ($guestPath -notmatch '^[Cc]:\\') { throw "the .venv's Python is not on the guest's C: ($guestPath)" }
    Write-Step ".venv uses the Python in $guestPath"
    return $guestPath.Substring(3)
}

function Copy-SharedSettings([string]$FromRoot, [string]$ToRoot) {
    $source = Join-Path $FromRoot 'funkytown\.settings\config.json'
    $target = Join-Path $ToRoot 'funkytown\.settings\config.json'
    if (-not (Test-Path $source)) { Write-Step "no config.json on $From; $To starts with the bot's defaults"; return }
    if (Test-Path $target) { Write-Step "$To already has a config.json; left as it is"; return }
    $all = Get-Content $source -Raw | ConvertFrom-Json
    $shared = [ordered]@{}
    foreach ($key in $SettingsKey) {
        if ($all.PSObject.Properties.Name -contains $key) { $shared[$key] = $all.$key }
    }
    New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
    [IO.File]::WriteAllText($target, ($shared | ConvertTo-Json -Depth 8), (New-Object Text.UTF8Encoding($false)))
    Write-Step "config.json on $To holds: $($shared.Keys -join ', ') (no logins, presets or devices)"
}

# --- run ---------------------------------------------------------------------------------
if (-not $ProbeOnly) {
    if (-not $To) { throw '-To is needed unless -ProbeOnly is given' }
    if ($To -eq $From) { throw '-From and -To are the same VM' }
    if ((Get-VM $To).State -ne 'Off') { throw "$To must be off" }
    if (-not (Test-Path (Join-Path $InterceptionBundle 'command line installer\install-interception.exe'))) {
        throw "no Interception installer under $InterceptionBundle"
    }
}
New-Item -ItemType Directory -Force $ReportDir | Out-Null
$fromVhd = (Get-VMHardDiskDrive -VMName $From | Select-Object -First 1).Path
$toVhd = $null
if (-not $ProbeOnly) { $toVhd = (Get-VMHardDiskDrive -VMName $To | Select-Object -First 1).Path }
$fromWasRunning = (Get-VM $From).State -ne 'Off'
$ok = $false

Stop-VMWithTimeout $From
try {
    $fromRoot = Mount-WindowsDrive $fromVhd $true
    Write-Step "$From mounted read-only at $fromRoot"
    Invoke-Report "$From programs" { Write-RegistryReport $fromRoot $From }
    $taskFile = Join-Path $fromRoot 'Windows\System32\Tasks\Funkytown'
    if (Test-Path $taskFile) { Copy-Item $taskFile (Join-Path $ReportDir "$From-Funkytown.task.xml") -Force }
    $gameFolder = Find-GameFolder $fromRoot

    if (-not $ProbeOnly) {
        $toRoot = Mount-WindowsDrive $toVhd $false
        Write-Step "$To mounted at $toRoot"
        Invoke-Report "$To programs" { Write-RegistryReport $toRoot $To }

        Copy-Tree (Join-Path $fromRoot 'funkytown') (Join-Path $toRoot 'funkytown') $BotExcludeDir $BotExcludeFile
        $pythonHome = Get-VenvHome $fromRoot
        Copy-Tree (Join-Path $fromRoot $pythonHome) (Join-Path $toRoot $pythonHome)
        $uvFolder = "Users\$Account\.local\bin"
        if (Test-Path (Join-Path $fromRoot $uvFolder)) { Copy-Tree (Join-Path $fromRoot $uvFolder) (Join-Path $toRoot $uvFolder) }

        if (-not $gameFolder) { throw "no $GameExe found on $From" }
        Copy-Tree $gameFolder (Join-Path $toRoot $gameFolder.Substring($fromRoot.Length))

        $setup = Join-Path $toRoot $SetupDir
        New-Item -ItemType Directory -Force $setup | Out-Null
        if (-not (Test-Path $taskFile)) { throw "no 'Funkytown' task on $From" }
        Copy-Item $taskFile (Join-Path $setup 'Funkytown.task.xml') -Force
        Copy-Tree $InterceptionBundle (Join-Path $setup 'Interception')
        Copy-SharedSettings $fromRoot $toRoot
    }

    # last: it only reads, and the copy matters more if time runs short
    Invoke-Report "$From disk use" { Write-SizeReport $fromRoot $From }
    $ok = $true
}
finally {
    foreach ($vhd in $fromVhd, $toVhd) {
        if ($vhd -and (Get-VHD -Path $vhd).Attached) { Dismount-VHD -Path $vhd }
    }
    if ($fromWasRunning -and -not $LeaveFromOff) {
        Start-VM -Name $From
        Write-Step "$From started again"
    }
    elseif ($fromWasRunning) {
        Write-Step "$From left off, as asked"
    }
}
if ($ok) { Write-Step 'done' }
$global:LASTEXITCODE = 0
