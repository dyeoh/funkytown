# Runbook: CI runners

`.forgejo/workflows/ci.yml` uses two runner labels.

| Label | Where | Used for |
|---|---|---|
| `ubuntu-latest` | existing Forgejo runner (Docker) | `packages` job: lint, strict types, import boundaries, API snapshot, tests + coverage for platform-neutral packages |
| `windows` | **self-hosted Windows runner (to register)** | `windows` job: full workspace sync, legacy tests, Windows-only tests (DPAPI; later capture/input) |
| `game` *(P2+)* | the test VM or PC with MapleStory installed | nightly/manual live in-game suite |

## Register the Windows runner
1. On a Windows machine that can reach Forgejo, such as the host or a utility VM, download `forgejo-runner` for Windows from the Forgejo releases page.
2. In Forgejo, go to repo → Settings → Actions → Runners and create a registration token.
3. Register it:
   ```powershell
   forgejo-runner register --instance http://localhost:3000 --token <TOKEN> `
     --name win-ci --labels windows:host --no-interactive
   ```
4. Install Python 3.11 and uv (`pip install uv`) on the machine, then run the runner as a service (`forgejo-runner daemon`).

Until a `windows` runner exists, that job stays queued; the `packages` job still gates PRs.

## The `game` runner (P2+)
- Same steps, label `game:host`, on a test VM (or PC) with the game client installed and logged in.
- It must run in the interactive session (session 1), not as a service in session 0, because capture and input need the desktop.

## GitHub (github.com/dyeoh/funkytown)
`.github/workflows/ci.yml` runs the same two jobs on GitHub-hosted runners: `ubuntu-latest` for `packages` and `windows-latest` for `windows`. It needs no self-hosted runner. Keep it in step with `.forgejo/workflows/ci.yml`.
