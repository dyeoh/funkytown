<#
.SYNOPSIS
    Runs once on a game VM at logon: install the new packages from the wheelhouse the
    host copied in, offline, and report the result.

.DESCRIPTION
    Copied to C:\ProgramData\Maple\setup\ and registered as a RunOnce by
    Repair-GuestOffline.ps1 -RunOnce Invoke-GuestInstall.ps1. It:
      1. plans the install into the bot's environment from C:\funkytown\wheelhouse only
         (no index, no network);
      2. refuses to go on if the plan would replace a COMPILED package that is already
         installed (numpy, opencv, ...): the bot may be running with its files loaded,
         and a half-replaced one would stop the bot from starting. Pure-Python packages
         may be upgraded (their files are not locked and the running bot keeps what it
         has loaded), and our own packages (maple-*) are always reinstalled, because
         their version number does not change between deploys;
      3. installs, then imports the new packages with the bot's own Python;
      4. writes the result to C:\funkytown\logs\debug\deploy\install_<time>.json, which
         the bot's status server serves under /debug (key debug/deploy).

    The legacy bot does not import the new packages until the adapter is deployed, so a
    failure here leaves the bot running exactly as before.
#>
[CmdletBinding()]
param(
    [string]$BotDir = 'C:\funkytown',
    [string[]]$Install = @('maple-vision'),
    # no quotes inside: they do not survive being passed to python.exe
    [string]$ImportTest = 'import maple_contracts, maple_core.timing, maple_core.bus, maple_core.logging, maple_vision.frames, maple_vision.capture.service, maple_vision.capture.wgc; import pydantic, structlog; print(pydantic.VERSION, structlog.__version__, maple_vision.__file__)'
)

$ErrorActionPreference = 'Continue'
$python = Join-Path $BotDir '.venv\Scripts\python.exe'
$wheelhouse = Join-Path $BotDir 'wheelhouse'
$outDir = Join-Path $BotDir 'logs\debug\deploy'
New-Item -ItemType Directory -Force $outDir | Out-Null
$stamp = Get-Date -Format yyyyMMdd_HHmmss
$result = [ordered]@{ started = (Get-Date).ToString('o'); ok = $false; stage = 'start'; python = $null; uv = $null; plan = @(); output = @(); import = $null }

function Save-Result {
    $result.finished = (Get-Date).ToString('o')
    # without a byte-order mark: the status server serves the file as it is
    $json = $result | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText((Join-Path $outDir "install_$stamp.json"), $json, (New-Object System.Text.UTF8Encoding($false)))
}

function Get-PackageName([string]$WheelFile) {
    # distribution name as pip and uv print it: lower case, runs of - _ . as one -
    return (($WheelFile -split '-')[0] -replace '[-_.]+', '-').ToLower()
}

function Invoke-Tool([string]$Exe, [string[]]$Arguments) {
    # returns the tool's output lines; $LASTEXITCODE says whether it failed
    return @(& $Exe @Arguments 2>&1 | ForEach-Object { "$_" })
}

try {
    if (-not (Test-Path $python)) { $result.stage = 'no bot python'; return }
    if (-not (Test-Path (Join-Path $wheelhouse 'wheelhouse.json'))) { $result.stage = 'no wheelhouse'; return }
    $result.python = (Invoke-Tool $python @('-c', 'import sys; print(sys.version)')) -join ' '

    $uv = @("$env:USERPROFILE\.local\bin\uv.exe", 'C:\Users\funkytown\.local\bin\uv.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $uv) { $uv = (Get-Command uv.exe -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
    if (-not $uv) { $result.stage = 'no uv on this machine'; return }
    $result.uv = (Invoke-Tool $uv @('--version')) -join ' '

    $manifest = Get-Content -Raw (Join-Path $wheelhouse 'wheelhouse.json') | ConvertFrom-Json
    $ours = @($manifest.packages)
    # wheels tagged none-any hold no compiled code
    $pure = @($manifest.wheels | Where-Object { $_.file -match '-none-any\.whl$' } | ForEach-Object { Get-PackageName $_.file })
    $common = @('pip', 'install', '--python', $python, '--offline', '--no-index', '--find-links', $wheelhouse)
    foreach ($name in $ours) { $common += @('--reinstall-package', $name) }
    $common += $Install
    $result.stage = 'plan'
    $plan = Invoke-Tool $uv ($common + '--dry-run')
    $result.plan = $plan
    if ($LASTEXITCODE -ne 0) { $result.stage = 'plan failed'; return }
    # a line " - name==version" is a package that would be removed or replaced
    $replaced = @($plan | Where-Object { $_ -match '^\s*-\s+(\S+)==' } | ForEach-Object { ($_ -replace '^\s*-\s+', '') })
    $refused = @($replaced | Where-Object { $name = ($_ -split '==')[0]; ($ours -notcontains $name) -and ($pure -notcontains $name) })
    $result.replaced = $replaced
    if ($refused.Count -gt 0) { $result.stage = 'refused: the plan replaces compiled packages the bot may be using'; $result.refused = $refused; return }

    $result.stage = 'install'
    $result.output = Invoke-Tool $uv $common
    if ($LASTEXITCODE -ne 0) { $result.stage = 'install failed'; return }

    $result.stage = 'import'
    $result.import = (Invoke-Tool $python @('-c', $ImportTest)) -join "`n"
    if ($LASTEXITCODE -ne 0) { $result.stage = 'import failed'; return }

    $result.stage = 'done'
    $result.ok = $true
}
catch {
    $result.stage = "error: $_"
}
finally {
    Save-Result
}
