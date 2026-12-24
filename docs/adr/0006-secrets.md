# ADR-0006: Secrets as references, DPAPI on VMs, Credential Manager on bare metal

- **Status:** accepted, amended 2026-12-14, 2026-12-24 and 2026-12-25 (see the end)
- **Date:** 2026-11-27

## Context
- **Plaintext secrets:** legacy stores the login password, PIC, OTP secret and Twilio credentials in pickles under `.settings/`, in plain text, and keeps copies in the global `config`.
- **Credential Manager is unreliable headless:** it's tied to an interactive logon session and can fail when the agent runs as a scheduled task or service on a headless Hyper-V VM.

## Decision
- **References only:** settings never contain secret values, only `SecretRef` strings:
  - `dpapi:<name>`: a DPAPI-encrypted file per secret (current-user scope). This is the **primary store on VMs**.
  - `credman:<name>`: Windows Credential Manager via `keyring`. The **default on bare metal**.
  - `env:<NAME>`: an environment variable, for CI and tests.
- **Resolution:** `maple_core.secrets.SecretResolver` resolves references when they're used. Values are never logged or returned by the API.
- **Provisioning:** secrets are entered on the machine itself, through the UI or `maple-agent` on the command line, and written to the agent's store. The one exception is the token of the agent's own API, which the agent makes itself (amendment of 2026-12-24).
- **Migration:** `maple-agent migrate-settings` imports the legacy pickles into the store once, then the legacy files can be deleted.

## Consequences
- No plaintext secrets on disk or in git.
- DPAPI ties a secret to the Windows user that wrote it, so re-provisioning is needed if the agent's service account changes.

## Alternatives considered
- **A vault service:** too heavy for a single-user fleet.
- **An encrypted file with a shared key:** the key itself becomes the plaintext secret.

## Amendment, 2026-12-14
Secrets are no longer pushed by the orchestrator: it is optional, and no command accepted over the API may write a secret (ADR-0007).

## Amendment, 2026-12-24
**The agent makes one secret itself:** the token of its local API, at its first start, when the store has none (ADR-0007). Every other secret is still entered by a person, on the machine.

**A missing secret and one that cannot be read are two things.** `SecretResolver.find` returns None only for the first and raises for the second, and `store_new` writes only where there is nothing. A secret that is there is replaced only when a person asks for it. DPAPI is called so that it can never open a prompt.

**Writers take turns,** the threads of a process first and then the processes, for 5 s together:
- **`dpapi:`** a lock file beside the secret's own file, `<name>.lock`. It is as private as the secret, and no other store shares it.
- **`credman:`** a lock file in the same folder, because the Credential Manager has no "write only when absent". It holds among programs that use the same data folder. Two agents of one Windows user with different data folders and the same `credman:` reference are not kept apart; such agents need references of their own.
- **`env:`** none: it is never written, and says so.

The operating system holds the lock (`msvcrt.locking` on Windows, `flock` elsewhere) and gives it back when its holder dies. The empty file stays.

A named mutex, which was tried first, belongs to the first Windows account that makes it, and any account on the machine can take its name before the agent does.

## Amendment, 2026-12-25: the data folder
**The agent's data folder is `%LOCALAPPDATA%\maple-agent`** unless `--data-dir` or the variable `MAPLE_DATA_DIR` names another (proposed with the agent's skeleton; the owner has still to confirm it).
- It holds `settings.toml`, `secrets/`, `logs/agent.log` and `debug/`. Of these the local API serves only what is under `debug/`.
- Windows gives that place to one user, which the lock files beside the secrets rely on. Somebody who names another folder has to see to that.
- It lies outside the bundle, so a bundle can be replaced without touching it, and outside the legacy bot's folder, where the agent writes nothing.
- The agent and the token's command line find it in the same way (`maple_agent.folders.data_folder`).

**A legacy bot's `.settings/config.json` holds private values in clear,** beside the pickles named above: Twilio's account SID, its token and the two phone numbers. The agent's reader leaves all four out; the migration has to take them from there. The character's name in that file is read, but no dump or text of the settings shows it.
