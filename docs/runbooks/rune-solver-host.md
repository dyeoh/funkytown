# Rune solver on the Hyper-V host

The game VMs send rune screenshots to `POST /predict` on the solver. It runs on the
Hyper-V host, listening only on the VM switch address, so the VMs can reach it and
the LAN can't. On each VM, `rune_solver.base_url` = `http://10.0.100.1:8001`.

Until P3 moves the solver into `packages/solver`, it runs from a **bubut** checkout
(the YOLOv4 rune model plus its FastAPI app) with that checkout's own `.venv`.

## Run it once (visible console)
```powershell
.\scripts\solver\Start-RuneSolver.ps1 -SolverDir C:\path\to\bubut
```
- Output shows in the console window and is appended to `%LOCALAPPDATA%\funkytown\rune-solver.log`.
- Close the window to stop it.

## Start it at logon (no admin needed)
```powershell
.\scripts\solver\Register-RuneSolverTask.ps1 -SolverDir C:\path\to\bubut -Start
.\scripts\solver\Register-RuneSolverTask.ps1 -Unregister
```
- Registers the per-user scheduled task **Funkytown Rune Solver**. It starts at logon in a normal, visible console window, and is restarted (up to 10 times, one minute apart) if it exits.
- The task points at this checkout's script path. Re-run it after moving or merging the checkout.

## Check it
```powershell
Invoke-WebRequest -UseBasicParsing http://10.0.100.1:8001/   # {"message":"hi this is the root"}
Get-NetTCPConnection -State Listen -LocalPort 8001
```
- On a VM, the bot logs `[Rune] Failed to connect to rune solver API` if it can't reach the solver.

## Firewall
- The VM switch adapter (`vEthernet (Funkytown)`) is a **Public** network, so Windows blocks inbound connections from the VMs unless a rule allows them.
- The narrowest rule (needs an elevated prompt):
  ```powershell
  New-NetFirewallRule -DisplayName 'Funkytown rune solver (VM network)' -Direction Inbound -Protocol TCP `
    -LocalPort 8001 -LocalAddress 10.0.100.1 -RemoteAddress 10.0.100.0/24 `
    -InterfaceAlias 'vEthernet (Funkytown)' -Action Allow
  ```
- The solver has no authentication, so keep the rule limited to the VM subnet.
