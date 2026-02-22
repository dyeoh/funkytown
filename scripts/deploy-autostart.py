"""Deploy funkytown auto-start scheduled task to VMs via their bot API."""

import httpx
import sys

VMS = {
    "Maple": "10.0.100.10",
    "Maple2": "10.0.100.11",
}

# PowerShell command to register the scheduled task
PS_COMMAND = (
    "$python = 'C:\\Users\\Darren\\AppData\\Local\\Programs\\Python\\Python311\\python.exe'; "
    "$projectDir = 'C:\\Users\\Darren\\Desktop\\funkytown'; "
    "$action = New-ScheduledTaskAction -Execute $python -Argument 'main.py' -WorkingDirectory $projectDir; "
    "$trigger = New-ScheduledTaskTrigger -AtLogOn; "
    "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
    "-RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1); "
    "Register-ScheduledTask -TaskName 'Funkytown' -Action $action -Trigger $trigger "
    "-Settings $settings -Description 'Auto-start funkytown bot' -Force"
)


def deploy(name: str, ip: str) -> bool:
    url = f"http://{ip}:8377/system/exec"
    payload = {"command": f"powershell -Command \"{PS_COMMAND}\"", "timeout": 15}
    try:
        resp = httpx.post(url, json=payload, timeout=20)
        result = resp.json()
        if result.get("ok"):
            print(f"  [{name}] OK — task registered")
            # Verify
            verify = httpx.post(url, json={
                "command": "powershell -Command \"Get-ScheduledTask -TaskName 'Funkytown' | Select-Object TaskName, State | Format-List\"",
                "timeout": 10
            }, timeout=15)
            vr = verify.json()
            if vr.get("ok"):
                print(f"  [{name}] Verified: {vr['stdout'].strip()}")
            return True
        else:
            print(f"  [{name}] FAILED: {result.get('stderr', 'unknown error')}")
            return False
    except Exception as e:
        print(f"  [{name}] ERROR: {e}")
        return False


def main():
    print("Deploying funkytown auto-start to VMs...")
    print()
    success = 0
    for name, ip in VMS.items():
        print(f"  [{name}] {ip}:8377 ...")
        if deploy(name, ip):
            success += 1
    print()
    print(f"Done: {success}/{len(VMS)} VMs configured")
    return 0 if success == len(VMS) else 1


if __name__ == "__main__":
    sys.exit(main())
