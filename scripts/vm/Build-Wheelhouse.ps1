<#
.SYNOPSIS
    Build the wheelhouse a game VM installs the new packages from, offline.

.DESCRIPTION
    Run on the host, from the repository. Writes to -OutDir (default dist\wheelhouse):
      1. wheels of the workspace packages the legacy bot now uses (-Package);
      2. wheels of every dependency of those packages, at the versions and hashes
         of uv.lock, for 64-bit Windows and the VM's Python (-PythonVersion).
         Packages named in -GuestHasDependencies are built, but their dependencies
         are left out: the VM has had them since before the rewrite, as the legacy
         bot's own (maple-input needs only the Interception package, which comes
         from a git source and cannot be downloaded as a hashed wheel; maple-solver
         needs numpy and OpenCV, which maple-vision brings, and requests);
      3. requirements.txt (pinned, with hashes) and wheelhouse.json (file list with
         sha256) so the guest and the deploy tool can check what they got.

    The VM installs from this folder only (Invoke-GuestInstall.ps1): no network.
    The host must run the same Python minor version as -PythonVersion, because
    the lock's platform markers are evaluated here.

.EXAMPLE
    .\scripts\vm\Build-Wheelhouse.ps1
#>
[CmdletBinding()]
param(
    [string[]]$Package = @('maple-contracts', 'maple-core', 'maple-vision', 'maple-input', 'maple-solver'),
    # packages of -Package whose dependencies the VM already has (they are not exported or downloaded)
    [string[]]$GuestHasDependencies = @('maple-input', 'maple-solver'),
    [string]$PythonVersion = '3.11',
    # default: dist\wheelhouse in the repository
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
# resolved here, not in the parameter default: $PSScriptRoot is empty there under powershell -File
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = (Resolve-Path (Join-Path $here '..\..')).Path
if (-not $OutDir) { $OutDir = Join-Path $repo 'dist\wheelhouse' }

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    # native tools report on stderr; only the exit code says whether they failed
    $ErrorActionPreference = 'Continue'
    & $Command 2>&1 | ForEach-Object { "$_" } | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)" }
}

$hostPython = (& python -c "import sys; print('%d.%d' % sys.version_info[:2])").Trim()
if ($hostPython -ne $PythonVersion) {
    throw "this host runs Python $hostPython; the wheelhouse is for $PythonVersion (markers are evaluated here)"
}

if (Test-Path $OutDir) { Remove-Item -Recurse -Force $OutDir }
New-Item -ItemType Directory -Force $OutDir | Out-Null

Push-Location $repo
try {
    foreach ($name in $Package) {
        Invoke-Checked "building $name" { uv build --package $name --wheel --out-dir $OutDir }
    }
    $requirements = Join-Path $OutDir 'requirements.txt'
    $exportArgs = @('export', '--frozen', '--no-dev', '--no-emit-workspace', '--format', 'requirements-txt', '-o', $requirements)
    foreach ($name in $Package) {
        if ($GuestHasDependencies -notcontains $name) { $exportArgs += @('--package', $name) }
    }
    Invoke-Checked 'exporting the locked requirements' { uv @exportArgs }

    $abi = 'cp' + $PythonVersion.Replace('.', '')
    Invoke-Checked 'downloading the locked wheels' {
        python -m pip download --requirement $requirements --dest $OutDir --only-binary=:all: `
            --platform win_amd64 --python-version $PythonVersion --implementation cp --abi $abi --abi abi3 --abi none `
            --require-hashes --disable-pip-version-check
    }
}
finally { Pop-Location }

$files = @(Get-ChildItem -Path $OutDir -Filter *.whl | Sort-Object Name | ForEach-Object {
        [ordered]@{ file = $_.Name; sha256 = (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(); bytes = $_.Length }
    })
$manifest = [ordered]@{
    python     = $PythonVersion
    platform   = 'win_amd64'
    packages   = $Package
    commit     = (& git -C $repo rev-parse --short HEAD).Trim()
    lock_sha256 = (Get-FileHash -Algorithm SHA256 (Join-Path $repo 'uv.lock')).Hash.ToLower()
    wheels     = $files
}
[System.IO.File]::WriteAllText((Join-Path $OutDir 'wheelhouse.json'), ($manifest | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
$total = ($files | ForEach-Object { $_.bytes } | Measure-Object -Sum).Sum
Write-Host ("wheelhouse: {0} wheels, {1:N1} MB -> {2}" -f $files.Count, ($total / 1MB), $OutDir)
