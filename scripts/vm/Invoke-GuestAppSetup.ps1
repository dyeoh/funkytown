<#
.SYNOPSIS
    One-time setup of the bot on a new game VM (launched elevated by HKLM RunOnce).

.DESCRIPTION
    Runs after Copy-GuestAppLayer.ps1 put the bot, its Python and the game on this VM's
    disk (Repair-GuestOffline.ps1 -RunOnce Invoke-GuestAppSetup.ps1). Downloads nothing.
      1. Installs the Interception keyboard/mouse filter driver from
         C:\ProgramData\Maple\setup\Interception, unless it is already installed.
      2. Registers the 'Funkytown' task that starts the bot at logon, with the same
         command as on the VM the bot was copied from (Funkytown.task.xml), for this
         VM's own account.
      3. Imports the bot's compiled packages with the bot's Python, to catch a missing
         runtime before anyone needs the bot.
      4. Restarts the VM: the driver loads at start, and the task starts the bot.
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
Start-Transcript -Path (Join-Path $setup 'app-setup.log') -Append | Out-Null

function Set-HostVisible([string]$Name, [string]$Value) {
    if (-not (Test-Path $kvpKey)) { return }
    if ($Value.Length -gt $MaxValueChars) { $Value = $Value.Substring(0, $MaxValueChars) }
    New-ItemProperty -Path $kvpKey -Name $Name -Value $Value -PropertyType String -Force | Out-Null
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
    $process = Start-Process -FilePath $installer -ArgumentList '/install' -Wait -PassThru -WindowStyle Hidden
    if (Test-InputDriver) { return "installed (exit $($process.ExitCode)); loads at the next start" }
    return "FAILED: installer exit $($process.ExitCode), services or driver files missing"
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

    Set-HostVisible 'MapleSetupStage' 'app setup: bot task'
    $task = Register-BotTask
    "bot task: $task"
    Set-HostVisible 'MapleBotTask' $task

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
    Set-HostVisible 'MapleSetupStage' 'app setup: done, restarting'
    Stop-Transcript | Out-Null
}
Start-Sleep -Seconds $RestartDelaySec
Restart-Computer -Force
