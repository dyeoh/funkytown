param(
    [string]$Pattern = '(?i)font|msdf|Gyeokdong|NotoSans',
    [string[]]$Folders = @('Etc', 'Base', 'UI'),
    [int]$MaxDepth = 3,
    [int]$MaxHits = 200
)
# Search node NAMES under any top-level Data folders (wzsearch.ps1 only covers UI + String).
. "$PSScriptRoot\wzload.ps1"
$root = $wz.WzNode
foreach ($f in $Folders) {
    $n = $root.FindNodeByPath($f)
    if (-not $n) { "missing folder node: $f"; continue }
    $wz.LoadWzFolder("$dataDir\$f", [ref]$n, $false)
}
$script:hits = 0

function Search-Node($node, [int]$depth) {
    if ($depth -gt $MaxDepth -or $script:hits -ge $MaxHits) { return }
    foreach ($c in $node.Nodes) {
        if ($c.Text -match $Pattern) {
            $script:hits++
            "HIT  $($c.FullPath)  [$($c.Nodes.Count) children]"
        }
        Search-Node $c ($depth + 1)
    }
}

foreach ($f in $Folders) {
    $n = $root.FindNodeByPath($f)
    if ($n) { Search-Node $n 0 }
}
"hits: $script:hits"
