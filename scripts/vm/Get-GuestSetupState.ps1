<#
.SYNOPSIS
    Read what a game VM's setup scripts reported, from the host, with no logon.

.DESCRIPTION
    Run on the HOST as a member of Hyper-V Administrators. The guest's setup scripts
    (answer/Invoke-FirstLogon.ps1, Invoke-GuestNewVm.ps1) write values named Maple* to the
    Hyper-V key-value exchange; this prints them. It also prints the state Hyper-V itself
    knows: power state, heartbeat and addresses.

    -WaitFor polls until MapleSetupStage starts with the given text (e.g. 'ready'), and
    fails after -TimeoutMin.

.EXAMPLE
    .\Get-GuestSetupState.ps1 -VMName Maple3 -WaitFor ready -TimeoutMin 60
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$VMName,
    [string]$WaitFor,
    [ValidateRange(1, 240)][int]$TimeoutMin = 60,
    [ValidateRange(5, 300)][int]$PollSec = 20
)

$ErrorActionPreference = 'Stop'
$Namespace = 'root\virtualization\v2'

function Get-GuestValues() {
    # name -> value of every item the guest published
    $values = @{}
    $system = Get-CimInstance -Namespace $Namespace -ClassName Msvm_ComputerSystem -Filter "ElementName='$VMName'"
    if (-not $system) { throw "no VM '$VMName'" }
    $exchange = Get-CimAssociatedInstance -InputObject $system -Namespace $Namespace -ResultClassName Msvm_KvpExchangeComponent
    foreach ($item in $exchange.GuestExchangeItems) {
        $properties = ([xml]$item).INSTANCE.PROPERTY
        $name = ($properties | Where-Object NAME -eq 'Name').VALUE
        $data = ($properties | Where-Object NAME -eq 'Data').VALUE
        if ($name) { $values[$name] = $data }
    }
    return $values
}

function Write-State([hashtable]$Values) {
    $vm = Get-VM -Name $VMName
    $heartbeat = (Get-VMIntegrationService -VMName $VMName -Name Heartbeat).PrimaryStatusDescription
    $addresses = (Get-VMNetworkAdapter -VMName $VMName | ForEach-Object { $_.IPAddresses } | Where-Object { $_ -notmatch ':' }) -join ', '
    Write-Host ('[{0}] {1}, up {2:hh\:mm\:ss}, heartbeat {3}, addresses {4}' -f $VMName, $vm.State, $vm.Uptime, $heartbeat, $addresses)
    foreach ($name in ($Values.Keys | Where-Object { $_ -like 'Maple*' } | Sort-Object)) {
        Write-Host ('  {0} = {1}' -f $name, $Values[$name])
    }
}

if (-not $WaitFor) {
    Write-State (Get-GuestValues)
    return
}

$deadline = (Get-Date).AddMinutes($TimeoutMin)
$lastStage = $null
while ((Get-Date) -lt $deadline) {
    $values = Get-GuestValues
    $stage = $values['MapleSetupStage']
    if ($stage -ne $lastStage) {
        Write-Host ('{0:HH:mm:ss} stage: {1}' -f (Get-Date), $stage)
        $lastStage = $stage
    }
    if ($stage -and $stage.StartsWith($WaitFor)) {
        Write-State $values
        return
    }
    Start-Sleep -Seconds $PollSec
}
Write-State (Get-GuestValues)
throw "$VMName did not reach stage '$WaitFor' in $TimeoutMin minutes"
