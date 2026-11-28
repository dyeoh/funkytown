# Shared loader: dot-source this to get $wz (Wz_Structure) over the MSEA Data folder.
# Requires WzComparerR2 (github.com/Kagamia/WzComparerR2) unzipped at $WcR2Lib\..
# Folders (UI, String, ...) are loaded on demand with $wz.LoadWzFolder.
param()
$WcR2Lib = if ($env:WCR2_LIB) { $env:WCR2_LIB } else { 'C:\Users\Darren\Desktop\Projects\tools\WzComparerR2\Lib' }
$dataDir = if ($env:MAPLE_DATA) { $env:MAPLE_DATA } else { 'C:\Program Files (x86)\Wizet\MapleStorySEA\Data' }

foreach ($d in 'System.Runtime.CompilerServices.Unsafe', 'System.Buffers', 'System.Memory', 'System.Numerics.Vectors', 'System.ValueTuple') {
    [Reflection.Assembly]::LoadFrom("$WcR2Lib\$d.dll") | Out-Null
}
$global:WzAsm = [Reflection.Assembly]::LoadFrom("$WcR2Lib\WzComparerR2.WzLib.dll")
Add-Type -AssemblyName System.Drawing

$global:wz = New-Object WzComparerR2.WzLib.Wz_Structure
$wz.Load("$dataDir\Base\Base.wz", $true)

function Open-Img($node) {
    # Images load lazily; extract so children are populated.
    $img = [WzComparerR2.WzLib.Wz_NodeExtension]::GetNodeWzImage($node)
    if ($img -and -not $img.TryExtract()) { Write-Warning "extract failed: $($node.FullPath)" }
    return $img
}
