<#
.SYNOPSIS
    Build the folder a game VM runs the tests/live checks from.

.DESCRIPTION
    A VM has the bot's folder and its Python environment: no checkout, no uv, no pytest.
    This writes a self-contained folder (default dist\live-check) from the checkout it is run in:
      1. the tracked files the checks read: main.py, pyproject.toml, src, tests, assets,
         resources and the source of the packages the bot uses (-Package);
      2. pytest, unpacked into live-deps (for the VM's Python version and 64-bit Windows);
      3. live_run.py, run-live-checks.cmd and run-one-live-check.cmd from scripts\vm\live-check.

    The rune model is a Git LFS file: fetch it first (git lfs pull), or the rune check
    has no model to load. Copy the folder into a VM that is off, as C:\funkytown\live-check:

        .\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple2 -RunOnce None -GuestFolder "<OutDir>=live-check"

    Then someone at the VM runs C:\funkytown\live-check\run-live-checks.cmd
    (docs\runbooks\vm-live-check.md).

.EXAMPLE
    .\scripts\vm\Build-LiveCheckBundle.ps1
#>
[CmdletBinding()]
param(
    # packages whose source goes into the bundle: the ones the legacy bot uses. The offline
    # tools (assettools, devtools) are not on a VM, and no live check may need them.
    [string[]]$Package = @('contracts', 'core', 'input', 'vision', 'solver'),
    [string]$PythonVersion = '3.11',
    # default: dist\live-check in the repository
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = (Resolve-Path (Join-Path $here '..\..')).Path
if (-not $OutDir) { $OutDir = Join-Path $repo 'dist\live-check' }
if (Test-Path $OutDir) { Remove-Item -Recurse -Force $OutDir }
New-Item -ItemType Directory -Force $OutDir | Out-Null

$paths = @('main.py', 'pyproject.toml', 'src', 'tests', 'assets', 'resources') + ($Package | ForEach-Object { "packages/$_/src" })
$tracked = @(& git -C $repo ls-files -- $paths)
if ($LASTEXITCODE -ne 0 -or -not $tracked) { throw 'git ls-files gave no files: run this from a checkout' }
$bytes = 0
foreach ($rel in $tracked) {
    $target = Join-Path $OutDir $rel
    New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo $rel) -Destination $target
    $bytes += (Get-Item -LiteralPath $target).Length
}
Write-Host "copied $($tracked.Count) tracked files ($([int]($bytes / 1MB)) MB)"

$model = Get-ChildItem -Path (Join-Path $OutDir 'assets\detection\rune') -Filter '*.onnx' -ErrorAction SilentlyContinue | Select-Object -First 1
if ($model -and $model.Length -lt 1MB) { Write-Warning "the rune model in the bundle is $($model.Length) bytes: a Git LFS pointer (run 'git lfs pull' first)" }

& uv pip install --quiet --target (Join-Path $OutDir 'live-deps') --python-version $PythonVersion --python-platform x86_64-pc-windows-msvc pytest
if ($LASTEXITCODE -ne 0) { throw 'pytest could not be put into live-deps' }
Copy-Item -Path (Join-Path $here 'live-check\*') -Destination $OutDir
Write-Host "bundle ready: $OutDir"
