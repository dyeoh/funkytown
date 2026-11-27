<#
.SYNOPSIS
    One-time input fix inside a game VM (launched elevated by HKLM RunOnce).

.DESCRIPTION
    0. Runs Invoke-GuestFix.ps1 (power/display/lock screen), idempotent.
    1. Disables the legacy 'Funkytown Autostart' task (setup-funkytown-vm.ps1) and stops
       that second bot; the 'Funkytown' task (deploy-funkytown-to-vm.ps1, uv/.venv) stays.
    2. Runs guest_input_probe.py with the bot's venv Python: tests every Interception
       slot (mouse via GetCursorPos, keyboard via F24 + GetAsyncKeyState).
    3. If a working keyboard AND mouse are found: backs up C:\funkytown\.settings\devices.json,
       writes the working slots + HWIDs (frozen), and restarts the 'Funkytown' task.
    4. Starts Invoke-GuestDiag.ps1 so the host can read probe.json / watch.log on :8378.
    Log: C:\ProgramData\Maple\diag\input-fix.log
#>
$ErrorActionPreference = 'Continue'
$setup = Join-Path $env:ProgramData 'Maple\setup'
$diag = Join-Path $env:ProgramData 'Maple\diag'
$botDir = 'C:\funkytown'
$venvPython = Join-Path $botDir '.venv\Scripts\python.exe'
$devicesJson = Join-Path $botDir '.settings\devices.json'
$BotStartWaitSec = 45
New-Item -ItemType Directory -Force $diag | Out-Null
Start-Transcript -Path (Join-Path $diag 'input-fix.log') -Append | Out-Null
try {
    # ---- 0. base guest fix (power timeouts, lock screen, display tasks); idempotent
    & (Join-Path $setup 'Invoke-GuestFix.ps1')
    Start-Transcript -Path (Join-Path $diag 'input-fix.log') -Append | Out-Null  # GuestFix closed ours

    # ---- 1. one bot only
    $legacy = Get-ScheduledTask -TaskName 'Funkytown Autostart' -ErrorAction SilentlyContinue
    if ($legacy) {
        Disable-ScheduledTask -TaskName 'Funkytown Autostart' | Out-Null
        "disabled task 'Funkytown Autostart'"
    }
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -match 'main\.py' -and $_.ExecutablePath -notlike "$botDir\.venv\*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force; "stopped duplicate bot pid $($_.ProcessId) ($($_.ExecutablePath))" }

    # ---- 2. probe (give the bot time to start so we don't race its own device setup)
    Start-Sleep -Seconds $BotStartWaitSec
    $probeOut = Join-Path $diag 'probe.json'
    & $venvPython (Join-Path $setup 'guest_input_probe.py') $probeOut
    "probe exit $LASTEXITCODE"
    Get-Content $probeOut -ErrorAction SilentlyContinue

    # ---- 3. persist working devices + restart bot
    if ($LASTEXITCODE -eq 0) {
        $probe = Get-Content $probeOut -Raw | ConvertFrom-Json
        if (Test-Path $devicesJson) {
            Copy-Item $devicesJson "$devicesJson.bak-$(Get-Date -Format yyyyMMddHHmmss)"
            "old devices.json: $(Get-Content $devicesJson -Raw)"
        }
        $new = [ordered]@{
            keyboard_id = $probe.working.keyboard; mouse_id = $probe.working.mouse; frozen = $true
            keyboard_hwid = $probe.working.keyboard_hwid; mouse_hwid = $probe.working.mouse_hwid
        }
        New-Item -ItemType Directory -Force (Split-Path $devicesJson) | Out-Null
        [IO.File]::WriteAllText($devicesJson, ($new | ConvertTo-Json -Compress))
        "new devices.json: $(Get-Content $devicesJson -Raw)"
        Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
            Where-Object { $_.CommandLine -match 'main\.py' } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
        Start-ScheduledTask -TaskName 'Funkytown'
        "restarted task 'Funkytown'"
    }
    else {
        'no working keyboard+mouse pair found; devices.json left unchanged'
    }
}
finally {
    Stop-Transcript | Out-Null
}

# ---- 4. diagnostics server + cursor watch (runs ~60 min)
& (Join-Path $setup 'Invoke-GuestDiag.ps1')
