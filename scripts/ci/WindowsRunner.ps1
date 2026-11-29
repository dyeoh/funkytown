<#
.SYNOPSIS
    Self-hosted Forgejo Actions runner for the `windows` CI job (runs on this PC).

.DESCRIPTION
    .forgejo/workflows/ci.yml has a `windows` job (full workspace, legacy and
    Windows-only tests). It stays queued until a runner advertises `windows`.
    This sets one up in %LOCALAPPDATA%\funkytown\ci-runner, separate from any
    other project's runner.

      -Register     one-time; prompts for the registration token (not echoed)
                    from Forgejo: repo -> Settings -> Actions -> Runners.
      -InstallTask  start it at logon in a visible window (scheduled task).
      -Run          run it in this console now.

    Needs git, Node.js (actions/checkout), Python 3.11 and uv on PATH.

.EXAMPLE
    .\WindowsRunner.ps1 -Register -RunnerExe C:\path\to\forgejo-runner.exe
    .\WindowsRunner.ps1 -InstallTask -Start
#>
[CmdletBinding(DefaultParameterSetName = 'Run')]
param(
    [Parameter(ParameterSetName = 'Register', Mandatory)][switch]$Register,
    [Parameter(ParameterSetName = 'Register')][string]$RunnerExe,
    [Parameter(ParameterSetName = 'Register')][string]$Instance = 'http://localhost:3004',
    [Parameter(ParameterSetName = 'Install', Mandatory)][switch]$InstallTask,
    [Parameter(ParameterSetName = 'Install')][switch]$Start,
    [Parameter(ParameterSetName = 'Run')][switch]$Run
)

$ErrorActionPreference = 'Stop'
$home_ = Join-Path $env:LOCALAPPDATA 'funkytown\ci-runner'
$exe = Join-Path $home_ 'forgejo-runner.exe'
$config = Join-Path $home_ 'config.yaml'
$taskName = 'Funkytown CI Runner (windows)'
$label = 'windows:host'

function New-RunnerConfig {
    # generated defaults, with this runner's labels, one job at a time, and its own work dir
    $yaml = (& $exe generate-config) -join "`n"
    $yaml = $yaml -replace '(?m)^(\s*)labels: \[\]', "`$1labels: [`"$label`"]"
    $yaml = $yaml -replace '(?m)^(\s*)capacity: \d+', '$1capacity: 1'
    $yaml = $yaml -replace '(?m)^(\s*)workdir_parent:.*$', "`$1workdir_parent: $($home_.Replace('\', '/'))/work"
    Set-Content -Path $config -Value $yaml -Encoding utf8
}

if ($Register) {
    New-Item -ItemType Directory -Force $home_ | Out-Null
    if (-not (Test-Path $exe)) {
        if (-not $RunnerExe) { throw "pass -RunnerExe <forgejo-runner.exe> (v12+) the first time" }
        Copy-Item $RunnerExe $exe
    }
    New-RunnerConfig
    $secure = Read-Host -AsSecureString 'Forgejo runner registration token'
    $token = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    Push-Location $home_
    try {
        & $exe register --instance $Instance --token $token --name "win-ci-$env:COMPUTERNAME" --labels $label --no-interactive --config $config
    }
    finally { Pop-Location; $token = $null }
    Write-Host "registered; start it with -Run or -InstallTask -Start"
    return
}

if ($InstallTask) {
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Run"
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $home_
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 10 `
        -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -StartWhenAvailable
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Force -Description "Forgejo runner '$label' for funkytown CI" | Out-Null
    Write-Host "registered task '$taskName' (at logon, visible window)"
    if ($Start) { Start-ScheduledTask -TaskName $taskName; Write-Host 'started' }
    return
}

# -Run (default): visible console
if (-not (Test-Path (Join-Path $home_ '.runner'))) { throw 'not registered yet: run with -Register first' }
$Host.UI.RawUI.WindowTitle = "Forgejo runner ($label)"
Set-Location $home_
& $exe daemon --config $config
exit $LASTEXITCODE
