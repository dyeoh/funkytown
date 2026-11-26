param(
    # '<img>' or '<img>\<sub\path>' (e.g. 'Basic.img', 'UIWindow7.img\lieDetector'),
    # looked up in each of $Folders in order.
    [string[]]$Paths,
    [string[]]$Folders = @('UI', 'String', 'Map'),
    # Raw exports are large and machine-specific, so they live in a gitignored dir;
    # assets/catalog.toml + maple-assets extract turn them into the committed manifest.
    [string]$OutDir = (Join-Path $PSScriptRoot '..\..\assets\wz\raw')
)
. "$PSScriptRoot\wzload.ps1"
$root = $wz.WzNode
foreach ($f in $Folders) {
    $n = $root.FindNodeByPath($f)
    if (-not $n) { Write-Warning "missing data folder $f"; continue }
    $wz.LoadWzFolder("$dataDir\$f", [ref]$n, $false)
}

$script:imgCache = @{}
function Get-ImgRoot([string]$folderPath, [string]$imgName) {
    $key = "$folderPath\$imgName"
    if ($script:imgCache.ContainsKey($key)) { return $script:imgCache[$key] }
    $folder = $root.FindNodeByPath($folderPath)
    $imgNode = $null
    if ($folder) { $imgNode = $folder.Nodes[$imgName] }
    $result = $null
    if ($imgNode) {
        $img = Open-Img $imgNode
        if ($img) { $result = $img.Node }
    }
    $script:imgCache[$key] = $result
    return $result
}

function Resolve-Link([string]$link) {
    # 'UI/_Canvas/UIWindow8.img/a/b' -> node inside the extracted canvas image
    $parts = $link -split '/'
    $imgIdx = [Array]::FindIndex($parts, [Predicate[string]] { param($p) $p -like '*.img' })
    if ($imgIdx -lt 0) { return $null }
    $folderPath = ($parts[0..($imgIdx - 1)]) -join '\'
    $imgRoot = Get-ImgRoot $folderPath $parts[$imgIdx]
    if (-not $imgRoot) { return $null }
    if ($imgIdx -eq $parts.Count - 1) { return $imgRoot }
    return $imgRoot.FindNodeByPath((($parts[($imgIdx + 1)..($parts.Count - 1)]) -join '\'))
}

function Get-PngNode($node) {
    foreach ($linkName in '_outlink', '_inlink') {
        $link = $node.Nodes[$linkName]
        if (-not $link) { continue }
        $target = $null
        if ($linkName -eq '_outlink') {
            $target = Resolve-Link ([string]$link.Value)
        } else {
            $imgRoot = ([WzComparerR2.WzLib.Wz_NodeExtension]::GetNodeWzImage($node)).Node
            $target = $imgRoot.FindNodeByPath(([string]$link.Value).Replace('/', '\'))
        }
        if ($target -and $target.Value -is [WzComparerR2.WzLib.Wz_Png]) { return $target }
        Write-Warning "unresolved $linkName on $($node.FullPath): $($link.Value)"
    }
    return $node
}

$script:props = New-Object System.Collections.Generic.List[string]
$script:pngCount = 0

function Export-Node($node, [string]$relPath) {
    $v = $node.Value
    if ($v -is [WzComparerR2.WzLib.Wz_Png]) {
        $src = Get-PngNode $node
        $png = $src.Value
        $safe = (($relPath -split '\\') | ForEach-Object { ($_ -replace '[:*?"<>|]', '_').Trim() }) -join '\'
        $file = Join-Path $OutDir ($safe + '.png')
        New-Item -ItemType Directory -Force (Split-Path $file) | Out-Null
        try {
            $bmp = $png.ExtractPng()
            $bmp.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
            $bmp.Dispose()
            $script:pngCount++
            $script:props.Add("$relPath`tPNG`t$($png.Width)x$($png.Height)")
        } catch {
            Write-Warning "png failed $relPath : $($_.Exception.Message)"
        }
    } elseif ($v -is [WzComparerR2.WzLib.Wz_Vector]) {
        $script:props.Add("$relPath`tvec`t$($v.X),$($v.Y)")
    } elseif ($v -is [WzComparerR2.WzLib.Wz_Uol]) {
        $script:props.Add("$relPath`tuol`t$($v.Uol)")
    } elseif ($v -is [WzComparerR2.WzLib.Wz_Sound]) {
        $script:props.Add("$relPath`tsound`t$($v.Ms)ms")
    } elseif ($null -ne $v -and $node.Text -notin '_outlink', '_inlink') {
        $script:props.Add("$relPath`t$($v.GetType().Name)`t$v")
    }
    foreach ($c in $node.Nodes) {
        if ($c.Text -in '_outlink', '_inlink') { continue }
        Export-Node $c ($relPath + '\' + $c.Text)
    }
}

foreach ($p in $Paths) {
    $imgName, $sub = $p -split '\\', 2
    $imgRoot = $null
    $folder = $null
    foreach ($f in $Folders) {
        if ($imgRoot) { break }
        $imgRoot = Get-ImgRoot $f $imgName
        $folder = $f
    }
    if (-not $imgRoot) { Write-Warning "missing image $imgName"; continue }
    $target = $imgRoot
    if ($sub) { $target = $imgRoot.FindNodeByPath($sub) }
    if (-not $target) { Write-Warning "missing node $p"; continue }
    # keep the data folder in the path so it reads like the manifest's wz_path (UI\Basic.img\...)
    Export-Node $target "$folder\$p"
}

New-Item -ItemType Directory -Force $OutDir | Out-Null
# append, so several export runs into the same OutDir keep every property line
$script:props | Add-Content -Encoding utf8 (Join-Path $OutDir 'properties.tsv')
"exported $($script:pngCount) PNGs, $($script:props.Count) properties -> $OutDir"
