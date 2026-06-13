import urllib.request
import json
import sys

def main():
    targets = ["Maple", "Maple2"]
    for vm in targets:
        url = f"http://localhost:8180/vms/{vm}/deploy"
        print(f"Triggering auto-deployment for {vm}...")
        try:
            req = urllib.request.Request(url, data=b"", method="POST")
            with urllib.request.urlopen(req, timeout=5) as res:
                if res.status == 200:
                    print(f"Success: Deploy triggered for {vm}.")
        except Exception as e:
            print(f"Warning: Could not trigger deploy for {vm} (Orchestrator offline/busy): {e}")

if __name__ == "__main__":
    main()
