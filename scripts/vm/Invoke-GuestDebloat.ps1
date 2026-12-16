<#
.SYNOPSIS
    Strip a game VM's Windows of what a bot VM does not need (launched elevated by HKLM RunOnce).

.DESCRIPTION
    Runs inside the VM as the autologon account, then restarts it. Safe to run again.
    Downloads nothing.
      1. Removes inbox apps nobody uses on a bot VM (news, weather, Copilot, Teams, the
         new Outlook, widgets, phone link ...) and stops Windows putting them back.
      2. Uninstalls OneDrive and keeps it from syncing.
      3. Turns off widgets, web results in search, Copilot, Edge's background processes,
         and Game Bar capture (by policy; Game Bar itself stays installed, because a
         missing Game Bar makes Windows show a pop-up when a game starts).
      4. Disables services with no use here (telemetry, search indexing, printing, maps,
         Xbox Live, error reporting ...).
      5. Telemetry to the minimum, no advertising ID, no activity history.
      6. Disables the telemetry and maps scheduled tasks.
      7. Plain visuals, the high performance power plan, no network throttling.

    Deliberately left alone: Windows Defender and Windows Update. They are security
    controls. (A new VM already has automatic updates off, from answer/Invoke-FirstLogon.ps1.)

    Result: C:\ProgramData\Maple\setup\debloat.log, and a summary for the host through the
    Hyper-V key-value exchange (scripts/vm/Get-GuestSetupState.ps1, value MapleDebloat).
#>
$ErrorActionPreference = 'Continue'
$setup = Join-Path $env:ProgramData 'Maple\setup'
$kvpKey = 'HKLM:\SOFTWARE\Microsoft\Virtual Machine\Guest'
$MaxValueChars = 900
$RestartDelaySec = 15
$SettleSec = 60
$BotTask = 'Funkytown'
$GameProcess = 'MapleStory'
$GameCloseTimeoutSec = 30
$NextAllowed = @('Invoke-GuestInputFix.ps1', 'Invoke-GuestDiag.ps1')
$OneDriveTimeoutSec = 120
$HighPerformancePlan = '8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c'

$Apps = @(
    'Microsoft.BingNews', 'Microsoft.BingWeather', 'Microsoft.BingSearch', 'Microsoft.Copilot',
    'Microsoft.GetHelp', 'Microsoft.Getstarted', 'Microsoft.MicrosoftOfficeHub',
    'Microsoft.MicrosoftSolitaireCollection', 'Microsoft.MicrosoftStickyNotes', 'Microsoft.MicrosoftJournal',
    'Microsoft.OutlookForWindows', 'Microsoft.PowerAutomateDesktop', 'Microsoft.Todos',
    'Microsoft.WindowsAlarms', 'Microsoft.WindowsCamera', 'Microsoft.WindowsFeedbackHub',
    'Microsoft.WindowsMaps', 'Microsoft.WindowsSoundRecorder', 'Microsoft.WindowsCommunicationsApps',
    'Microsoft.People', 'Microsoft.SkypeApp', 'Microsoft.YourPhone', 'Microsoft.ZuneMusic',
    'Microsoft.ZuneVideo', 'Microsoft.GamingApp', 'Microsoft.Windows.DevHome', 'MicrosoftTeams', 'MSTeams',
    'Clipchamp.Clipchamp', 'Microsoft.549981C3F5F10', 'MicrosoftCorporationII.QuickAssist',
    'MicrosoftWindows.Client.WebExperience', 'MicrosoftWindows.CrossDevice',
    'Disney.37853FC22B2CE', 'SpotifyAB.SpotifyMusic', 'BytedancePte.Ltd.TikTok'
)

$Services = @(
    'DiagTrack', 'dmwappushservice', 'MapsBroker', 'WSearch', 'SysMain', 'WerSvc', 'wisvc', 'RetailDemo',
    'XblAuthManager', 'XblGameSave', 'XboxNetApiSvc', 'XboxGipSvc', 'lfsvc', 'PhoneSvc', 'Fax',
    'PrintNotify', 'Spooler', 'TrkWks', 'WbioSrvc', 'PcaSvc', 'WMPNetworkSvc'
)

$Tasks = @(
    '\Microsoft\Windows\Application Experience\Microsoft Compatibility Appraiser',
    '\Microsoft\Windows\Application Experience\ProgramDataUpdater',
    '\Microsoft\Windows\Autochk\Proxy',
    '\Microsoft\Windows\Customer Experience Improvement Program\Consolidator',
    '\Microsoft\Windows\Customer Experience Improvement Program\UsbCeip',
    '\Microsoft\Windows\DiskDiagnostic\Microsoft-Windows-DiskDiagnosticDataCollector',
    '\Microsoft\Windows\Maps\MapsUpdateTask',
    '\Microsoft\Windows\Maps\MapsToastTask',
    '\Microsoft\Windows\Windows Error Reporting\QueueReporting',
    '\Microsoft\XblGameSave\XblGameSaveTask'
)

# registry values: path, name, value (all DWord)
$Settings = @(
    # Windows does not put consumer apps back
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\CloudContent', 'DisableWindowsConsumerFeatures', 1),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\CloudContent', 'DisableCloudOptimizedContent', 1),
    # OneDrive, widgets, Copilot
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\OneDrive', 'DisableFileSyncNGSC', 1),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Dsh', 'AllowNewsAndInterests', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsCopilot', 'TurnOffWindowsCopilot', 1),
    # search: no web results, no cloud search
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\Windows Search', 'AllowCortana', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\Windows Search', 'AllowCloudSearch', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\Windows Search', 'AllowSearchToUseLocation', 0),
    @('HKCU:\SOFTWARE\Policies\Microsoft\Windows\Explorer', 'DisableSearchBoxSuggestions', 1),
    @('HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Search', 'BingSearchEnabled', 0),
    # Edge stays installed but keeps no processes alive after its window closes
    @('HKLM:\SOFTWARE\Policies\Microsoft\Edge', 'StartupBoostEnabled', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Edge', 'BackgroundModeEnabled', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Edge', 'HideFirstRunExperience', 1),
    # Game Bar capture off; the app stays (see the header)
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\GameDVR', 'AllowGameDVR', 0),
    @('HKCU:\System\GameConfigStore', 'GameDVR_Enabled', 0),
    @('HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\GameDVR', 'AppCaptureEnabled', 0),
    # telemetry and tracking
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection', 'AllowTelemetry', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\System', 'EnableActivityFeed', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\System', 'PublishUserActivities', 0),
    @('HKLM:\SOFTWARE\Policies\Microsoft\Windows\System', 'UploadUserActivities', 0),
    @('HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\AdvertisingInfo', 'Enabled', 0),
    @('HKCU:\SOFTWARE\Microsoft\Siuf\Rules', 'NumberOfSIUFInPeriod', 0),
    # plain visuals
    @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects', 'VisualFXSetting', 2),
    @('HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize', 'EnableTransparency', 0),
    @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced', 'TaskbarDa', 0)
)

New-Item -ItemType Directory -Force $setup | Out-Null
Start-Transcript -Path (Join-Path $setup 'debloat.log') -Append | Out-Null

function Set-HostVisible([string]$Name, [string]$Value) {
    if (-not (Test-Path $kvpKey)) { return }
    if ($Value.Length -gt $MaxValueChars) { $Value = $Value.Substring(0, $MaxValueChars) }
    New-ItemProperty -Path $kvpKey -Name $Name -Value $Value -PropertyType String -Force | Out-Null
}

function Get-UsedMemoryMb() {
    $system = Get-CimInstance Win32_OperatingSystem
    return [int](($system.TotalVisibleMemorySize - $system.FreePhysicalMemory) / 1KB)
}

function Remove-Apps() {
    $removed = 0
    $provisioned = @(Get-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue)
    foreach ($name in $Apps) {
        $installed = @(Get-AppxPackage -AllUsers -Name $name -ErrorAction SilentlyContinue)
        foreach ($package in $installed) {
            Remove-AppxPackage -Package $package.PackageFullName -AllUsers -ErrorAction SilentlyContinue
        }
        # also from the image, so it does not come back for the account at the next logon
        foreach ($entry in ($provisioned | Where-Object DisplayName -eq $name)) {
            # this one throws past -ErrorAction (seen: "The system cannot find the path
            # specified"); one package that will not go must not stop the rest
            try { Remove-AppxProvisionedPackage -Online -PackageName $entry.PackageName -ErrorAction Stop | Out-Null }
            catch { "could not remove $name from the image: $($_.Exception.Message.Trim())" }
        }
        if ($installed.Count -gt 0) { $removed++; "removed app $name" }
    }
    return $removed
}

function Remove-OneDrive() {
    Get-Process OneDrive -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    $installer = @("$env:SystemRoot\System32\OneDriveSetup.exe", "$env:SystemRoot\SysWOW64\OneDriveSetup.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $installer) { return 'no installer found (not installed)' }
    $process = Start-Process -FilePath $installer -ArgumentList '/uninstall' -PassThru -WindowStyle Hidden
    if (-not $process.WaitForExit($OneDriveTimeoutSec * 1000)) {
        Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
        return "uninstall still running after $OneDriveTimeoutSec s"
    }
    return "uninstalled (exit $($process.ExitCode))"
}

function Set-RegistrySettings() {
    $count = 0
    foreach ($setting in $Settings) {
        $path, $name, $value = $setting
        if (-not (Test-Path $path)) { New-Item -Path $path -Force | Out-Null }
        Set-ItemProperty -Path $path -Name $name -Value $value -Type DWord -ErrorAction SilentlyContinue
        $count++
    }
    return $count
}

function Disable-Services() {
    $disabled = 0
    foreach ($name in $Services) {
        $service = Get-Service -Name $name -ErrorAction SilentlyContinue
        if (-not $service) { continue }
        Stop-Service -Name $name -Force -ErrorAction SilentlyContinue
        Set-Service -Name $name -StartupType Disabled -ErrorAction SilentlyContinue
        if ((Get-Service -Name $name).StartType -eq 'Disabled') { $disabled++; "disabled service $name" }
        else { "could not disable service $name" }
    }
    return $disabled
}

function Disable-Tasks() {
    $disabled = 0
    foreach ($task in $Tasks) {
        $folder = (Split-Path $task -Parent) + '\'
        $name = Split-Path $task -Leaf
        if (-not (Get-ScheduledTask -TaskPath $folder -TaskName $name -ErrorAction SilentlyContinue)) { continue }
        Disable-ScheduledTask -TaskPath $folder -TaskName $name -ErrorAction SilentlyContinue | Out-Null
        $disabled++
    }
    return $disabled
}

function Set-PowerAndNetwork() {
    powercfg /setactive $HighPerformancePlan
    foreach ($setting in 'monitor-timeout-ac', 'standby-timeout-ac', 'hibernate-timeout-ac') { powercfg /change $setting 0 }
    # multimedia scheduler: no network throttling while a game plays
    $multimedia = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile'
    Set-ItemProperty -Path $multimedia -Name 'NetworkThrottlingIndex' -Value 0xffffffff -Type DWord -ErrorAction SilentlyContinue
    # send small packets at once (Nagle off) on every interface, as on the first two VMs
    foreach ($interface in (Get-ChildItem 'HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces')) {
        Set-ItemProperty -Path $interface.PSPath -Name 'TcpAckFrequency' -Value 1 -Type DWord -ErrorAction SilentlyContinue
        Set-ItemProperty -Path $interface.PSPath -Name 'TCPNoDelay' -Value 1 -Type DWord -ErrorAction SilentlyContinue
    }
}

function Stop-BotAndGame() {
    # The bot opens the game by itself soon after logon. A restart of this VM with the game
    # open came right before a crash of the host (2026-12-16), so both are closed first.
    # The bot's start task is switched off meanwhile and switched on again before the restart.
    Disable-ScheduledTask -TaskName $BotTask -ErrorAction SilentlyContinue | Out-Null
    Stop-ScheduledTask -TaskName $BotTask -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'main\.py' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-Process -Name $GameProcess -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    $deadline = (Get-Date).AddSeconds($GameCloseTimeoutSec)
    while ((Get-Process -Name $GameProcess -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
    if (Get-Process -Name $GameProcess -ErrorAction SilentlyContinue) { return 'game still open' }
    return 'bot and game closed'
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

function Invoke-Step([string]$Name, [scriptblock]$Body) {
    # one failed step must not stop the others, and the host must see what failed
    Set-HostVisible 'MapleSetupStage' "debloat: $Name"
    try {
        $result = (& $Body | Select-Object -Last 1)
        "$Name : $result"
        $script:summary += "$Name $result"
    }
    catch {
        "$Name FAILED: $($_.Exception.Message)"
        $script:summary += "$Name FAILED: $($_.Exception.Message)"
    }
}

$summary = @()
try {
    "bot and game: $(Stop-BotAndGame)"
    Set-HostVisible 'MapleSetupStage' 'debloat: waiting for the logon to settle'
    # the app and service commands are not ready in the first seconds after logon
    Start-Sleep -Seconds $SettleSec
    $usedBefore = Get-UsedMemoryMb
    $processesBefore = @(Get-Process).Count
    "before: $usedBefore MB in use, $processesBefore processes"

    Invoke-Step 'apps removed' { Remove-Apps }
    Invoke-Step 'OneDrive' { Remove-OneDrive }
    Invoke-Step 'settings' { Set-RegistrySettings }
    Invoke-Step 'services disabled' { Disable-Services }
    Invoke-Step 'tasks disabled' { Disable-Tasks }
    Invoke-Step 'power and network' { Set-PowerAndNetwork; 'set' }
    $summary += "before: $usedBefore MB in use, $processesBefore processes"
}
finally {
    # the game must not be open at the restart, and the bot must start again after it
    $closed = Stop-BotAndGame
    "before the restart: $closed"
    $summary += $closed
    Enable-ScheduledTask -TaskName $BotTask -ErrorAction SilentlyContinue | Out-Null
    $taskState = (Get-ScheduledTask -TaskName $BotTask -ErrorAction SilentlyContinue).State
    "bot task: $taskState"
    $summary += "bot task $taskState"
    $next = Register-NextRunOnce
    "after the restart: $next"
    $summary += "next $next"
    "summary: $($summary -join '; ')"
    Set-HostVisible 'MapleDebloat' ($summary -join '; ')
    Set-HostVisible 'MapleDebloatRun' (Get-Date).ToString('s')
    Set-HostVisible 'MapleSetupStage' 'debloat: done, restarting'
    Stop-Transcript | Out-Null
}
Start-Sleep -Seconds $RestartDelaySec
Restart-Computer -Force
