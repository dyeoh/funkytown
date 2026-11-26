param([string]$Pattern = 'LieDetect|Violet|Macro|Captcha|AntiBot|Lie_|Polygraph', [int]$MaxDepth = 4)
. "$PSScriptRoot\wzload.ps1"
$root = $wz.WzNode
foreach ($f in 'UI', 'String') {
    $n = $root.FindNodeByPath($f)
    $wz.LoadWzFolder("$dataDir\$f", [ref]$n, $false)
}

function Search-Node($node, [int]$depth) {
    if ($depth -gt $MaxDepth) { return }
    foreach ($c in $node.Nodes) {
        if ($c.Text -match $Pattern) { "HIT  $($c.FullPath)  [$($c.Nodes.Count) children]" }
        Search-Node $c ($depth + 1)
    }
}

foreach ($imgNode in $root.FindNodeByPath('UI').Nodes) {
    if ($imgNode.Text -notlike '*.img') { continue }
    if ($imgNode.Text -match $Pattern) { "HIT  $($imgNode.FullPath)" }
    $img = Open-Img $imgNode
    if (-not $img) { continue }
    Search-Node $img.Node 1
    $img.Unextract()
}
