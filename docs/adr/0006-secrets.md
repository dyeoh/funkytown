# ADR-0006: Secrets as references, DPAPI on VMs, Credential Manager on bare metal

- **Status:** accepted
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
- **Provisioning:** the orchestrator pushes secrets to agents over an authenticated, local-only path (`PUT /v1/secrets/{name}`, ADR-0007), which writes them to the agent's store.
- **Migration:** `maple-agent migrate-settings` imports the legacy pickles into the store once, then the legacy files can be deleted.

## Consequences
- No plaintext secrets on disk or in git.
- DPAPI ties a secret to the Windows user that wrote it, so re-provisioning is needed if the agent's service account changes.

## Alternatives considered
- **A vault service:** too heavy for a single-user fleet.
- **An encrypted file with a shared key:** the key itself becomes the plaintext secret.
