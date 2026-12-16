<#
.SYNOPSIS
    One-time setup of the bot on a new game VM (launched elevated by HKLM RunOnce).

.DESCRIPTION
    Runs after Copy-GuestAppLayer.ps1 put the bot, its Python and the game on this VM's
    disk (Repair-GuestOffline.ps1 -RunOnce Invoke-GuestAppSetup.ps1). Downloads nothing.
      1. Installs the Interception keyboard/mouse filter driver from
         C:\ProgramData\Maple\setup\Interception, unless it is already installed.
      2. Installs the Microsoft Visual C++ runtime from C:\ProgramData\Maple\setup\runtimes
         (the host's own cached packages), if the VM does not have it.
      3. Registers the 'Funkytown' task that starts the bot at logon, with the same
         command as on the VM the bot was copied from (Funkytown.task.xml), for this
         VM's own account.
      4. Imports the bot's compiled packages with the bot's Python, to catch a missing
         runtime before anyone needs the bot.
      5. Restarts the VM: the driver loads at start, and the task starts the bot.
    The result goes to the host through the Hyper-V key-value exchange
    (scripts/vm/Get-GuestSetupState.ps1) and to C:\ProgramData\Maple\setup\app-setup.log.
#>
$ErrorActionPreference = 'Continue'
$setup = Join-Path $env:ProgramData 'Maple\setup'
$kvpKey = 'HKLM:\SOFTWARE\Microsoft\Virtual Machine\Guest'
$botDir = 'C:\funkytown'
$venvPython = Join-Path $botDir '.venv\Scripts\python.exe'
$installer = Join-Path $setup 'Interception\command line installer\install-interception.exe'
$taskXml = Join-Path $setup 'Funkytown.task.xml'
$TaskName = 'Funkytown'
$ImportModules = @('numpy', 'cv2', 'interception', 'maple_vision')
$MaxValueChars = 900
$RestartDelaySec = 15
$InstallTimeoutSec = 180
$NextAllowed = @('Invoke-GuestInputFix.ps1', 'Invoke-GuestDiag.ps1', 'Invoke-GuestDebloat.ps1')
$StatusApi = 'https://maplestatus.info/api/games/maplestory/sea/worlds/servers'
Start-Transcript -Path (Join-Path $setup 'app-setup.log') -Append | Out-Null

function Set-HostVisible([string]$Name, [string]$Value) {
    if (-not (Test-Path $kvpKey)) { return }
    if ($Value.Length -gt $MaxValueChars) { $Value = $Value.Substring(0, $MaxValueChars) }
    New-ItemProperty -Path $kvpKey -Name $Name -Value $Value -PropertyType String -Force | Out-Null
}

function Register-NextRunOnce() {
    # next-run-once.txt (put in the setup folder with Copy-HostFolderToGuest.ps1) lists the
    # scripts to run at the following logons, one name a line. This takes the first line,
    # queues that script for the logon after this restart, and leaves the rest for it.
    $nextFile = Join-Path $setup 'next-run-once.txt'
    if (-not (Test-Path $nextFile)) { return 'none' }
    $names = @(Get-Content $nextFile | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($names.Count -eq 0) { Remove-Item $nextFile -Force; return 'none' }
    $next = $names[0]
    $rest = @($names | Select-Object -Skip 1)
    if ($rest.Count -gt 0) { Set-Content -Path $nextFile -Value $rest -Encoding ASCII }
    else { Remove-Item $nextFile -Force }
    if (($NextAllowed -notcontains $next) -or -not (Test-Path (Join-Path $setup $next))) { return "refused: $next" }
    $command = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $setup\$next"
    New-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce' -Name "Maple-$($next -replace '\.ps1$', '')" `
        -Value $command -PropertyType String -Force | Out-Null
    return $next
}

function Stop-BotAndGame() {
    # The host crashed seconds after this kind of VM went down with the game open on the shared
    # GPU (2026-12-16), so the bot and the game are closed before every restart from here.
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'main\.py' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-Process -Name 'MapleStory' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Process -Name 'MapleStory' -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
    if (Get-Process -Name 'MapleStory' -ErrorAction SilentlyContinue) { return 'game still open' }
    return 'bot and game closed'
}

function Test-InputDriver() {
    # the installer registers two filter drivers as the services 'keyboard' and 'mouse'
    $services = 'HKLM:\SYSTEM\CurrentControlSet\Services'
    $drivers = Join-Path $env:SystemRoot 'System32\drivers'
    foreach ($name in 'keyboard', 'mouse') {
        if (-not (Test-Path "$services\$name")) { return $false }
        if (-not (Test-Path (Join-Path $drivers "$name.sys"))) { return $false }
    }
    return $true
}

function Install-InputDriver() {
    # the installer's exit code says little, so look at what it left behind
    if (Test-InputDriver) { return 'already installed' }
    if (-not (Test-Path $installer)) { return "FAILED: no installer at $installer" }
    # a downloaded file carries a mark that makes Windows ask before running it; nobody
    # is there to answer
    Get-ChildItem (Split-Path $installer -Parent) -File | Unblock-File -ErrorAction SilentlyContinue
    $process = Start-Process -FilePath $installer -ArgumentList '/install' -PassThru -WindowStyle Hidden
    if (-not $process.WaitForExit($InstallTimeoutSec * 1000)) {
        Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
        return "FAILED: installer still running after $InstallTimeoutSec s"
    }
    if (Test-InputDriver) { return "installed (exit $($process.ExitCode)); loads at the next start" }
    return "FAILED: installer exit $($process.ExitCode), services or driver files missing"
}

function Install-Runtimes() {
    # Microsoft Visual C++ runtime packages from the host's own cache, put under
    # setup\runtimes by Copy-HostFolderToGuest.ps1. Installed only when the runtime is
    # missing: the game and the bot's compiled packages need it.
    $folder = Join-Path $setup 'runtimes'
    if (-not (Test-Path $folder)) { return 'no runtime packages on this VM' }
    $results = @()
    foreach ($arch in @{ Name = 'x64'; Dll = 'System32\msvcp140.dll' }, @{ Name = 'x86'; Dll = 'SysWOW64\msvcp140.dll' }) {
        if (Test-Path (Join-Path $env:SystemRoot $arch.Dll)) { $results += "$($arch.Name) present"; continue }
        $packages = @(Get-ChildItem $folder -Recurse -Filter "*_$($arch.Name).msi" | Sort-Object Name -Descending)
        if ($packages.Count -eq 0) { $results += "$($arch.Name) MISSING, no package"; continue }
        foreach ($package in $packages) {
            # VSEXTUI=1: without it the package says "please run Setup.exe" and stops (exit 1603)
            $process = Start-Process msiexec.exe -ArgumentList '/i', "`"$($package.FullName)`"", '/qn', '/norestart', 'VSEXTUI=1' -PassThru
            if (-not $process.WaitForExit($InstallTimeoutSec * 1000)) {
                Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
                $results += "$($package.BaseName) FAILED: still running after $InstallTimeoutSec s"
                continue
            }
            $results += "$($package.BaseName) exit $($process.ExitCode)"
        }
        if (-not (Test-Path (Join-Path $env:SystemRoot $arch.Dll))) { $results += "$($arch.Name) FAILED: still missing" }
    }
    return ($results -join '; ')
}

function Test-StatusApi() {
    # The bot asks this page whether the game servers are up before it starts the game.
    # Python checks the site's certificate against the Windows certificate store, and a
    # new Windows fetches a site's root certificate only when Windows itself first meets
    # it (Edge has its own list, so opening the page there does not help). One request
    # through Windows fetches it.
    if (-not (Test-Path $venvPython)) { return "FAILED: no $venvPython" }
    $code = "import urllib.request as u; print(u.urlopen(u.Request('$StatusApi', headers={'User-Agent': 'Mozilla/5.0'}), timeout=10).status)"
    $before = ((& $venvPython -c $code 2>&1 | Out-String).Trim() -split "`n")[-1].Trim()
    if ($before -eq '200') { return 'python reaches the status page' }
    $windows = 'ok'
    try { Invoke-WebRequest $StatusApi -UseBasicParsing -TimeoutSec 20 | Out-Null }
    catch { $windows = "FAILED: $($_.Exception.Message)" }
    $after = ((& $venvPython -c $code 2>&1 | Out-String).Trim() -split "`n")[-1].Trim()
    if ($after -eq '200') { return "python reaches the status page after Windows fetched the certificate (before: $before)" }
    return "FAILED: python before: $before; windows: $windows; python after: $after"
}

function Register-BotTask() {
    if (-not (Test-Path $taskXml)) { return "FAILED: no $taskXml" }
    # the bot's task has one action; if a copy ever has more, the first is the bot
    $exec = @(([xml](Get-Content $taskXml -Raw)).Task.Actions.Exec)[0]
    if (-not $exec -or $exec.Command -isnot [string] -or -not $exec.Command) { return 'FAILED: the copied task has no command' }
    $actionArgs = @{ Execute = $exec.Command }
    if ($exec.Arguments) { $actionArgs.Argument = $exec.Arguments }
    if ($exec.WorkingDirectory) { $actionArgs.WorkingDirectory = $exec.WorkingDirectory }
    $action = New-ScheduledTaskAction @actionArgs
    # this VM's own account: the copied file names the other VM's account by its id
    $account = "$env:COMPUTERNAME\$env:USERNAME"
    $principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Highest
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $account
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
    return "registered: $($exec.Command) $($exec.Arguments)"
}

function Test-BotImports() {
    if (-not (Test-Path $venvPython)) { return "FAILED: no $venvPython" }
    $results = @()
    foreach ($module in $ImportModules) {
        $output = & $venvPython -c "import $module; print(getattr($module, '__version__', 'ok'))" 2>&1 | Out-String
        if ($LASTEXITCODE -eq 0) { $results += "$module $($output.Trim())" }
        else { $results += "$module FAILED: $(($output.Trim() -split "`n")[-1])" }
    }
    return ($results -join '; ')
}

try {
    Set-HostVisible 'MapleSetupStage' 'app setup: input driver'
    $driver = Install-InputDriver
    "input driver: $driver"
    Set-HostVisible 'MapleInputDriver' $driver

    Set-HostVisible 'MapleSetupStage' 'app setup: runtimes'
    $runtimes = Install-Runtimes
    "runtimes: $runtimes"
    Set-HostVisible 'MapleRuntimes' $runtimes

    # after Copy-HostFolderToGuest.ps1 -RemoveRecoveryPartition the recovery image waits in
    # System32\Recovery; this puts Windows' recovery menu back, on the Windows volume
    & reagentc.exe /enable 2>&1 | Out-Null
    $recovery = ((& reagentc.exe /info 2>&1 | Out-String) -split "`n" | Where-Object { $_ -match 'status' } | Select-Object -First 1)
    "recovery: $recovery"
    Set-HostVisible 'MapleRecovery' "$recovery".Trim()

    Set-HostVisible 'MapleSetupStage' 'app setup: bot task'
    $task = Register-BotTask
    "bot task: $task"
    Set-HostVisible 'MapleBotTask' $task

    Set-HostVisible 'MapleSetupStage' 'app setup: status page'
    $statusApi = Test-StatusApi
    "status page: $statusApi"
    Set-HostVisible 'MapleStatusApi' $statusApi

    Set-HostVisible 'MapleSetupStage' 'app setup: imports'
    $imports = Test-BotImports
    "imports: $imports"
    Set-HostVisible 'MapleImports' $imports

    $game = @(Get-ChildItem 'C:\' -Directory -ErrorAction SilentlyContinue | ForEach-Object {
            Get-ChildItem $_.FullName -Recurse -Depth 4 -Filter 'MapleStory.exe' -File -ErrorAction SilentlyContinue
        } | Select-Object -First 1)
    $gameText = 'not found'
    if ($game.Count -gt 0) { $gameText = $game[0].FullName }
    "game: $gameText"
    Set-HostVisible 'MapleGame' $gameText
}
finally {
    $next = Register-NextRunOnce
    "after the restart: $next"
    Set-HostVisible 'MapleNextRunOnce' $next
    $closed = Stop-BotAndGame
    "before the restart: $closed"
    Set-HostVisible 'MapleBeforeRestart' $closed
    # lets the host tell this run from an earlier one
    Set-HostVisible 'MapleSetupRun' (Get-Date).ToString('s')
    Set-HostVisible 'MapleSetupStage' 'app setup: done, restarting'
    Stop-Transcript | Out-Null
}
Start-Sleep -Seconds $RestartDelaySec
Restart-Computer -Force
