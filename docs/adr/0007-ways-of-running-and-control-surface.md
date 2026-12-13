# ADR-0007: Ways of running, and one control surface

- **Status:** accepted
- **Date:** 2026-12-14

## Context
- **November's plan** put an always-on orchestrator on the host: fleet dashboard, health, rotation, deploys and secrets.
- **What happened:** the orchestrator has not run since June 2026. Its deploy-on-commit hooks were disabled on 2026-12-12. Rotation (max meso swap, pet storage), health and recovery are done inside the bot. Deploys go through the offline VM tool. The fleet is two VMs.
- **Requirement (2026-12-14):** the bot must run standalone, with the orchestrator optional, and under an orchestrator on the local network. Remote orchestration is not needed now: a remote machine runs standalone.
- **The legacy status server is read-only by design**, so today there is no way to command a bot except at its own window.

## Decision
- **The agent is autonomous.** Capture, input, rotation, health watchdogs, login recovery, solving and stopping never depend on another process.
- **One control surface.** Everything outside the bot thread acts on the agent through the same three things:
  - *commands in* (`CommandEnvelope`: an id, an idempotency key, a typed action) queued to the bot thread and acknowledged;
  - *snapshots out* (immutable state: FSM state, map, position, capture and input info, build stamp);
  - *events out* (the classes in `maple_contracts.api.v1.events`).
- **Users of the control surface:** the agent's local API, and through it `maple-ui` (ADR-0002) and the orchestrator. None of them touches bot state directly.
- **Local API:** token protected. Where it listens is its own setting, `api.bind_host`: the loopback address by default, the local network address when an orchestrator or a UI on another machine must reach it.
- **Orchestrator (optional, local network only):** it calls each agent's API and listens to its event stream. It owns the fleet page, start/stop/preset commands, log and recording collection, alerts and bundle rollout (ADR-0011). If it is down, nothing on a game machine changes.
- **Never accepted over the API:** shell commands, arbitrary file writes, unsigned or unverified code. Only typed contract commands, and bundles checked against their SHA-256.
- **Secrets stay on the machine** (ADR-0006). There is no secrets push.

## Consequences
- Standalone and orchestrated machines run the same agent with one setting different.
- The control contract has to be fixed before the agent core is written (roadmap R5), because the UI and the orchestrator both depend on it.
- With no orchestrator, collecting logs and recordings stays a manual pull from each agent's API.

## Future: remote orchestration
Not built. When a machine outside the orchestrator's network must be managed, the agent will open an outgoing websocket to the orchestrator over a private VPN (WireGuard or Tailscale), carrying the same commands, snapshots and events. Nothing is exposed to the internet. That change gets its own ADR.

## Alternatives considered
- **Orchestrator on the critical path** (November's plan): one more thing that must be up for the fleet to farm, for two VMs.
- **Agents dialling out to the orchestrator now:** needed only for remote agents; on a local network a direct call is simpler and is what the status server tooling already does.
- **No orchestrator at all:** loses one-place rollout and collection once there are more instances.
