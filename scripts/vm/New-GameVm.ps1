<#
.SYNOPSIS
    Create a game VM on this Hyper-V host, ready for an unattended Windows 11 install.

.DESCRIPTION
    Run on the HOST as a member of Hyper-V Administrators (no elevation needed). Creates
    the VM switched off; Start-GameVmInstall.ps1 starts the install.

    The VM matches the existing game VMs: Generation 2, fixed memory (GPU-PV needs it),
    vTPM, a share of the NVIDIA GPU, checkpoints off, and two NICs:
      Internet   on -InternetSwitch, DHCP
      Funkytown  on -FunkytownSwitch, static MAC; the guest gives it -StaticIP

    Three DVDs are attached:
      the Windows 11 ISO
      <name>-answer.iso   autounattend.xml, answer\Invoke-FirstLogon.ps1 and the guest
                          fix scripts
      <name>-drivers.iso  the host's NVIDIA driver files, which the guest copies in at
                          first logon (GPU-PV shows an error in the guest without them)

    Nothing is downloaded. Windows is not activated: that is the owner's to do.

.EXAMPLE
    .\New-GameVm.ps1 -VMName Maple3 -StaticIP 10.0.100.12 -FunkytownMac 00155D640A0C -MemoryGB 4
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z][A-Za-z0-9-]{0,14}$')][string]$VMName,
    [Parameter(Mandatory)][ValidatePattern('^\d{1,3}(\.\d{1,3}){3}$')][string]$StaticIP,
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{12}$')][string]$FunkytownMac,
    [ValidateRange(2, 64)][int]$MemoryGB = 6,
    [ValidateRange(1, 16)][int]$Cores = 4,
    # Windows, a 12 GB page file and the 75 GB game, with room for a patch
    [ValidateRange(40, 500)][int]$DiskGB = 160,
    [string]$IsoPath = (Join-Path $env:USERPROFILE 'Downloads\Win11_25H2_Pro_x64.iso'),
    [string]$VhdDir = 'C:\Users\Public\Documents\Hyper-V\Virtual Hard Disks',
    [string]$InternetSwitch = 'Default Switch',
    [string]$FunkytownSwitch = 'Funkytown',
    # which partitionable GPU, and the host driver package that goes with it
    [string]$GpuVendorMatch = 'VEN_10DE',
    [string]$GpuInfMatch = 'nv_dispi*.inf_amd64_*',
    # the same value on every VM: on this card it is a weight, not a limit
    [long]$GpuPartitionValue = 536870912,
    [ValidateSet('On', 'Off')][string]$SecureBoot = 'On',
    # refuse to start if the disk the VHDX goes on has less than this free
    [int]$MinFreeDiskGB = 60
)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$answerDir = Join-Path $here 'answer'
# scripts the guest runs from C:\ProgramData\Maple\setup
$guestScripts = @('Invoke-GuestFix.ps1', 'Set-HeadlessDisplay.ps1', 'Invoke-GuestDiag.ps1', 'Invoke-GuestNewVm.ps1') |
    ForEach-Object { Join-Path $here $_ }
$VideoWidth = 1920
$VideoHeight = 1080
$IsoJoliet = 3        # ISO9660 + Joliet: Windows Setup reads the answer file from it, and
                      # its 110-character names are enough for the driver files (a
                      # UDF-only image did not mount in a test)
$MediaTypeBdr = 18    # sizes the image for up to 25 GB instead of a CD

function Write-Step([string]$Message) { Write-Host "[$VMName] $Message" }

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
public static class MapleIsoWriter {
    public static void Write(object stream, string path) {
        var source = (IStream)stream;
        byte[] buffer = new byte[1024 * 64];
        IntPtr readCount = Marshal.AllocCoTaskMem(8);
        try {
            using (var target = File.Create(path)) {
                while (true) {
                    source.Read(buffer, buffer.Length, readCount);
                    int read = Marshal.ReadInt32(readCount);
                    if (read <= 0) { break; }
                    target.Write(buffer, 0, read);
                }
            }
        }
        finally { Marshal.FreeCoTaskMem(readCount); }
    }
}
'@

function New-IsoFromFolder([string]$Folder, [string]$OutIso, [string]$VolumeName, [int]$FileSystems) {
    # IMAPI: on every Windows, no ADK and no elevation
    if (Test-Path $OutIso) { Remove-Item $OutIso -Force }
    $image = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
    $image.ChooseImageDefaultsForMediaType($MediaTypeBdr)
    $image.FileSystemsToCreate = $FileSystems
    $image.VolumeName = $VolumeName
    $image.Root.AddTree($Folder, $false)
    [MapleIsoWriter]::Write($image.CreateResultImage().ImageStream, $OutIso)
}

function New-AnswerIso([string]$OutIso) {
    $stage = Join-Path $env:TEMP "maple-answer-$VMName"
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Path (Join-Path $stage 'setup') -Force | Out-Null
    try {
        $template = Get-Content (Join-Path $answerDir 'autounattend.template.xml') -Raw
        $answer = $template.Replace('{{COMPUTERNAME}}', $VMName).Replace('{{STATIC_IP}}', $StaticIP).Replace('{{FT_MAC}}', $FunkytownMac.ToUpper())
        if ($answer -match '\{\{[A-Z_]+\}\}') { throw "token left in the answer file: $($Matches[0])" }
        # Windows Setup wants UTF-8 without a byte-order mark
        [IO.File]::WriteAllText((Join-Path $stage 'autounattend.xml'), $answer, (New-Object Text.UTF8Encoding($false)))
        Copy-Item (Join-Path $answerDir 'Invoke-FirstLogon.ps1') $stage
        Copy-Item $guestScripts (Join-Path $stage 'setup')
        New-IsoFromFolder $stage $OutIso 'MAPLEANSWER' $IsoJoliet
    }
    finally {
        Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function New-DriverIso([string]$OutIso) {
    # GPU-PV: the guest needs the host's driver package under HostDriverStore and the
    # nv* files of System32 and SysWOW64 (the Easy-GPU-PV method)
    $store = 'C:\Windows\System32\DriverStore\FileRepository'
    $package = Get-ChildItem $store -Directory | Where-Object Name -like $GpuInfMatch |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $package) { throw "no driver package like $GpuInfMatch in $store" }
    $stage = Join-Path $env:TEMP "maple-drivers-$VMName"
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    $gpu = Join-Path $stage 'gpu'
    try {
        New-Item -ItemType Directory -Path (Join-Path $gpu 'FileRepository') -Force | Out-Null
        Write-Step "driver package $($package.Name)"
        robocopy $package.FullName (Join-Path $gpu "FileRepository\$($package.Name)") /E /R:1 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "driver package copy failed (robocopy $LASTEXITCODE)" }
        foreach ($folder in 'System32', 'SysWOW64') {
            $files = @(Get-ChildItem "C:\Windows\$folder\nv*" -File -ErrorAction SilentlyContinue)
            if ($files.Count -eq 0) { continue }
            New-Item -ItemType Directory -Path (Join-Path $gpu $folder) -Force | Out-Null
            Copy-Item $files.FullName (Join-Path $gpu $folder)
            Write-Step "$($files.Count) nv* files from $folder"
        }
        New-IsoFromFolder $stage $OutIso 'MAPLEDRIVERS' $IsoJoliet
    }
    finally {
        Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Assert-Free() {
    # nothing of this VM may exist yet, and its MAC and address may not be in use
    if (Get-VM -Name $VMName -ErrorAction SilentlyContinue) { throw "VM '$VMName' already exists" }
    foreach ($file in $vhd, $answerIso, $driverIso) {
        if (Test-Path $file) { throw "$file already exists" }
    }
    foreach ($adapter in (Get-VMNetworkAdapter -VMName * -ErrorAction SilentlyContinue)) {
        if ($adapter.MacAddress -eq $FunkytownMac.ToUpper()) { throw "MAC $FunkytownMac is used by $($adapter.VMName)" }
        if ($adapter.IPAddresses -contains $StaticIP) { throw "address $StaticIP is used by $($adapter.VMName)" }
    }
    foreach ($switch in $InternetSwitch, $FunkytownSwitch) {
        if (-not (Get-VMSwitch -Name $switch -ErrorAction SilentlyContinue)) { throw "no switch '$switch'" }
    }
    if (-not (Test-Path $IsoPath)) { throw "Windows ISO not found: $IsoPath" }
    $drive = Get-PSDrive -Name ([IO.Path]::GetPathRoot($VhdDir).Substring(0, 1))
    $freeGb = [math]::Round($drive.Free / 1GB)
    if ($freeGb -lt $MinFreeDiskGB) { throw "only $freeGb GB free for the disk (need $MinFreeDiskGB)" }
    Write-Step "$freeGb GB free on $($drive.Name):"
}

$vhd = Join-Path $VhdDir "$VMName.vhdx"
$answerIso = Join-Path $VhdDir "$VMName-answer.iso"
$driverIso = Join-Path $VhdDir "$VMName-drivers.iso"

Assert-Free
$gpu = Get-VMHostPartitionableGpu | Where-Object Name -like "*$GpuVendorMatch*" | Select-Object -First 1
if (-not $gpu) { throw "no partitionable GPU matching $GpuVendorMatch" }

Write-Step 'building the answer DVD'
New-AnswerIso $answerIso
Write-Step 'building the driver DVD (copies about 2.5 GB)'
New-DriverIso $driverIso

Write-Step "creating the disk ($DiskGB GB, grows as used) and the VM ($Cores cores, $MemoryGB GB fixed)"
New-VHD -Path $vhd -SizeBytes ($DiskGB * 1GB) -Dynamic | Out-Null
New-VM -Name $VMName -MemoryStartupBytes ($MemoryGB * 1GB) -Generation 2 -VHDPath $vhd -SwitchName $InternetSwitch | Out-Null
Set-VMMemory -VMName $VMName -DynamicMemoryEnabled $false
Set-VM -Name $VMName -ProcessorCount $Cores -CheckpointType Disabled `
    -AutomaticStartAction StartIfRunning -AutomaticStopAction ShutDown -AutomaticStartDelay 30
Set-VMVideo -VMName $VMName -ResolutionType Single -HorizontalResolution $VideoWidth -VerticalResolution $VideoHeight

# vTPM (Windows 11); the guardian name follows the existing VMs
$guardianName = "mushroom-$VMName"
$guardian = Get-HgsGuardian -Name $guardianName -ErrorAction SilentlyContinue
if (-not $guardian) { $guardian = New-HgsGuardian -Name $guardianName -GenerateCertificates }
$protector = New-HgsKeyProtector -Owner $guardian -AllowUntrustedRoot
Set-VMKeyProtector -VMName $VMName -KeyProtector $protector.RawData
Enable-VMTPM -VMName $VMName
Write-Step 'vTPM on'

# GPU-PV: address space for the device, then a partition on the chosen GPU
Set-VM -VMName $VMName -LowMemoryMappedIoSpace 1GB -HighMemoryMappedIoSpace 32GB -GuestControlledCacheTypes $true
Add-VMGpuPartitionAdapter -VMName $VMName -InstancePath $gpu.Name
Set-VMGpuPartitionAdapter -VMName $VMName `
    -MinPartitionVRAM $GpuPartitionValue -MaxPartitionVRAM $GpuPartitionValue -OptimalPartitionVRAM $GpuPartitionValue `
    -MinPartitionEncode $GpuPartitionValue -MaxPartitionEncode $GpuPartitionValue -OptimalPartitionEncode $GpuPartitionValue `
    -MinPartitionDecode $GpuPartitionValue -MaxPartitionDecode $GpuPartitionValue -OptimalPartitionDecode $GpuPartitionValue `
    -MinPartitionCompute $GpuPartitionValue -MaxPartitionCompute $GpuPartitionValue -OptimalPartitionCompute $GpuPartitionValue
Write-Step 'GPU partition added'

Get-VMNetworkAdapter -VMName $VMName | Rename-VMNetworkAdapter -NewName 'Internet'
Add-VMNetworkAdapter -VMName $VMName -Name 'Funkytown' -SwitchName $FunkytownSwitch
Set-VMNetworkAdapter -VMName $VMName -Name 'Funkytown' -StaticMacAddress $FunkytownMac.ToUpper()
Write-Step "NICs: Internet on '$InternetSwitch', Funkytown on '$FunkytownSwitch' ($FunkytownMac -> $StaticIP)"

# Disk first in the boot order: it is empty only at the first start, when the firmware
# falls through to the Windows DVD. Later starts never touch the DVD.
Add-VMDvdDrive -VMName $VMName -Path $IsoPath
Add-VMDvdDrive -VMName $VMName -Path $answerIso
Add-VMDvdDrive -VMName $VMName -Path $driverIso
$installDvd = Get-VMDvdDrive -VMName $VMName | Where-Object Path -eq $IsoPath
$disk = Get-VMHardDiskDrive -VMName $VMName
Set-VMFirmware -VMName $VMName -BootOrder $disk, $installDvd -EnableSecureBoot $SecureBoot

Write-Step 'created, switched off. Next: .\Start-GameVmInstall.ps1'
# robocopy reports "files copied" as exit code 1; that is not a failure of this script
$global:LASTEXITCODE = 0
Get-VM -Name $VMName | Format-List Name, State, Generation, ProcessorCount,
    @{ n = 'MemoryGB'; e = { $_.MemoryStartup / 1GB } }, DynamicMemoryEnabled, CheckpointType
