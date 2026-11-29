<#
.SYNOPSIS
    One-time guest fix-up, launched by HKLM RunOnce (see Repair-GuestOffline.ps1).

.DESCRIPTION
    Runs inside the VM at autologon, elevated. Idempotent; safe to run by hand.
    Logs to C:\ProgramData\Maple\setup\guest-fix.log.
#>
$ErrorActionPreference = 'Continue'
$setup = Join-Path $env:ProgramData 'Maple\setup'
Start-Transcript -Path (Join-Path $setup 'guest-fix.log') -Append | Out-Null
try {
    # display-off / sleep timeouts stop DWM presenting -> capture freezes after ~5 min
    foreach ($setting in 'monitor-timeout-ac', 'monitor-timeout-dc', 'standby-timeout-ac',
                         'standby-timeout-dc', 'hibernate-timeout-ac', 'hibernate-timeout-dc') {
        powercfg /change $setting 0
    }
    powercfg /hibernate off
    "power timeouts set to never"

    $personalization = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Personalization'
    New-Item -Path $personalization -Force | Out-Null
    Set-ItemProperty -Path $personalization -Name NoLockScreen -Value 1 -Type DWord
    "lock screen disabled"

    Set-Service -Name TermService -StartupType Automatic
    Start-Service -Name TermService
    Enable-NetFirewallRule -DisplayGroup 'Remote Desktop'
    "remote desktop: $((Get-Service TermService).Status)"

    & (Join-Path $setup 'Set-HeadlessDisplay.ps1')

    Get-PnpDevice -Class Display | Format-Table Status, FriendlyName -AutoSize | Out-String
}
finally {
    Stop-Transcript | Out-Null
}
