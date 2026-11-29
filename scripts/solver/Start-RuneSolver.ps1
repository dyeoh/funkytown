<#
.SYNOPSIS
    Run the rune solver (bubut FastAPI app) for the Hyper-V game VMs, in a visible console.

.DESCRIPTION
    Serves POST /predict on the host's VM-switch address only, so the VMs
    (10.0.100.x, rune_solver.base_url = http://10.0.100.1:8001) can reach it but
    the LAN cannot. Output goes to this console and is appended to -LogFile.

    Until P3 moves the solver into packages/solver, it runs from a bubut checkout
    (-SolverDir, or $env:MAPLE_SOLVER_DIR) with that checkout's own .venv.

.EXAMPLE
    .\Start-RuneSolver.ps1 -SolverDir C:\path\to\bubut
#>
[CmdletBinding()]
param(
    [string]$SolverDir = $env:MAPLE_SOLVER_DIR,
    [string]$Listen = '10.0.100.1',
    [int]$Port = 8001,
    [string]$LogFile = (Join-Path $env:LOCALAPPDATA 'funkytown\rune-solver.log'),
    # the vEthernet adapter can come up after logon; wait this long for -Listen
    [int]$AddressWaitSec = 300
)

$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = "Rune solver - ${Listen}:$Port"

if (-not $SolverDir) { throw 'Pass -SolverDir or set MAPLE_SOLVER_DIR to the bubut checkout' }
$uvicorn = Join-Path $SolverDir '.venv\Scripts\uvicorn.exe'
if (-not (Test-Path $uvicorn)) { throw "uvicorn not found at $uvicorn (run 'uv sync' in $SolverDir)" }

$deadline = (Get-Date).AddSeconds($AddressWaitSec)
while (-not (Get-NetIPAddress -IPAddress $Listen -ErrorAction SilentlyContinue)) {
    if ((Get-Date) -gt $deadline) { throw "$Listen not present after ${AddressWaitSec}s" }
    Write-Host "waiting for $Listen ..."
    Start-Sleep -Seconds 5
}

New-Item -ItemType Directory -Force (Split-Path $LogFile) | Out-Null
$banner = "=== $(Get-Date -Format s) rune solver on ${Listen}:$Port from $SolverDir ==="
Write-Host $banner
Add-Content -Path $LogFile -Value $banner -Encoding utf8

Set-Location $SolverDir
# 2>&1 merges uvicorn's stderr (where it logs) into the pipeline; Tee shows and logs it.
# Native stderr lines become ErrorRecords in PS 5.1, so don't let them stop the script.
$ErrorActionPreference = 'Continue'
& $uvicorn pytorch_solver:app --host $Listen --port $Port 2>&1 |
    ForEach-Object { "$_" } |
    Tee-Object -FilePath $LogFile -Append
exit $LASTEXITCODE
