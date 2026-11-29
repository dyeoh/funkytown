#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Keep a Hyper-V (GPU-PV) game VM rendering at a usable resolution with nobody watching.

.DESCRIPTION
    Run INSIDE each game VM, once, as an administrator. Safe to re-run.

    Problem: when VMConnect/RDP disconnects, the guest console falls back to a
    small default mode (~1024x768) and the session can stop presenting frames.
    The 1366x768 MapleStory window then hangs off-screen, so the bot's
    credential clicks miss and auto-login fails.

    This script:
      1. Sets the console display to -Width x -Height (default 1920x1080) and
         persists it in the registry (CDS_UPDATEREGISTRY | CDS_GLOBAL).
      2. Re-applies that mode at every logon (scheduled task 'Maple-DisplayMode'),
         because the synthetic adapter forgets it after a disconnect.
      3. Registers 'Maple-KeepConsole': whenever an RDP session disconnects
         (LocalSessionManager event 24), SYSTEM runs `tscon <id> /dest:console`
         so the game session goes back to the console instead of locking.
      4. Optionally installs a virtual display driver from a LOCAL installer you
         downloaded and verified yourself (-VddInstaller + -VddSha256). The
         script never downloads anything.

    No passwords are needed or stored: tscon runs as SYSTEM, and Windows
    autologon is already configured by mushroom-world's vm-bootstrap.ps1.

.EXAMPLE
    .\Set-HeadlessDisplay.ps1
.EXAMPLE
    .\Set-HeadlessDisplay.ps1 -Width 1920 -Height 1080 -VddInstaller C:\Temp\vdd-setup.exe -VddSha256 <hash>
#>
[CmdletBinding()]
param(
    [ValidateRange(1366, 7680)][int]$Width = 1920,
    [ValidateRange(768, 4320)][int]$Height = 1080,
    [string]$VddInstaller,
    [string]$VddSha256
)

$ErrorActionPreference = 'Stop'
$InstallDir = Join-Path $env:ProgramData 'Maple\display'
$TaskDisplay = 'Maple-DisplayMode'
$TaskConsole = 'Maple-KeepConsole'

function Write-Step([string]$Message) { Write-Host "[headless-display] $Message" }

# ---------------------------------------------------------------- 1. display mode
$setModeScript = @'
param([int]$Width, [int]$Height)
Add-Type -Namespace Maple -Name Display -MemberDefinition @"
[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
public struct DEVMODE {
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string dmDeviceName;
    public short dmSpecVersion; public short dmDriverVersion; public short dmSize; public short dmDriverExtra;
    public int dmFields; public int dmPositionX; public int dmPositionY; public int dmDisplayOrientation;
    public int dmDisplayFixedOutput; public short dmColor; public short dmDuplex; public short dmYResolution;
    public short dmTTOption; public short dmCollate;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string dmFormName;
    public short dmLogPixels; public int dmBitsPerPel; public int dmPelsWidth; public int dmPelsHeight;
    public int dmDisplayFlags; public int dmDisplayFrequency; public int dmICMMethod; public int dmICMIntent;
    public int dmMediaType; public int dmDitherType; public int dmReserved1; public int dmReserved2;
    public int dmPanningWidth; public int dmPanningHeight;
}
[DllImport("user32.dll", CharSet = CharSet.Unicode)]
public static extern bool EnumDisplaySettings(string deviceName, int modeNum, ref DEVMODE devMode);
[DllImport("user32.dll", CharSet = CharSet.Unicode)]
public static extern int ChangeDisplaySettingsEx(string deviceName, ref DEVMODE devMode, System.IntPtr hwnd, int flags, System.IntPtr param);
"@ -ErrorAction SilentlyContinue
$ENUM_CURRENT = -1; $DM_PELSWIDTH = 0x80000; $DM_PELSHEIGHT = 0x100000
$CDS_UPDATEREGISTRY = 0x1; $CDS_GLOBAL = 0x8
$mode = New-Object Maple.Display+DEVMODE
$mode.dmSize = [System.Runtime.InteropServices.Marshal]::SizeOf($mode)
[void][Maple.Display]::EnumDisplaySettings($null, $ENUM_CURRENT, [ref]$mode)
if ($mode.dmPelsWidth -eq $Width -and $mode.dmPelsHeight -eq $Height) { "already ${Width}x${Height}"; return }
$mode.dmPelsWidth = $Width; $mode.dmPelsHeight = $Height
$mode.dmFields = $DM_PELSWIDTH -bor $DM_PELSHEIGHT
$rc = [Maple.Display]::ChangeDisplaySettingsEx($null, [ref]$mode, [IntPtr]::Zero, $CDS_UPDATEREGISTRY -bor $CDS_GLOBAL, [IntPtr]::Zero)
"ChangeDisplaySettingsEx ${Width}x${Height} -> $rc (0 = ok, 1 = restart needed, negative = mode unsupported)"
'@

New-Item -ItemType Directory -Force $InstallDir | Out-Null
$setModePath = Join-Path $InstallDir 'Set-DisplayMode.ps1'
Set-Content -Path $setModePath -Value $setModeScript -Encoding UTF8
Write-Step "display: $(& $setModePath -Width $Width -Height $Height)"

$psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$displayAction = New-ScheduledTaskAction -Execute $psExe `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$setModePath`" -Width $Width -Height $Height"
$displayTrigger = New-ScheduledTaskTrigger -AtLogOn
# runs in the logged-on user's session: display mode is per-session
$displayPrincipal = New-ScheduledTaskPrincipal -GroupId 'BUILTIN\Users' -RunLevel Limited
Register-ScheduledTask -TaskName $TaskDisplay -Action $displayAction -Trigger $displayTrigger `
    -Principal $displayPrincipal -Force | Out-Null
Write-Step "registered task $TaskDisplay (at logon)"

# ---------------------------------------------------------------- 2. keep console
$keepConsoleScript = @'
# Return every disconnected interactive session to the console (run as SYSTEM).
$tscon = Join-Path $env:SystemRoot 'System32\tscon.exe'
$lines = (& query.exe session 2>$null) | Select-Object -Skip 1
foreach ($line in $lines) {
    $cols = ($line.Trim() -split '\s+')
    $id = $cols | Where-Object { $_ -match '^\d+$' } | Select-Object -First 1
    if ($id -and $line -match '\bDisc\b' -and [int]$id -gt 0) {
        & $tscon $id /dest:console
        "tscon $id -> console (exit $LASTEXITCODE)"
    }
}
'@
$keepConsolePath = Join-Path $InstallDir 'Return-ToConsole.ps1'
Set-Content -Path $keepConsolePath -Value $keepConsoleScript -Encoding UTF8

$consoleAction = New-ScheduledTaskAction -Execute $psExe `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$keepConsolePath`""
$taskClass = Get-CimClass -ClassName MSFT_TaskEventTrigger -Namespace Root/Microsoft/Windows/TaskScheduler
$consoleTrigger = New-CimInstance -CimClass $taskClass -ClientOnly
$consoleTrigger.Enabled = $true
# Event 24 = "Session has been disconnected"
$consoleTrigger.Subscription = @'
<QueryList><Query Id="0" Path="Microsoft-Windows-TerminalServices-LocalSessionManager/Operational">
<Select Path="Microsoft-Windows-TerminalServices-LocalSessionManager/Operational">*[System[(EventID=24)]]</Select>
</Query></QueryList>
'@
$consolePrincipal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$consoleSettings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $TaskConsole -Action $consoleAction -Trigger $consoleTrigger `
    -Principal $consolePrincipal -Settings $consoleSettings -Force | Out-Null
Write-Step "registered task $TaskConsole (on RDP disconnect -> tscon to console)"

# ---------------------------------------------------------------- 3. optional VDD
if ($VddInstaller) {
    if (-not $VddSha256) { throw '-VddSha256 is required with -VddInstaller (verify what you downloaded)' }
    $actual = (Get-FileHash -Algorithm SHA256 $VddInstaller).Hash
    if ($actual -ne $VddSha256.ToUpperInvariant()) { throw "VDD installer hash mismatch: $actual" }
    Write-Step "installing virtual display driver from $VddInstaller"
    $proc = Start-Process -FilePath $VddInstaller -Wait -PassThru
    Write-Step "VDD installer exit code $($proc.ExitCode); set its resolution to ${Width}x${Height} in its settings"
}

# ---------------------------------------------------------------- 4. report
$screen = Get-CimInstance Win32_VideoController |
    Select-Object Name, CurrentHorizontalResolution, CurrentVerticalResolution
$screen | Format-Table -AutoSize | Out-String | Write-Host
Write-Step 'done. Disconnect RDP normally; the session returns to the console automatically.'
