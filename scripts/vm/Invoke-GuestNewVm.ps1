<#
.SYNOPSIS
    Report the state of a newly installed game VM to the host (run once after first logon).

.DESCRIPTION
    Launched elevated by HKLM RunOnce (set by answer/Invoke-FirstLogon.ps1). Changes
    nothing on the guest. It writes what it finds to
    C:\ProgramData\Maple\setup\new-vm.json and, in short form, to the Hyper-V key-value
    exchange, where scripts/vm/Get-GuestSetupState.ps1 reads it from the host:
      MapleGpu         name, status and driver version of each display adapter
      MaplePageFile    allocated page file in MB
      MapleAddresses   IPv4 addresses
      MapleSetupStage  'ready' when this script is done
#>
$ErrorActionPreference = 'Continue'
$setup = Join-Path $env:ProgramData 'Maple\setup'
$kvpKey = 'HKLM:\SOFTWARE\Microsoft\Virtual Machine\Guest'
$SettleSec = 45
$MaxValueChars = 900  # the exchange cuts values at about 1,000 characters

function Set-HostVisible([string]$Name, [string]$Value) {
    if (-not (Test-Path $kvpKey)) { return }
    if ($Value.Length -gt $MaxValueChars) { $Value = $Value.Substring(0, $MaxValueChars) }
    New-ItemProperty -Path $kvpKey -Name $Name -Value $Value -PropertyType String -Force | Out-Null
}

Set-HostVisible 'MapleSetupStage' 'second logon: waiting for devices'
# device start and the display scripts run in the first seconds after logon
Start-Sleep -Seconds $SettleSec

$adapters = @(Get-CimInstance Win32_VideoController | ForEach-Object {
        [pscustomobject]@{ Name = $_.Name; Status = $_.Status; Driver = $_.DriverVersion; ErrorCode = $_.ConfigManagerErrorCode }
    })
$devices = @(Get-PnpDevice -Class Display -ErrorAction SilentlyContinue | ForEach-Object {
        [pscustomobject]@{ Name = $_.FriendlyName; Status = $_.Status; Problem = "$($_.Problem)" }
    })
$pageFile = @(Get-CimInstance Win32_PageFileUsage | ForEach-Object {
        [pscustomobject]@{ Name = $_.Name; AllocatedMb = $_.AllocatedBaseSize }
    })
$addresses = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -ne '127.0.0.1' } | ForEach-Object { $_.IPAddress })
$system = Get-CimInstance Win32_OperatingSystem
$display = Get-CimInstance Win32_VideoController | Select-Object -First 1

$report = [pscustomobject]@{
    Computer    = $env:COMPUTERNAME
    At          = (Get-Date).ToString('s')
    Windows     = "$($system.Caption) $($system.Version)"
    MemoryMb    = [int]($system.TotalVisibleMemorySize / 1KB)
    Adapters    = $adapters
    Devices     = $devices
    PageFile    = $pageFile
    Addresses   = $addresses
    Resolution  = "$($display.CurrentHorizontalResolution)x$($display.CurrentVerticalResolution)"
}
$report | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $setup 'new-vm.json') -Encoding UTF8

Set-HostVisible 'MapleGpu' (($adapters | ForEach-Object { "$($_.Name) [$($_.Status), code $($_.ErrorCode), $($_.Driver)]" }) -join '; ')
Set-HostVisible 'MapleDisplayDevices' (($devices | ForEach-Object { "$($_.Name) [$($_.Status), $($_.Problem)]" }) -join '; ')
Set-HostVisible 'MaplePageFile' (($pageFile | ForEach-Object { "$($_.Name) $($_.AllocatedMb) MB" }) -join '; ')
Set-HostVisible 'MapleAddresses' ($addresses -join ', ')
Set-HostVisible 'MapleResolution' $report.Resolution
Set-HostVisible 'MapleSetupStage' 'ready'
