<#
.SYNOPSIS
    Start the rune solver at logon in a visible console window (scheduled task).

.DESCRIPTION
    Registers "Funkytown Rune Solver" for the current user: runs
    Start-RuneSolver.ps1 (this folder) at logon, in a normal console window on
    the user's desktop, restarting it if it exits. No admin rights needed.
    Re-run after moving the checkout (the task points at this script's path).

.EXAMPLE
    .\Register-RuneSolverTask.ps1 -SolverDir C:\path\to\bubut -Start
.EXAMPLE
    .\Register-RuneSolverTask.ps1 -Unregister
#>
[CmdletBinding(DefaultParameterSetName = 'Register')]
param(
    [Parameter(ParameterSetName = 'Register', Mandatory)][string]$SolverDir,
    [Parameter(ParameterSetName = 'Register')][string]$Listen = '10.0.100.1',
    [Parameter(ParameterSetName = 'Register')][int]$Port = 8001,
    # start it now as well as at the next logon
    [Parameter(ParameterSetName = 'Register')][switch]$Start,
    [Parameter(ParameterSetName = 'Unregister', Mandatory)][switch]$Unregister
)

$ErrorActionPreference = 'Stop'
$taskName = 'Funkytown Rune Solver'
$user = "$env:USERDOMAIN\$env:USERNAME"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "removed '$taskName'"
    return
}

$startScript = Join-Path $PSScriptRoot 'Start-RuneSolver.ps1'
$solver = (Resolve-Path $SolverDir).Path
# no -WindowStyle Hidden: the console stays visible so the solver can be watched and closed
$arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$startScript`" -SolverDir `"$solver`" -Listen $Listen -Port $Port"

$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $solver
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
# Interactive: runs in the user's desktop session, so the window is shown
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force `
    -Description "Rune solver for the Hyper-V VMs on ${Listen}:$Port ($startScript)" | Out-Null
Write-Host "registered '$taskName' (at logon, visible window)"

if ($Start) {
    Start-ScheduledTask -TaskName $taskName
    Write-Host "started '$taskName'"
}
