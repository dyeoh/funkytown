param(
    [string]$Folder = 'Etc',
    [string]$Img = 'Font.img',
    [string]$Out = "$PSScriptRoot\..\..\assets\wz\fonts"
)
# Export Wz_RawData / Wz_Sound blobs (e.g. embedded TTF fonts) and PNG atlases from one .img.
. "$PSScriptRoot\wzload.ps1"
$root = $wz.WzNode
$n = $root.FindNodeByPath($Folder)
$wz.LoadWzFolder("$dataDir\$Folder", [ref]$n, $false)
$wzImg = Open-Img ($root.FindNodeByPath("$Folder\$Img"))   # not $img: PS names are case-insensitive and $Img is [string]
New-Item -ItemType Directory -Force $Out | Out-Null

function Save-Bytes($node, [byte[]]$bytes, [string]$suffix) {
    $name = ($node.FullPath -replace '^.*?\.img\\', '') -replace '[\\/:]', '_'
    $path = Join-Path $Out ($name + $suffix)
    [IO.File]::WriteAllBytes($path, $bytes)
    "{0}  {1:N0} bytes  head={2}" -f $path, $bytes.Length, (($bytes[0..3] | ForEach-Object { $_.ToString('x2') }) -join '')
}

function Export-Node($node) {
    foreach ($c in $node.Nodes) {
        $v = $c.Value
        $type = if ($null -ne $v) { $v.GetType().Name } else { '' }
        if ($type -eq 'Wz_RawData') {
            $buf = New-Object byte[] $v.Length
            $v.CopyTo($buf, 0)
            Save-Bytes $c $buf '.bin'
        } elseif ($type -eq 'Wz_Sound') {
            Save-Bytes $c $v.ExtractSound() '.bin'
        } elseif ($type -eq 'Wz_Png') {
            $bmp = $v.ExtractPng()
            if ($bmp) {
                $name = ($c.FullPath -replace '^.*?\.img\\', '') -replace '[\\/:]', '_'
                $bmp.Save((Join-Path $Out "$name.png"))
                "$name.png  $($v.Width)x$($v.Height)"
            }
        }
        Export-Node $c
    }
}
Export-Node $wzImg.Node
