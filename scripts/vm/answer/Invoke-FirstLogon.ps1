<#
.SYNOPSIS
    First-logon setup inside a newly installed game VM (run by autounattend.xml).

.DESCRIPTION
    Runs once, elevated, as the autologon account. It takes everything from the two
    DVDs New-GameVm.ps1 attached and downloads nothing:
      1. static address on the Funkytown NIC (found by its MAC)
      2. firewall: ping and the bot's status port, from the local subnets only
      3. guest fix scripts to C:\ProgramData\Maple\setup, then Invoke-GuestFix.ps1
         (power timeouts, lock screen, display mode)
      4. automatic Windows updates off (at the owner's word), fixed page file
      5. environment variables the bot reads
      6. automatic logon kept on after the unattended install's logon count runs out
      7. the host's GPU driver files (GPU-PV needs the same files as the host)
      8. Invoke-GuestNewVm.ps1 once after the restart, to report the result to the host
    Deliberately not done: Windows activation, Defender changes, blank-password logon
    over the network.

    Progress goes to the host through the Hyper-V key-value exchange (no credentials):
    scripts/vm/Get-GuestSetupState.ps1 reads it.
    Log: C:\ProgramData\Maple\setup\first-logon.log
#>
param(
    [Parameter(Mandatory)][string]$StaticIP,
    [Parameter(Mandatory)][string]$FunkytownMac,
    [Parameter(Mandatory)][string]$MediaDrive,
    [int]$PrefixLength = 24,
    [int]$BotPort = 8377,
    [int]$PageFileMb = 12288,
    [string]$Account = 'funkytown'
)

$ErrorActionPreference = 'Continue'
$setup = Join-Path $env:ProgramData 'Maple\setup'
$kvpKey = 'HKLM:\SOFTWARE\Microsoft\Virtual Machine\Guest'
$RestartDelaySec = 15
New-Item -ItemType Directory -Force $setup | Out-Null
Start-Transcript -Path (Join-Path $setup 'first-logon.log') -Append | Out-Null

function Set-HostVisible([string]$Name, [string]$Value) {
    # the host reads these values with no logon (Msvm_KvpExchangeComponent)
    if (-not (Test-Path $kvpKey)) { return }
    New-ItemProperty -Path $kvpKey -Name $Name -Value $Value -PropertyType String -Force | Out-Null
}

function Invoke-Step([string]$Name, [scriptblock]$Body) {
    Set-HostVisible 'MapleSetupStage' "first-logon: $Name"
    "=== $Name ==="
    try {
        & $Body
    }
    catch {
        "FAILED $Name : $($_.Exception.Message)"
        $script:failed += $Name
    }
}

$failed = @()
"first logon on $env:COMPUTERNAME as $env:USERNAME, media $MediaDrive"

Invoke-Step 'address' {
    $wanted = ($FunkytownMac -replace '[^0-9A-Fa-f]', '').ToUpper()
    $nic = Get-NetAdapter | Where-Object { ($_.MacAddress -replace '[^0-9A-Fa-f]', '').ToUpper() -eq $wanted } | Select-Object -First 1
    if (-not $nic) { throw "no NIC with MAC $wanted" }
    Get-NetIPAddress -InterfaceAlias $nic.Name -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Remove-NetIPAddress -Confirm:$false -ErrorAction SilentlyContinue
    Set-NetIPInterface -InterfaceAlias $nic.Name -Dhcp Disabled
    # no gateway: the internet goes out through the other NIC
    New-NetIPAddress -InterfaceAlias $nic.Name -IPAddress $StaticIP -PrefixLength $PrefixLength -ErrorAction Stop | Out-Null
    "static $StaticIP/$PrefixLength on '$($nic.Name)'"
}

Invoke-Step 'firewall' {
    New-NetFirewallRule -DisplayName 'Maple ping' -Protocol ICMPv4 -IcmpType 8 -Direction Inbound `
        -Action Allow -Profile Any -RemoteAddress LocalSubnet -ErrorAction Stop | Out-Null
    New-NetFirewallRule -DisplayName "Maple bot status $BotPort" -Protocol TCP -LocalPort $BotPort -Direction Inbound `
        -Action Allow -Profile Any -RemoteAddress LocalSubnet -ErrorAction Stop | Out-Null
    "ping and TCP $BotPort allowed from the local subnets"
}

Invoke-Step 'guest fix' {
    Copy-Item (Join-Path $MediaDrive 'setup\*') $setup -Force
    Get-ChildItem $setup -File | ForEach-Object { $_.IsReadOnly = $false }
    & (Join-Path $setup 'Invoke-GuestFix.ps1')
    # Invoke-GuestFix.ps1 ends its own transcript; open ours again
    Start-Transcript -Path (Join-Path $setup 'first-logon.log') -Append | Out-Null
}

Invoke-Step 'windows update off' {
    # As on Maple and Maple2, at the owner's word (2026-12-16): an update must not restart a VM
    # or use its memory and disk while it farms. This is a security setting: install updates by
    # hand. It is not a fix for Maple3's blue screens, whose cause is unknown.
    $policy = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU'
    New-Item -Path $policy -Force | Out-Null
    Set-ItemProperty -Path $policy -Name NoAutoUpdate -Value 1 -Type DWord
    $states = @()
    foreach ($service in 'wuauserv', 'UsoSvc') {
        Stop-Service -Name $service -Force -ErrorAction SilentlyContinue
        Set-Service -Name $service -StartupType Disabled -ErrorAction SilentlyContinue
        $states += "$service $((Get-Service -Name $service).StartType)"
    }
    Set-HostVisible 'MapleWindowsUpdate' "policy NoAutoUpdate=1; $($states -join ', ')"
    "automatic updates off: $($states -join ', ')"
}

Invoke-Step 'page file' {
    # fixed size: with little memory the automatic page file can end up too small for
    # what the game reserves
    $system = Get-CimInstance Win32_ComputerSystem
    Set-CimInstance -InputObject $system -Property @{ AutomaticManagedPagefile = $false }
    $memory = 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management'
    Set-ItemProperty -Path $memory -Name PagingFiles -Type MultiString -Value @("C:\pagefile.sys $PageFileMb $PageFileMb")
    "page file fixed at $PageFileMb MB from the next start"
}

Invoke-Step 'environment' {
    $values = @{
        FUNKYTOWN_API_HOST            = '0.0.0.0'
        FUNKYTOWN_API_PORT            = "$BotPort"
        FUNKYTOWN_PERFORMANCE_PROFILE = 'vm'
        PYTHONUTF8                    = '1'
    }
    foreach ($name in $values.Keys) {
        [Environment]::SetEnvironmentVariable($name, $values[$name], 'Machine')
        "$name=$($values[$name])"
    }
}

Invoke-Step 'automatic logon' {
    # the unattended install allows a few automatic logons only; this VM has no one to log on
    $winlogon = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
    Set-ItemProperty $winlogon -Name AutoAdminLogon -Value '1'
    Set-ItemProperty $winlogon -Name DefaultUserName -Value $Account
    Set-ItemProperty $winlogon -Name DefaultDomainName -Value '.'
    Set-ItemProperty $winlogon -Name DefaultPassword -Value ''
    Remove-ItemProperty $winlogon -Name AutoLogonCount -ErrorAction SilentlyContinue
    "automatic logon as $Account kept on"
}

Invoke-Step 'gpu driver' {
    $media = $null
    foreach ($letter in 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L') {
        if (Test-Path "${letter}:\gpu\FileRepository") { $media = "${letter}:\gpu"; break }
    }
    if (-not $media) { throw 'no driver media (gpu\FileRepository) on any DVD' }
    $store = 'C:\Windows\System32\HostDriverStore\FileRepository'
    New-Item -ItemType Directory -Force $store | Out-Null
    # /A-:R : files come off a DVD read-only
    robocopy (Join-Path $media 'FileRepository') $store /E /A-:R /R:1 /W:1 /NFL /NDL /NJH /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "driver package copy failed (robocopy $LASTEXITCODE)" }
    robocopy (Join-Path $media 'System32') 'C:\Windows\System32' /A-:R /R:1 /W:1 /NFL /NDL /NJH /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "System32 driver files copy failed (robocopy $LASTEXITCODE)" }
    if (Test-Path (Join-Path $media 'SysWOW64')) {
        robocopy (Join-Path $media 'SysWOW64') 'C:\Windows\SysWOW64' /A-:R /R:1 /W:1 /NFL /NDL /NJH /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "SysWOW64 driver files copy failed (robocopy $LASTEXITCODE)" }
    }
    $packages = (Get-ChildItem $store -Directory).Name -join ', '
    "driver package(s): $packages"
}

Invoke-Step 'report after restart' {
    $command = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $setup\Invoke-GuestNewVm.ps1"
    New-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce' -Name 'Maple-Invoke-GuestNewVm' `
        -Value $command -PropertyType String -Force | Out-Null
    'Invoke-GuestNewVm.ps1 runs at the next logon'
}

if ($failed.Count -gt 0) {
    Set-HostVisible 'MapleSetupFailed' ($failed -join ', ')
}
else {
    Set-HostVisible 'MapleSetupFailed' 'none'
}
Set-HostVisible 'MapleSetupStage' 'first-logon: done, restarting'
"failed steps: $($failed -join ', ')"
Stop-Transcript | Out-Null
Start-Sleep -Seconds $RestartDelaySec
Restart-Computer -Force
