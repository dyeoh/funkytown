<#
.SYNOPSIS
    Read-only input/display diagnostics inside a game VM, served over HTTP for the host.

.DESCRIPTION
    Launched elevated by HKLM RunOnce (Repair-GuestOffline.ps1 -RunOnce Invoke-GuestDiag.ps1).
    Changes nothing except: one inbound firewall rule (TCP 8378, local subnet only) and a
    background process. Output in C:\ProgramData\Maple\diag, served read-only at
    http://<vm-ip>:8378/ by the bot's own Python (http.server).

      snapshot.txt   once: sessions, input desktop, keyboard/mouse devices + HWIDs,
                     process elevation, Interception driver services, power + display
      watch.log      every 15 s for 60 min: cursor position, foreground window
                     (title, pid, elevated), input desktop open
      guest-fix.log  copy of the earlier fix-up log
#>
$ErrorActionPreference = 'Continue'
$DiagDir = Join-Path $env:ProgramData 'Maple\diag'
$Port = 8378
$WatchIntervalSec = 15
$WatchDurationMin = 60
New-Item -ItemType Directory -Force $DiagDir | Out-Null

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class MapleDiag {
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X; public int Y; }
    [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
    [DllImport("user32.dll")] public static extern bool CloseDesktop(IntPtr h);
    [DllImport("user32.dll")] public static extern int GetSystemMetrics(int i);
    [DllImport("advapi32.dll", SetLastError = true)] public static extern bool OpenProcessToken(IntPtr p, uint a, out IntPtr t);
    [DllImport("advapi32.dll", SetLastError = true)] public static extern bool GetTokenInformation(IntPtr t, int c, out int v, int l, out int r);
    [DllImport("kernel32.dll")] public static extern IntPtr OpenProcess(uint a, bool i, uint pid);
    [DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr h);
    public static string Elevated(uint pid) {
        IntPtr p = OpenProcess(0x1000, false, pid);  // PROCESS_QUERY_LIMITED_INFORMATION
        if (p == IntPtr.Zero) return "?";
        try {
            IntPtr t; if (!OpenProcessToken(p, 0x0008, out t)) return "?";
            try { int v, r; return GetTokenInformation(t, 20, out v, 4, out r) ? (v != 0 ? "yes" : "no") : "?"; }
            finally { CloseHandle(t); }
        } finally { CloseHandle(p); }
    }
    public static bool InputDesktopOpen() {
        IntPtr d = OpenInputDesktop(0, false, 0x0001);
        if (d == IntPtr.Zero) return false;
        CloseDesktop(d); return true;
    }
}
'@

function Write-Section([string]$Title, $Body) {
    "===== $Title =====" | Out-File (Join-Path $DiagDir 'snapshot.txt') -Append -Encoding utf8
    ($Body | Out-String -Width 250) | Out-File (Join-Path $DiagDir 'snapshot.txt') -Append -Encoding utf8
}

# ------------------------------------------------------------------ snapshot
Remove-Item (Join-Path $DiagDir 'snapshot.txt') -ErrorAction SilentlyContinue
Write-Section 'time / user' "$(Get-Date -Format o)  $(whoami)  session=$([Diagnostics.Process]::GetCurrentProcess().SessionId)"
Write-Section 'query session' (& query.exe session)
Write-Section 'input desktop open' ([MapleDiag]::InputDesktopOpen())
Write-Section 'screen (SM_CXSCREEN x SM_CYSCREEN)' "$([MapleDiag]::GetSystemMetrics(0)) x $([MapleDiag]::GetSystemMetrics(1))"
Write-Section 'display adapters' (Get-CimInstance Win32_VideoController |
    Select-Object Name, Status, CurrentHorizontalResolution, CurrentVerticalResolution)
Write-Section 'keyboard / mouse / HID devices' (Get-PnpDevice -Class Keyboard, Mouse, HIDClass -ErrorAction SilentlyContinue |
    Select-Object Status, Class, FriendlyName, InstanceId)
Write-Section 'kbdclass / mouclass upper filters' (
    'keyboard: ' + ((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4D36E96B-E325-11CE-BFC1-08002BE10318}').UpperFilters -join ','),
    'mouse:    ' + ((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4D36E96F-E325-11CE-BFC1-08002BE10318}').UpperFilters -join ','))
Write-Section 'interception driver services' (Get-CimInstance Win32_SystemDriver |
    Where-Object { $_.Name -in 'keyboard', 'mouse' -or $_.PathName -match 'interception|keyboard\.sys|mouse\.sys' } |
    Select-Object Name, State, StartMode, PathName)
Write-Section 'processes (elevation)' (Get-CimInstance Win32_Process |
    Where-Object { $_.Name -match 'python|maple|nexon|launcher|ngm' } |
    ForEach-Object { [pscustomobject]@{ Pid = $_.ProcessId; Name = $_.Name; Session = $_.SessionId
        Elevated = [MapleDiag]::Elevated([uint32]$_.ProcessId); Cmd = $_.CommandLine } })
Write-Section 'power: display timeout (AC, seconds)' (& powercfg.exe /q SCHEME_CURRENT SUB_VIDEO VIDEOIDLE |
    Select-String 'Current AC Power Setting Index')
Write-Section 'UAC (ConsentPromptBehaviorAdmin, PromptOnSecureDesktop)' (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' |
    Select-Object EnableLUA, ConsentPromptBehaviorAdmin, PromptOnSecureDesktop)
Copy-Item (Join-Path $env:ProgramData 'Maple\setup\guest-fix.log') $DiagDir -ErrorAction SilentlyContinue

# ------------------------------------------------------------------ serve (read-only)
New-NetFirewallRule -DisplayName 'Maple diag (read-only)' -Direction Inbound -Protocol TCP -LocalPort $Port `
    -RemoteAddress LocalSubnet -Action Allow -ErrorAction SilentlyContinue | Out-Null

function Start-DiagServer {
    $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($busy) { return }
    $python = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
        Select-Object -First 1 -ExpandProperty ExecutablePath
    if (-not $python) { $python = (Get-Command python.exe, py.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
    if (-not $python) { return }
    Start-Process -FilePath $python -ArgumentList '-m', 'http.server', $Port, '--directory', $DiagDir `
        -WindowStyle Hidden
    "server: $python" | Out-File (Join-Path $DiagDir 'watch.log') -Append -Encoding utf8
}

# ------------------------------------------------------------------ watch
$deadline = (Get-Date).AddMinutes($WatchDurationMin)
while ((Get-Date) -lt $deadline) {
    Start-DiagServer
    $pt = New-Object MapleDiag+POINT
    [void][MapleDiag]::GetCursorPos([ref]$pt)
    $hwnd = [MapleDiag]::GetForegroundWindow()
    $title = New-Object Text.StringBuilder 256
    [void][MapleDiag]::GetWindowText($hwnd, $title, 256)
    $fgPid = [uint32]0
    [void][MapleDiag]::GetWindowThreadProcessId($hwnd, [ref]$fgPid)
    $line = '{0} cursor=({1},{2}) fg="{3}" pid={4} elevated={5} inputDesktop={6}' -f (Get-Date -Format HH:mm:ss),
        $pt.X, $pt.Y, $title, $fgPid, [MapleDiag]::Elevated($fgPid), [MapleDiag]::InputDesktopOpen()
    $line | Out-File (Join-Path $DiagDir 'watch.log') -Append -Encoding utf8
    Start-Sleep -Seconds $WatchIntervalSec
}
