# VM Monitor - Start/Stop VNC on Maple VMs
# Usage:
#   .\vm_monitor.ps1 start        # Start VNC on all VMs
#   .\vm_monitor.ps1 stop         # Stop VNC on all VMs
#   .\vm_monitor.ps1 status       # Check VNC status
#   .\vm_monitor.ps1 view         # Start VNC + open viewers
#   .\vm_monitor.ps1 view maple   # View single VM

param(
    [Parameter(Position=0)]
    [ValidateSet("start", "stop", "status", "view")]
    [string]$Action = "status",

    [Parameter(Position=1)]
    [string]$VM = "all"
)

$VMs = @{
    "maple"  = @{ Host = "10.0.100.10"; User = "darren";  Port = 5900 }
    "maple2" = @{ Host = "10.0.100.11"; User = "maple2";  Port = 5900 }
}

$Password = "BotPass1"
$SecPass = ConvertTo-SecureString $Password -AsPlainText -Force

function Get-Targets {
    if ($VM -eq "all") { return $VMs.GetEnumerator() }
    if ($VMs.ContainsKey($VM.ToLower())) { return @($VMs.GetEnumerator() | Where-Object { $_.Key -eq $VM.ToLower() }) }
    Write-Host "Unknown VM: $VM. Options: maple, maple2, all" -ForegroundColor Red
    exit 1
}

function Invoke-OnVM($vmEntry, [scriptblock]$Script) {
    $cred = New-Object PSCredential($vmEntry.Value.User, $SecPass)
    Invoke-Command -ComputerName $vmEntry.Value.Host -Credential $cred -ScriptBlock $Script
}

switch ($Action) {
    "start" {
        foreach ($target in Get-Targets) {
            Write-Host "Starting VNC on $($target.Key) ($($target.Value.Host))..." -ForegroundColor Cyan
            Invoke-OnVM $target { Start-Service tvnserver }
            Write-Host "  VNC running on $($target.Value.Host):$($target.Value.Port)" -ForegroundColor Green
        }
    }
    "stop" {
        foreach ($target in Get-Targets) {
            Write-Host "Stopping VNC on $($target.Key)..." -ForegroundColor Cyan
            Invoke-OnVM $target { Stop-Service tvnserver -Force }
            Write-Host "  Stopped" -ForegroundColor Yellow
        }
    }
    "status" {
        foreach ($target in Get-Targets) {
            $status = Invoke-OnVM $target { (Get-Service tvnserver).Status }
            $color = if ($status -eq "Running") { "Green" } else { "Yellow" }
            Write-Host "$($target.Key) ($($target.Value.Host)): $status" -ForegroundColor $color
        }
    }
    "view" {
        foreach ($target in Get-Targets) {
            $status = Invoke-OnVM $target { (Get-Service tvnserver).Status }
            if ($status -ne "Running") {
                Write-Host "Starting VNC on $($target.Key)..." -ForegroundColor Cyan
                Invoke-OnVM $target { Start-Service tvnserver }
            }
            Write-Host "Connect your VNC viewer to: $($target.Value.Host):$($target.Value.Port)" -ForegroundColor Green
            Write-Host "  Password: monitor1" -ForegroundColor Gray
        }
    }
}
