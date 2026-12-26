<#
.SYNOPSIS
    Build the bundle a game VM runs the watch-only agent from (ADR-0011).

.DESCRIPTION
    Writes a self-contained folder (default dist\agent-bundle) from the checkout it is run in:
      1. python\: an interpreter of its own (a uv-managed Python, without tkinter, pip and tests);
      2. python\Lib\site-packages: the locked wheels of maple-agent's dependencies and the
         workspace packages at this commit;
      3. assets\: both manifests and only the pictures and models a watch-only agent reads;
      4. the starters from scripts\vm\agent-bundle;
      5. bundle_manifest.json (every file with its size and SHA-256) and build_stamp.json.

    Nothing on the VM is used but Windows: python311._pth fixes the interpreter's search path to
    this folder, whatever PYTHONPATH or the registry say.

    Left out on purpose: the Interception package (an agent from this bundle can only watch, and
    the package comes from git, not from PyPI), opencv-python (windows-capture asks for it; the
    headless build of the same version gives the same cv2) and OpenCV's video reader.

    Everything from the internet comes through uv: the Python named below and the wheels of
    uv.lock, checked against its hashes. uv keeps them, so a second build needs no network.

    How it gets onto a VM and what to start there: docs\runbooks\agent-watch-only.md.

.EXAMPLE
    .\scripts\vm\Build-AgentBundle.ps1
#>
[CmdletBinding()]
param(
    # workspace packages the agent is made of; the offline tools (assettools, devtools) stay out
    [string[]]$Package = @('maple-contracts', 'maple-core', 'maple-vision', 'maple-input', 'maple-solver', 'maple-agent'),
    [string]$PythonVersion = '3.11.15',
    # locked dependencies that are not put in, see above
    [string[]]$LeaveOut = @('interception-python', 'opencv-python'),
    # default: dist\agent-bundle in the repository
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = (Resolve-Path (Join-Path $here '..\..')).Path
if (-not $OutDir) { $OutDir = Join-Path $repo 'dist\agent-bundle' }
$parts = Join-Path $repo 'dist\bundle-parts'  # the interpreter as uv unpacks it, our wheels, the requirements
(Get-Process -Id $PID).PriorityClass = 'BelowNormal'  # game VMs run on this machine; what it starts inherits it

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    # native tools report on stderr; only the exit code says whether they failed
    $ErrorActionPreference = 'Continue'
    & $Command 2>&1 | ForEach-Object { "$_" } | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)" }
}

function Remove-IfThere([string]$Path) {
    if (Test-Path $Path) { Remove-Item -Recurse -Force $Path }
}

function Copy-Interpreter([string]$Target) {
    $store = Join-Path $parts 'python'
    Invoke-Checked "getting Python $PythonVersion" { uv python install $PythonVersion --install-dir $store --no-bin --no-registry }
    $source = Join-Path $store "cpython-$PythonVersion-windows-x86_64-none"
    if (-not (Test-Path (Join-Path $source 'python.exe'))) { throw "uv put no Python $PythonVersion into $source" }
    Copy-Item -Path $source -Destination $Target -Recurse
    # what no agent uses: the window toolkit, pip, the headers and Python's own tests
    foreach ($rel in 'tcl', 'include', 'libs', 'Scripts', 'BUILD', 'pythonw.exe', 'Lib\tkinter', 'Lib\idlelib', 'Lib\turtledemo',
        'Lib\turtle.py', 'Lib\ensurepip', 'Lib\lib2to3', 'Lib\test', 'Lib\site-packages', 'DLLs\tcl86t.dll', 'DLLs\tk86t.dll', 'DLLs\_tkinter.pyd') {
        Remove-IfThere (Join-Path $Target $rel)
    }
    Get-ChildItem -Path (Join-Path $Target 'DLLs') -Filter '_test*.pyd' | Remove-Item -Force
    Get-ChildItem -Path $Target -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
    # with this file Python takes its search path from here alone: no PYTHONPATH, no registry, no user folder
    $name = 'python' + (($PythonVersion -split '\.')[0..1] -join '') + '._pth'
    [System.IO.File]::WriteAllText((Join-Path $Target $name), "Lib`nDLLs`nLib\site-packages`n")
}

function Install-Dependencies([string]$Python, [string]$Site) {
    $locked = Join-Path $parts 'requirements.txt'
    $exportArgs = @('export', '--frozen', '--no-dev', '--no-emit-workspace', '--package', 'maple-agent', '--format', 'requirements-txt', '-o', $locked)
    foreach ($name in $LeaveOut) { $exportArgs += @('--no-emit-package', $name) }
    Invoke-Checked 'exporting the locked requirements' { uv @exportArgs --quiet }
    Invoke-Checked 'installing the locked wheels' {
        uv pip install --python $Python --target $Site --requirement $locked --require-hashes --no-deps --only-binary ':all:' --link-mode copy
    }
}

function Install-OurPackages([string]$Python, [string]$Site) {
    $wheels = Join-Path $parts 'wheels'
    Remove-IfThere $wheels
    foreach ($name in $Package) {
        Invoke-Checked "building $name" { uv build --package $name --wheel --out-dir $wheels --quiet }
    }
    $files = @(Get-ChildItem -Path $wheels -Filter *.whl | ForEach-Object { $_.FullName })
    if ($files.Count -ne $Package.Count) { throw "built $($files.Count) wheels, not $($Package.Count)" }
    Invoke-Checked 'installing our packages' { uv pip install --python $Python --target $Site --no-deps --no-index --link-mode copy @files }
}

function Remove-Unused([string]$Site) {
    Remove-IfThere (Join-Path $Site 'bin')  # command-line tools of the packages
    Get-ChildItem -Path (Join-Path $Site 'cv2') -Filter 'opencv_videoio_ffmpeg*.dll' | Remove-Item -Force
    Get-ChildItem -Path (Join-Path $Site 'numpy') -Recurse -Directory -Filter 'tests' | Remove-Item -Recurse -Force
    # where a wheel was installed from: a path on this PC
    Get-ChildItem -Path $Site -Recurse -Filter 'direct_url.json' | Remove-Item -Force
}

Push-Location $repo
try {
    $commit = (& git rev-parse --short HEAD).Trim()
    $branch = (& git rev-parse --abbrev-ref HEAD).Trim()
    $dirty = [bool](& git status --porcelain)
    if ($dirty) { Write-Warning 'the checkout has changes that are in no commit: the build stamp will say so' }
    $version = ((Select-String -Path 'pyproject.toml' -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -Last 1).Matches.Groups[1].Value)

    Remove-IfThere $OutDir
    New-Item -ItemType Directory -Force $OutDir, $parts | Out-Null
    $pythonDir = Join-Path $OutDir 'python'
    $python = Join-Path $pythonDir 'python.exe'
    $site = Join-Path $pythonDir 'Lib\site-packages'
    Copy-Interpreter $pythonDir
    Install-Dependencies $python $site
    Install-OurPackages $python $site
    Remove-Unused $site
    Invoke-Checked 'copying the assets' { & $python -B -m maple_agent.bundle assets --source (Join-Path $repo 'assets') --bundle $OutDir }
    # the parts that are loaded late, and that a trial without a game window does not reach
    Invoke-Checked 'loading the capture and the secret store' { & $python -B -c 'import windows_capture, keyring, maple_vision.capture.wgc, maple_agent.watch_check.__main__' }
    Copy-Item -Path (Join-Path $here 'agent-bundle\*') -Destination $OutDir
    Copy-Item -Path 'LICENSE' -Destination $OutDir
    # compiled here, once: the VM starts faster and writes nothing into the bundle. Without this PC's paths in them.
    Invoke-Checked 'compiling' { & $python -B -m compileall -q -j 1 --invalidation-mode unchecked-hash -s $OutDir -p '.' (Join-Path $pythonDir 'Lib') }
    $sealArgs = @('--bundle', $OutDir, '--version', $version, '--commit', $commit, '--branch', $branch,
        '--lock-sha256', (Get-FileHash -Algorithm SHA256 'uv.lock').Hash.ToLower())
    if ($dirty) { $sealArgs += '--dirty' }
    Invoke-Checked 'sealing' { & $python -B -m maple_agent.bundle seal @sealArgs }
    Invoke-Checked 'checking the bundle' { & $python -B -m maple_agent.bundle check --bundle $OutDir }
}
finally { Pop-Location }

$all = @(Get-ChildItem -Path $OutDir -Recurse -File)
Write-Host ("bundle ready: {0} files, {1:N1} MB -> {2}" -f $all.Count, (($all | Measure-Object -Property Length -Sum).Sum / 1MB), $OutDir)
