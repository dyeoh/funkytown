# Runbook: CI runners

`.forgejo/workflows/ci.yml` uses two runner labels.

| Label | Where | Used for |
|---|---|---|
| `ubuntu-latest` | existing Forgejo runner (Docker) | `packages` job: lint, strict types, import boundaries, API snapshot, tests + coverage for platform-neutral packages |
| `windows` | **self-hosted Windows runner (to register)** | `windows` job: full workspace sync, legacy tests, Windows-only tests (DPAPI; later capture/input) |
| `game` *(P2+)* | the test VM or PC with MapleStory installed | nightly/manual live in-game suite |

## Register the Windows runner
`scripts/ci/WindowsRunner.ps1` sets up a dedicated runner (label `windows:host`) in `%LOCALAPPDATA%\funkytown\ci-runner`. It needs git, Node.js (for `actions/checkout`), Python 3.11 and uv on PATH.

1. In Forgejo, go to repo → Settings → Actions → Runners and create a registration token.
2. Register. The script prompts for the token and doesn't echo it:
   ```powershell
   .\scripts\ci\WindowsRunner.ps1 -Register -RunnerExe C:\path\to\forgejo-runner.exe
   ```
3. Start it at logon in a visible window, and right away:
   ```powershell
   .\scripts\ci\WindowsRunner.ps1 -InstallTask -Start
   ```
   Or run it in the current console with `.\scripts\ci\WindowsRunner.ps1 -Run`.

Until a `windows` runner exists, that job stays queued; the `packages` job still gates PRs.
## The `game` runner (P2+)
- Same steps, label `game:host`, on a test VM (or PC) with the game client installed and logged in.
- It must run in the interactive session (session 1), not as a service in session 0, because capture and input need the desktop.

## GitHub (github.com/dyeoh/funkytown)
`.github/workflows/ci.yml` runs the same two jobs on GitHub-hosted runners: `ubuntu-latest` for `packages` and `windows-latest` for `windows`. It needs no self-hosted runner. Keep it in step with `.forgejo/workflows/ci.yml`.
