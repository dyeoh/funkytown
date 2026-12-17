<#
.SYNOPSIS
    Start the unattended Windows install on a VM made by New-GameVm.ps1.

.DESCRIPTION
    Run on the HOST as a member of Hyper-V Administrators.

    A Generation 2 VM with an empty disk falls through to the Windows DVD, which waits a
    few seconds for "Press any key to boot from CD or DVD". Nobody is there to press it,
    so this script sends Enter to that VM's own virtual keyboard while it starts. The
    firmware ignores virtual keys; it needs scan codes. Nothing is typed on the host.

    Refuses to start when the host has too little memory free, or when the VM's disk
    already holds something (the key presses are for an empty disk only).

    Follow the install with Get-GuestSetupState.ps1.

.EXAMPLE
    .\Start-GameVmInstall.ps1 -VMName Maple3
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$VMName,
    # memory that must stay free on the host after the VM has taken its share
    [ValidateRange(0, 16)][double]$HostHeadroomGB = 1,
    [ValidateRange(5, 60)][int]$KeySeconds = 18,
    [ValidateRange(50, 1000)][int]$IntervalMs = 250
)

$ErrorActionPreference = 'Stop'
$Namespace = 'root\virtualization\v2'
$EnterScanCodes = [byte[]](0x1C, 0x9C)   # Enter down, Enter up
$EmptyDiskMaxBytes = 1GB                  # a new dynamic VHDX is a few MB

$vm = Get-VM -Name $VMName
if ($vm.State -ne 'Off') { throw "$VMName is $($vm.State); this script starts an install on a VM that is off" }

$disk = Get-VMHardDiskDrive -VMName $VMName | Select-Object -First 1
$diskBytes = (Get-Item $disk.Path).Length
if ($diskBytes -gt $EmptyDiskMaxBytes) {
    throw "$($disk.Path) already holds $([math]::Round($diskBytes / 1GB, 1)) GB: not a new VM, start it with Start-VM"
}

$availableGb = (Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory).AvailableBytes / 1GB
$neededGb = $vm.MemoryStartup / 1GB + $HostHeadroomGB
if ($availableGb -lt $neededGb) {
    throw ('host has {0:N1} GB available; {1} needs {2:N1} GB ({3:N0} GB plus {4:N1} GB headroom)' -f $availableGb, $VMName, $neededGb, ($vm.MemoryStartup / 1GB), $HostHeadroomGB)
}

Write-Host ('[{0}] host has {1:N1} GB available; starting' -f $VMName, $availableGb)
Start-VM -Name $VMName

$system = Get-CimInstance -Namespace $Namespace -ClassName Msvm_ComputerSystem -Filter "ElementName='$VMName'"
$keyboard = Get-CimAssociatedInstance -InputObject $system -Namespace $Namespace -ResultClassName Msvm_Keyboard
$deadline = (Get-Date).AddSeconds($KeySeconds)
$sent = 0
while ((Get-Date) -lt $deadline) {
    Invoke-CimMethod -InputObject $keyboard -MethodName TypeScancodes -Arguments @{ ScanCodes = $EnterScanCodes } | Out-Null
    $sent++
    Start-Sleep -Milliseconds $IntervalMs
}
Write-Host "[$VMName] sent Enter $sent times to the VM's boot screen; Windows Setup should be running"
