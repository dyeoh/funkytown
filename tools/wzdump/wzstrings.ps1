param([string]$Pattern = 'Lie Detector|lie detector', [int]$MaxHits = 200)
# Search every String/*.img (and UI text nodes) for string VALUES matching $Pattern.
. "$PSScriptRoot\wzload.ps1"
$root = $wz.WzNode
foreach ($f in 'String', 'UI') {
    $n = $root.FindNodeByPath($f)
    $wz.LoadWzFolder("$dataDir\$f", [ref]$n, $false)
}
$script:hits = 0

function Search-Values($node) {
    foreach ($c in $node.Nodes) {
        if ($script:hits -ge $MaxHits) { return }
        $v = $c.Value
        if ($v -is [string] -and $v -match $Pattern) {
            $script:hits++
            "$($c.FullPath)`t$($v -replace '\s+', ' ')"
        }
        Search-Values $c
    }
}

foreach ($imgNode in $root.FindNodeByPath('String').Nodes) {
    if ($imgNode.Text -notlike '*.img') { continue }
    $img = Open-Img $imgNode
    if (-not $img) { continue }
    Search-Values $img.Node
    $img.Unextract()
}
"hits: $script:hits"
