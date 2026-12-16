# Adding a game VM

How Maple3 was built, and how to build the next one. Everything runs on the Hyper-V host.
The scripts are in `scripts/vm/`. Nothing is downloaded, and the host never logs on to a
guest: files go in on DVDs or through the guest's disk while it is off, and the guest
reports back through the Hyper-V key-value exchange.

## Before you start: capacity
Measure with the existing VMs farming.

| Resource | What to check |
|---|---|
| Memory | Each VM holds its memory for itself (GPU-PV needs fixed memory). The host must keep enough for its own programs after every VM has taken its share. |
| Disk | A new VM is about 25 GB after Windows and about 100 GB with the game. The existing disks keep growing up to their maximum size. |
| CPU, GPU | One game client used about 10% of 4 vCPUs and a sixth of the GTX 1070 Ti when Maple3 was added. |

Sizes in use: 4 vCPU, 6 GB fixed memory, a fixed 12 GB page file, a 160 GB disk that grows
as used (the game alone is 75 GB). The page file is fixed because the game reserves about 6 GB it never touches,
and with 6 GB of memory the automatic page file can end up too small for that.

Every VM needs its own name, address on the Funkytown switch and MAC:

| VM | Address | MAC |
|---|---|---|
| Maple | 10.0.100.10 | 00155D640A0A |
| Maple2 | 10.0.100.11 | 00155D640A0B |
| Maple3 | 10.0.100.12 | 00155D640A0C |

## 1. Create the VM (no elevation)
```powershell
.\scripts\vm\New-GameVm.ps1 -VMName Maple3 -StaticIP 10.0.100.12 -FunkytownMac 00155D640A0C
```
Creates the VM switched off, with two extra DVDs: the answer file with the setup scripts,
and the host's NVIDIA driver files. It refuses if the name, the MAC or the address is in
use, or if the disk has too little room.

## 2. Install Windows (no elevation, about 25 minutes)
```powershell
.\scripts\vm\Start-GameVmInstall.ps1 -VMName Maple3
.\scripts\vm\Get-GuestSetupState.ps1 -VMName Maple3 -WaitFor ready -TimeoutMin 60
```
- `Start-GameVmInstall.ps1` refuses to start when the host has less memory available than
  the VM's share plus 1 GB. It sends Enter to the VM's own boot screen, which waits for a
  key before it boots the Windows DVD.
- The install is unattended. At first logon `answer/Invoke-FirstLogon.ps1` sets the
  address, the firewall rules, the page file and the power settings, turns automatic
  Windows updates off, copies the GPU driver files in, and restarts. After the restart `Invoke-GuestNewVm.ps1` reports the result.
- **Go on only when** the state shows `MapleSetupStage = ready`, `MapleSetupFailed = none`,
  and `MapleGpu` names the NVIDIA card with status OK and code 0.

Windows is installed without activation. Activating it is the owner's to do.

## 3. The game from the host (elevated; the new VM is off, no other VM is touched)
```powershell
.\scripts\vm\Copy-HostFolderToGuest.ps1 -VMName Maple3 `
    -Folder 'C:\Program Files (x86)\Wizet\MapleStorySEA' -ExcludeDir '*.$$$' -ExcludeFile '*.jpg', '*.log'
```
- The host's own install is the same client. Copying 75 GB took 8 minutes.
- Do not run it while the game or its patcher runs on the host.
- The game's registry entries are not copied: they hold the host's last login, and the
  game writes its own.
- A new Windows has no Microsoft Visual C++ runtime, which the game and the bot's compiled
  packages need. Add the host's cached packages to the same call and step 4 installs them:
  `-Folder '<Package Cache folder of vc_runtimeMinimum_x64.msi>=ProgramData\Maple\setup\runtimes\vcRuntimeMinimum_amd64'`,
  and the same for `vcRuntimeAdditional_amd64` and the two `x86` packages.
- For a VM made with a smaller disk, `-GrowDiskGB 160 -RemoveRecoveryPartition` grows the
  disk first. Windows Setup puts a recovery partition right behind the Windows volume;
  the switch saves its image to the Windows volume and deletes it, and refuses any other
  partition layout.

## 4. Bot and Python from the host (how Maple3 got them; no other VM is touched)
Build the bot folder on the host at the paths it has on the guest, then copy it in.
The environment is built from `uv.lock`, offline from uv's cache, so it has the same
package versions as a VM whose `/version` shows the same `lock_sha256`.
```powershell
# a clean Python at a path that exists on both machines (no site-packages, no Scripts)
robocopy "$env:LOCALAPPDATA\Programs\Python\Python311" C:\ProgramData\Maple\python311 /E /XD site-packages Doc Scripts __pycache__
# the tracked files of the commit to deploy -> C:\funkytown (without tests, docs, packages)
# then, in that commit's worktree:
$env:UV_PROJECT_ENVIRONMENT = 'C:\funkytown\.venv'
uv sync --frozen --offline --no-dev --no-editable --package funkytown --package maple-vision `
    --python C:\ProgramData\Maple\python311\python.exe
uv pip uninstall --python C:\funkytown\.venv funkytown   # the bot runs from its folder, not as a package
# elevated, new VM off:
.\scripts\vm\Copy-HostFolderToGuest.ps1 -VMName Maple3 -Folder C:\funkytown, C:\ProgramData\Maple\python311, `
    '<folder with Funkytown.task.xml and Start-Bot.cmd>=ProgramData\Maple\setup'
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple3 -RunOnce Invoke-GuestAppSetup.ps1 -WriteStamp -BotSource <worktree>
```
- `Funkytown.task.xml` needs one `Exec` action; on Maple3 it runs `Start-Bot.cmd`, which
  starts `C:\funkytown\.venv\Scripts\python.exe main.py` with the environment first on
  `PATH`. `uv run` is not used there: the bot folder has no workspace packages to resolve.
- A file `next-run-once.txt` in the setup folder lists what runs at the following logons, one
  script name a line, each followed by a restart: `Invoke-GuestDebloat.ps1` (removes apps and
  services a bot VM does not need), then `Invoke-GuestInputFix.ps1` (the input self-test).
- Known rough edges, seen on Maple3: after the input self-test the bot was not running
  until the next restart (the self-test stops the bot and its restart of the task did not
  take), and the diagnostics page on port 8378 did not come up (it was started with the
  Windows Store's `python.exe` stub). Restart the VM once after the self-test.

## 4b. Or: bot and Python from an existing VM (elevated; the source VM is down for a few minutes)
**`Copy-GuestAppLayer.ps1` has never been run**, only reviewed and syntax-checked: Maple3 got
everything from the host (steps 3 and 4). Prefer those, and watch the first run closely.

```powershell
.\scripts\vm\Copy-GuestAppLayer.ps1 -From Maple2 -To Maple3 -SkipGame -ReportDir C:\temp\maple3
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple3 -RunOnce Invoke-GuestAppSetup.ps1
.\scripts\vm\Get-GuestSetupState.ps1 -VMName Maple3 -WaitFor 'app setup: done' -TimeoutMin 20
```
- The source VM's disk is opened read-only. Its logins, presets and device settings are
  not copied; the new VM gets only the shared parts of `config.json`.
- `Invoke-GuestAppSetup.ps1` installs the Interception input driver and the Visual C++
  runtime, registers the task that starts the bot at logon, imports the bot's compiled
  packages as a check, and restarts the VM.
- **Go on only when** `MapleInputDriver`, `MapleRuntimes`, `MapleBotTask` and
  `MapleImports` show no `FAILED`.
- The Visual C++ packages install only with `VSEXTUI=1` on the `msiexec` line; without it
  they stop with exit 1603 ("please run Setup.exe"). A failed import usually means a missing Microsoft runtime; ask the owner
  before downloading an installer.
- After the restart the bot's status page answers: `GET http://<address>:8377/status`.

## 5. With the owner at the VM
1. Input devices: `Repair-GuestOffline.ps1 -VMName Maple3 -RunOnce Invoke-GuestInputFix.ps1`
   finds the working Interception slots. It presses F24 and moves the mouse a few pixels
   inside that VM.
2. The owner starts the game, logs in and sets the presets in the bot's window.
3. Display with nobody watching: `docs/runbooks/hyperv-headless-display.md`.

## Known risk: the first game start on a new VM
On 2026-12-16 the first Maple3 blue-screened (stop 0x3B in `dxgkrnl`) about 2.5 minutes after
each logon with the game open, and one of those crashes took the host down with it (stop 0x50
in the NVIDIA driver). The cause is unknown; a newer Windows in the guest was ruled out. Maple3
was rebuilt, and the game has not run on the rebuild yet. So for the first game start:
- the owner is at the PC, and no other VM is farming;
- leave the new VM's internet adapter unplugged until then, so its bot cannot open the game.

## Changing memory later
```powershell
.\scripts\vm\Repair-GuestOffline.ps1 -VMName Maple3 -RunOnce None -MemoryGB 6 -PageFileMb 12288
```
shuts the VM down, sets both, and starts it again.

## After a host GPU driver update
The guests use copies of the host's driver files, and GPU-PV fails in every guest when
the versions differ. Keep automatic driver updates off on the host. After a deliberate
update, each guest needs the new files in `C:\Windows\System32\HostDriverStore\FileRepository`
and the new `nv*` files in `System32` and `SysWOW64` (what `New-GameVm.ps1` puts on the
driver DVD), copied in while the VM is off.

## What is deliberately not done
- No Windows activation script, no change to Windows Defender, no blank-password logon
  over the network, no downloads on the guest.
- Automatic Windows updates are off on the game VMs, at the owner's word. Install them by hand.
