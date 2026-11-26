# maple-contracts

Versioned wire contracts shared by every maple package: pydantic v2 models
and enums only, with no I/O or runtime behaviour.

| Module | Contents |
|---|---|
| `common` | `Contract` base (frozen, `extra=forbid`), `ClientPoint`, `ClientBox`, `VersionInfo`, `ErrorResponse` |
| `api.v1` | Agent API: `BotState`, `StatusResponse`, commands/actions/config patch, events (`StateChanged`, `Alert`, …), and the **route table `AGENT_API_V1`** |
| `solver.v1` | Solver API: rune, lie detector classify/captcha/clicker/violetta, model registry info |
| `assets` | `AssetManifest`, the schema for UI assets extracted from game WZ data |
| `openapi` | Renders a route table to OpenAPI 3.1 |

## Rules
- **Coordinates:** all geometry is in game **client-area pixels**.
- **Versioning:** `v1` is frozen. Add fields with defaults if you need to. Anything breaking goes into a new `v2` module and bumps this package's major version (ADR-011).
- **OpenAPI snapshot:** `openapi/agent-v1.json` is committed. CI fails if the route table changes without a regenerated snapshot:
  ```
  uv run python -m maple_contracts.openapi          # regenerate
  uv run python -m maple_contracts.openapi --check  # CI check
  ```

## Dependencies
- **Depends on:** `pydantic` only.
- **Imported by:** every other package.
- **Imports:** no maple package (enforced by import-linter).

## Tests
`uv run pytest packages/contracts`
