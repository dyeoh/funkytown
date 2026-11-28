param([string[]]$Paths, [int]$MaxDepth = 6, [string[]]$Folders = @('UI', 'String'))
# Paths are '<img>\<sub>' (looked up in each of $Folders), e.g. -Folders Etc -Paths 'Font.img'
. "$PSScriptRoot\wzload.ps1"
$root = $wz.WzNode
foreach ($f in $Folders) {
    $n = $root.FindNodeByPath($f)
    $wz.LoadWzFolder("$dataDir\$f", [ref]$n, $false)
}

function Format-Value($v) {
    if ($null -eq $v) { return '' }
    switch ($v.GetType().Name) {
        'Wz_Png'    { return "PNG $($v.Width)x$($v.Height) fmt=$($v.Format)" }
        'Wz_Vector' { return "vec($($v.X),$($v.Y))" }
        'Wz_Uol'    { return "uol->$($v.Uol)" }
        'Wz_Sound'  { return "sound $($v.Ms)ms" }
        'String'    { if ($v.Length -gt 120) { return "'" + $v.Substring(0, 120) + "...'" } return "'$v'" }
        default     { return "$v" }
    }
}

function Show-Tree($node, [int]$depth) {
    if ($depth -gt $MaxDepth) { return }
    foreach ($c in $node.Nodes) {
        ('  ' * $depth) + $c.Text + '  ' + (Format-Value $c.Value)
        Show-Tree $c ($depth + 1)
    }
}

foreach ($p in $Paths) {
    $imgName, $sub = $p -split '\\', 2
    $imgNode = $null
    foreach ($f in $Folders) {
        if (-not $imgNode) { $imgNode = $root.FindNodeByPath("$f\$imgName") }
    }
    $img = Open-Img $imgNode
    $target = $img.Node
    if ($sub) { $target = $img.Node.FindNodeByPath($sub) }
    "=== $p"
    Show-Tree $target 1
}
