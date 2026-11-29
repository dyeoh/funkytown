# Runbook: headless display on Hyper-V game VMs

## Symptom
- VMConnect shows *"video remoting was disconnected"* (GPU-PV VMs).
- The bot's `/screenshot` is frozen (the taskbar clock doesn't move) or the desktop is
  narrower than the 1366×768 capture (black band on the right).
- Logs show `[LoginScreen] Login screen detected, entering credentials...` and then
  `Did not transition to channel select` ×3. The credential clicks landed off-screen.

## Cause
With no viewer attached, the guest console falls back to a small default mode,
and a disconnected RDP session stops rendering. MapleStory's 1366×768 window no
longer fits on screen, so capture and input both break.

## Fix (once per VM)
1. Connect: `mstsc /v:<vm-ip>`. Sign in yourself; Windows autologon (user `funkytown`) is
   already configured by `vm-bootstrap.ps1`.
2. Copy `scripts/vm/Set-HeadlessDisplay.ps1` into the VM and run it from an **elevated** PowerShell:
   ```powershell
   .\Set-HeadlessDisplay.ps1            # 1920x1080, re-applied at every logon
   ```
   It registers two scheduled tasks:
   - `Maple-DisplayMode`: re-applies the resolution at logon.
   - `Maple-KeepConsole`: on every RDP disconnect, SYSTEM runs `tscon <id> /dest:console`.
3. Close the RDP window. The session moves to the console and keeps rendering.
4. Check from the host:
   `Invoke-WebRequest http://<vm-ip>:8377/screenshot -OutFile s.jpg`. The clock should
   advance between two shots, and the game window should be fully on screen.
5. Auto-login: restart the client (or press F3 in the VM). `/logs` should show channel select.

## If the display still drops (virtual display driver)
Some GPU-PV setups render nothing without a monitor attached. In that case, install a
virtual display driver (an Indirect Display Driver, e.g. the open-source
*Virtual-Display-Driver*):
1. Download the release installer on the host, **verify its SHA-256 against the
   release page**, and copy it into the VM.
2. Run `.\Set-HeadlessDisplay.ps1 -VddInstaller <path> -VddSha256 <hash>`.
   The script never downloads anything itself.
3. Set the virtual monitor to 1920×1080 and make it the primary display.

## Notes
- Don't sign out of the VM. Closing RDP is enough; signing out stops the game.
- The display mode is per session. If you change the autologon user, re-run step 2 as that user.
- P2 (`vision` capture prober) detects stale frames and raises an Alert, so this
  failure shows up in monitoring instead of as silent failed logins.
