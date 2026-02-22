---
name: feature-dev
description: >
  Full development workflow for the funkytown game bot: cache, research, design, implement, review,
  commit, deploy. Use when the user wants to build a feature, fix a bug, add a new command book skill,
  tune movement, improve detection, or make any code change to funkytown. Also triggers on: build,
  implement, add, create, fix, refactor, develop, new skill, new command, tune, optimize.
argument-hint: "[feature description]"
---

# Feature Development Workflow

End-to-end development pipeline for the funkytown MapleStory automation bot. Orchestrates codebase discovery, domain-specific design, safety-enforced implementation, tiered review, and live deployment to VMs via MCP tools.

## Deployment Environment

- **Maple VM** (10.0.100.10:8377) — MCP server `funkytown`, can `git_pull` for deploys
- **Maple2 VM** (10.0.100.11:8377) — MCP server `funkytown2`, SSH keys revoked, use `write_file` MCP tool for deploys
- **maple-server** (172.16.11.230:8377-8379) — remote server with Peachiev/Henn/Choco bots

## Workflow Phases

Execute these phases in order. Use TodoWrite to track progress through each phase.

### Phase 1: Cache & Orientation

**Goal**: Establish context from the codebase cache — avoid re-scanning every session.

**Actions**:

1. Create todo list with all phases
2. Read `.gamebot-cache.md` in the project root
3. Validate cache freshness:
   - Extract `<!-- last_commit: HASH -->` header
   - Run `git log --oneline -1 -- src/` to get latest commit
   - If hashes match -> cache is fresh, use it
   - If hashes differ -> note stale, will rebuild at end of session
4. If no cache -> launch `bot-explorer` agent to do a full codebase scan
5. From cache, extract: command book registry, module registry, action types, base commands, detection templates, game interfaces, movement constants, API routes, event types

**Output**: Mental model of existing codebase. Ready to scope the feature.

---

### Phase 2: Research & Scope

**Goal**: Understand what needs to be built and classify the risk level.

**Actions**:

1. **Classify into domains**:
   - `command-book` — New skill, modify existing skill, new class command book
   - `movement` — Adjust tuning, step factory, pathfinding, Move behavior, velocity prediction
   - `detection` — Template matching, rune solver, minimap tracking, frame analysis
   - `capture` — Backend selection, frame pipeline, adaptive FPS, VM patches
   - `game-interface` — New controller, UI interaction, state validation
   - `gui` — tkinter panels, theme, settings
   - `module` — Bot loop, Notifier events, Listener hotkeys, API server
   - `routine` — Routine format, Layout graph, Point/Label/Jump components
   - `input` — Key simulation, smooth cursor, click verification, mobbing keys, Interception

2. **Identify affected files** from cache

3. **Determine risk level**:
   - **HIGH**: Movement timing, key management, capture pipeline, game interfaces, login flow (can hang keys, crash capture, break input, or get banned)
   - **MEDIUM**: Detection thresholds, buff management, cooldown tracking, routine components (can cause missed detection or wasted skills)
   - **LOW**: GUI cosmetics, routine format, documentation, API endpoints (no runtime impact)

4. **Launch domain-specific research agents** (parallel where possible):

   - **Always**: Launch `bot-explorer` agent to trace affected code paths, consumers, and dependencies
   - If `command-book` or `movement`: Launch `skill-architect` to review base classes, action types, movement factories
   - If `detection` or `capture`: Launch `cv-detection` to map template pipeline, ROI coordinates, thresholds
   - If unfamiliar algorithms, control theory, or VM quirks: Launch `research-analyst` for options analysis
   - If web research needed: Launch `research-analyst` with WebSearch for papers, API docs, or game mechanics

5. **Confirm scope with user** if ambiguous

**Output**: Clear understanding of scope, affected files, risk level, and design inputs.

---

### Phase 3: Design & Plan

**Goal**: Complete implementation blueprint with safety checklist. Design is complete when you can start writing code confidently.

**DO NOT write any implementation code in this phase.**

**Actions**:

1. Enter plan mode with `EnterPlanMode`
2. Write a detailed implementation plan covering:
   - Architecture decisions (which pattern, which base class)
   - File-by-file change plan in dependency order
   - Constants inventory (all magic numbers replaced with named constants)
   - Timing impact analysis (effect on input lag, frame drops, CPU)
3. **Apply domain-specific safety checklist**:

#### Command Book Checklist
- [ ] ACTION_TYPE assigned from ActionType enum
- [ ] POST_DELAY override if timing differs from category default
- [ ] Keys always released in `finally` blocks
- [ ] Cooldown tracked with `time.perf_counter()` guard
- [ ] Timeouts on all waits (no unbounded loops)
- [ ] Screen state verified (don't trust timing alone)
- [ ] Named constants for all timings

#### Movement Checklist
- [ ] Velocity prediction constants documented
- [ ] Edge detection threshold tested
- [ ] Dead-band aware (_PIXEL_QUANTUM = 0.0042, _DEAD_BAND = 0.0063)
- [ ] Direction keys released in `finally` blocks
- [ ] ROPE_KEY override if class uses non-default rope key

#### Detection Checklist
- [ ] ROI specified (never full-frame search)
- [ ] Threshold value justified (0.85+ clean UI, 0.75+ standard, 0.65+ variable)
- [ ] dHash pre-screen for high-frequency checks
- [ ] Frame copied before multi-step processing

#### Capture Checklist
- [ ] 3-tier fallback chain preserved (bettercam -> WGC -> mss)
- [ ] VM patches intact for Hyper-V GPU-PV
- [ ] Adaptive FPS maintained (60 active, 15 idle)
- [ ] BGRA->BGR conversion consistent

#### Game Interface Checklist
- [ ] VALID_STATES declared
- [ ] close_with_verification() pattern used (not blind ESC)
- [ ] State change via BotStateManager
- [ ] Town detection checked where applicable

4. For HIGH risk or unfamiliar algorithms, include research-analyst's options evaluation (2-4 options ranked by: input lag > frame drops > CPU > reliability > simplicity)
5. Get user approval via `ExitPlanMode`

---

### Phase 4: Implement

**Goal**: Build the feature following established patterns with safety enforcement.

**DO NOT START WITHOUT USER APPROVAL FROM PHASE 3.**

**Actions**:

1. **Follow existing patterns** from cache and exploration:
   - Command books: class-variable configuration + hook methods (see `resources/command_books/_template.py`)
   - 11 base commands: JumpAttack, FlashJump, DirectionalAttack, Teleport, CooldownSkill, JumpDown, PressUp, UpJump, KeyDownMob, KeyUpMob, Command
   - Game interfaces: WindowInterface/ScreenInterface + VALID_STATES
   - Detection: `multi_match()` with ROI, threshold
   - Movement: `MovementConfig` + factory functions (`flash_jump_step_factory`, `teleport_step_factory`)

2. **Apply coding standards** (CLAUDE.md):
   - No nested ternaries — if/else or early returns
   - Max 3 indent levels — guard clauses, early returns
   - Named constants — `CAST_TIME = 0.6` not `sleep(0.6)`
   - `time.perf_counter()` for all precision timing
   - Timeouts on all waits — no unbounded loops
   - Keys always released in `finally` blocks
   - Docstrings for public methods; comments for non-obvious logic only
   - Single responsibility — one function, one job
   - Explicit over compact — 5-line if/else > dense one-liner

3. **Safety enforcement** (verify after each file):
   - Grep for `key_down(` -> verify matching `key_up(` in `finally:` block
   - Grep for `while ` -> verify timeout condition present
   - Every `Command` subclass has `ACTION_TYPE` declared
   - Every `matchTemplate` call has ROI parameter
   - Frame access copies frame if used across iterations
   - `event_bus.emit()` alongside `print()` (additive, not replacement)

4. **Update TodoWrite** as each file is completed

---

### Phase 5: Review

**Goal**: Catch safety-critical issues before commit.

**Actions**:

Launch `bot-reviewer` agent on all modified files with the tiered audit:

#### Tier 1: Safety (blocks commit)
- **Key Release**: Every `key_down()` has matching `key_up()` in `finally`
- **Bounded Waits**: Every `while` loop has a timeout
- **Frame Safety**: Frame copied before multi-step processing
- **Resource Release**: Every resource acquisition cleaned up in `finally`

#### Tier 2: Correctness (should fix)
- **Action Types**: ACTION_TYPE matches command behavior
- **Cooldowns**: Time-based guard prevents re-use during cooldown
- **State Machines**: All states reachable, all have exit transitions

#### Tier 3: Performance (advisory)
- **ROI Usage**: All template matching uses ROI
- **Cheap-First**: Cooldown check before template match

#### Tier 4: Style (advisory)
- CLAUDE.md coding standards followed
- Named constants, no magic numbers
- Docstrings on public methods

**If any Tier 1 issue found -> fix immediately before commit.**

---

### Phase 6: Commit

**Goal**: Clean conventional commit with cache updated.

**Actions**:

1. Stage only files created/modified in this session (never `git add -A`)
2. Commit with conventional format:
   ```
   <type>(<scope>): <subject>

   Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>
   ```
   - Types: feat, fix, docs, refactor, perf, style
   - Scopes: capture, movement, adjust, gui, timing, detection, login, command-book, input, rune, api, event, routine
3. Update `.gamebot-cache.md` if new commands/modules/patterns were added
4. Mark todo complete

---

### Phase 7: Deploy & Verify

**Goal**: Push changes to VMs and verify they work.

**Actions**:

1. **Deploy to Maple VM** (10.0.100.10):
   - Push to git remote first: `git push`
   - Use MCP: `mcp__funkytown__git_pull()` to pull on VM
   - Use MCP: `mcp__funkytown__restart_bot(reason="Deploy: <commit subject>")` to restart

2. **Deploy to Maple2 VM** (10.0.100.11):
   - SSH keys revoked — cannot git pull
   - Use MCP: `mcp__funkytown2__write_file(path, content)` for each changed file
   - Use MCP: `mcp__funkytown2__restart_bot(reason="Deploy: <commit subject>")` to restart

3. **Verify deployment**:
   - Wait ~10 seconds for restart
   - Use MCP: `get_bot_status()` on both VMs to confirm running
   - Use MCP: `read_logs(lines=20)` to check for import errors or crashes
   - Use MCP: `capture_screenshot()` to visually confirm game state
   - If movement changes: use `get_movement_state()` to observe accuracy
   - If detection changes: use `test_template(template)` to verify matches

4. **Report results** to user:
   ```
   ## Deploy Summary
   Commit: <hash> <subject>
   Maple (10.0.100.10): [OK/FAIL] — <status>
   Maple2 (10.0.100.11): [OK/FAIL] — <status>
   ```

---

## Available Agents

| Agent | Type | Purpose | When Used |
|-------|------|---------|-----------|
| `bot-explorer` | `2dgamebotwindows:bot-explorer` | Codebase discovery, cache building | Phase 1 (cache), Phase 2 (exploration) |
| `skill-architect` | `2dgamebotwindows:skill-architect` | Command book design, state machines | Phase 2 (command-book/movement scope) |
| `bot-reviewer` | `2dgamebotwindows:bot-reviewer` | Safety-critical code review | Phase 5 (review) |
| `cv-detection` | `2dgamebotwindows:cv-detection` | Template matching, detection pipeline | Phase 2 (detection/capture scope) |
| `research-analyst` | `2dgamebotwindows:research-analyst` | Algorithm research, VM analysis | Phase 2 (unfamiliar algorithms) |

## Key Architecture Reference

- **16 command books** in `resources/command_books/` — each class has skills, movement type, adjust overrides
- **11 base commands** in `src/routine/components.py` — JumpAttack, FlashJump, DirectionalAttack, Teleport, CooldownSkill, JumpDown, PressUp, UpJump, KeyDownMob, KeyUpMob, Command
- **10 action types** — SKILL, ATTACK, BUFF, JUMP_ATTACK, FLASH_JUMP, SUMMON, COMBO, DROP, UTILITY, RAW
- **3-tier capture** — bettercam (DXGI) -> windows-capture (WGC) -> mss (GDI)
- **Movement** — Move (A* pathfinding) -> Adjust (velocity-predicted micro-walk + rope)
- **Rune solver** — API (172.16.11.230:8001) with local CV fallback (4-strategy cascade)
- **Event system** — Thread-safe EventBus with ring buffer (1000), JSONL logging
- **API server** — aiohttp HTTP+WS on port 8377, 24 MCP tools
- **Movement telemetry** — MovementState singleton for real-time observation via `get_movement_state`
