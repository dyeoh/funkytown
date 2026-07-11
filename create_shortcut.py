"""Creates a desktop shortcut that can run Auto Maple from anywhere.

Also installs the Interception keyboard/mouse driver on first run, if not
already present, since it requires the same admin elevation this script
already performs for shortcut creation.
"""

import argparse
import ctypes
import os
import subprocess
import sys

import win32com.client as client

MAX_DEPTH = 1       # Run at most MAX_DEPTH additional times
DRIVER_INSTALLER = os.path.join(
    'resources', 'drivers', 'interception', 'install-interception.exe'
)
DRIVER_INSTALL_FLAG = '/install'
DEVICE_RESTART_SETTLE_MS = 500  # Gap between disabling and re-enabling keyboard/mouse

# Disables then re-enables the keyboard/mouse device stack so Windows reloads
# UpperFilters without a full reboot. Captures device handles before disabling
# since Get-PnpDevice -Status OK won't match them anymore afterward.
_RESTART_INPUT_DEVICES_PS = (
    "$d = Get-PnpDevice -Class Keyboard,Mouse -Status OK; "
    "$d | Disable-PnpDevice -Confirm:$false; "
    f"Start-Sleep -Milliseconds {DEVICE_RESTART_SETTLE_MS}; "
    "$d | Enable-PnpDevice -Confirm:$false"
)


def is_admin() -> bool:
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def run_as_admin():
    if args.depth < MAX_DEPTH:
        print('\n[!] Insufficient privileges, re-running as administrator')
        ctypes.windll.shell32.ShellExecuteW(
            None,
            'runas',
            sys.executable,
            ' '.join(sys.argv + [f'--depth {args.depth + 1}']),
            None,
            1
        )
        print(' ~  Finished setting up Funky Town')
    exit(0)


def install_interception_driver():
    """Install the Interception driver if it isn't already present.

    Requires admin rights; elevates via run_as_admin() if needed. A reboot
    is required before the driver actually loads, so the user is prompted
    to reboot now rather than the script forcing one.
    """
    from interception.interception import Interception

    if Interception().valid:
        print('\n[~] Interception driver already installed, skipping.')
        return

    print('\n[~] Interception driver not detected, installing:')
    if not is_admin():
        run_as_admin()

    result = subprocess.run(
        [DRIVER_INSTALLER, DRIVER_INSTALL_FLAG], capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f' -  Driver install failed (exit code {result.returncode}): {result.stderr}')
        return

    print(' ~  Interception driver installed successfully')
    print(' -  The driver needs a reboot to load, unless you restart just')
    print('    the keyboard/mouse device stack instead (no reboot needed).')
    choice = input(
        ' -  [R]eboot now, [D]isable+re-enable devices now, or [Enter] to skip: '
    ).strip().lower()

    if choice == 'r':
        subprocess.run(['shutdown', '/r', '/t', '0'])
    elif choice == 'd':
        print(' -  Your keyboard and mouse will briefly stop responding.')
        print('    If they do not come back, reconnect them or reboot manually.')
        if input('    Continue? [y/N] ').strip().lower() == 'y':
            if restart_input_devices():
                print(' ~  Devices restarted — driver should now be active.')
            else:
                print(' -  Restart failed; please reboot manually.')
        else:
            print(' -  Skipped. Remember to reboot before running Funky Town.')
    else:
        print(' -  Remember to reboot before running Funky Town.')


def restart_input_devices() -> bool:
    """Disable then re-enable the keyboard/mouse device stack via PowerShell.

    Forces Windows to reload UpperFilters (picking up the newly installed
    driver) without a full reboot. Requires admin rights. Returns True on
    success.
    """
    result = subprocess.run(
        ['powershell', '-NoProfile', '-Command', _RESTART_INPUT_DEVICES_PS],
        capture_output=True, text=True
    )
    return result.returncode == 0


def create_desktop_shortcut():
    """Creates and saves a desktop shortcut using absolute paths"""
    print('\n[~] Creating desktop shortcut for Funky Town:')
    cwd = os.getcwd()
    target = os.path.join(os.environ['WINDIR'], 'System32', 'cmd.exe')

    flag = "/c"
    if args.stay:
        flag = "/k"
        print(" -  Leaving command prompt open after program finishes")

    venv_python = os.path.join(cwd, '.venv', 'Scripts', 'python.exe')
    if os.path.isfile(venv_python):
        python_cmd = f'"{venv_python}"'
    else:
        print(' -  .venv not found, falling back to PATH python (run `uv sync` first)')
        python_cmd = 'python'

    shell = client.Dispatch('WScript.Shell')
    shortcut_path = os.path.join(shell.SpecialFolders('Desktop'), 'Funky Town.lnk')
    shortcut = shell.CreateShortCut(shortcut_path)
    shortcut.Targetpath = target
    shortcut.Arguments = flag + f' \"cd {cwd} & {python_cmd} main.py\"'
    shortcut.IconLocation = os.path.join(cwd, 'assets', 'app', 'funky.ico')
    try:
        shortcut.save()
    except Exception:
        run_as_admin()

    # Enable "run as administrator"
    with open(shortcut_path, 'rb') as lnk:
        arr = bytearray(lnk.read())

    arr[0x15] = arr[0x15] | 0x20        # Set the 6th bit of 21st byte to 1

    with open(shortcut_path, 'wb') as lnk:
        lnk.write(arr)
        print(' -  Enabled the "Run as Administrator" option')
    print(' ~  Successfully created Funky Town shortcut')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--depth', type=int, default=0)
    parser.add_argument('--stay', action='store_true')
    args = parser.parse_args()

    install_interception_driver()
    create_desktop_shortcut()
