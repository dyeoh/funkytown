---
name: improve
description: >
  Monitor bot instances, observe farming behavior, analyze logs and movement, identify issues,
  and fix them in priority order. Use when the user wants to improve bot performance, investigate
  deaths or disconnects, tune movement accuracy, check rune detection, optimize farming patterns,
  or run continuous improvement. Also triggers on: improve, optimise, optimize, why is it dying,
  what's wrong, tune, check bots, monitor, diagnose, movement issues, rune issues.
argument-hint: "[optional: specific bot, issue, or area to focus on]"
---

# Continuous Improvement Workflow

Monitor all live bot instances via MCP tools, observe farming behavior in real-time, analyze logs and movement telemetry, identify issues ranked by severity, and fix them using the /feature-dev workflow.

## Instance Registry

| Name | MCP Server | Host | Port | VM |
|------|-----------|------|------|----|
| Maple | `funkytown` | 10.0.100.10 | 8377 | Hyper-V local |
| Maple2 (Shweg) | `funkytown2` | 10.0.100.11 | 8377 | Hyper-V local |
| Peachiev | — | 172.16.11.230 | 8377 | maple-server |
| Henn | — | 172.16.11.230 | 8378 | maple-server |
| Choco | — | 172.16.11.230 | 8379 | maple-server |

Only Maple and Maple2 have MCP tools available. Remote instances use HTTP API only.

## Workflow Phases

### Phase 1: Monitor All Instances

**Goal**: Get a complete picture of every bot's current health and recent activity.

**Actions** (run in parallel across both MCP servers):

1. **Bot status** — Check each instance:
   ```
   mcp__funkytown__get_bot_status()
   mcp__funkytown2__get_bot_status()
   ```
   Extract: state (enabled/disabled), position, current routine point, capture FPS

2. **Recent logs** — Read last 100 lines from each:
   ```
   mcp__funkytown__read_logs(lines=100)
   mcp__funkytown2__read_logs(lines=100)
   ```
   Look for: errors, warnings, deaths, disconnects, rune events, state changes

3. **Screenshots** — Capture current game state:
   ```
   mcp__funkytown__capture_screenshot()
   mcp__funkytown2__capture_screenshot()
   ```
   Look for: character alive, correct map, no stuck UI dialogs, pets equipped

4. **Minimap** — Check position and platform layout:
   ```
   mcp__funkytown__get_minimap()
   mcp__funkytown2__get_minimap()
   ```
   Look for: character in expected location, rune markers visible, other players

5. **Routine** — Check current routine:
   ```
   mcp__funkytown__get_routine()
   mcp__funkytown2__get_routine()
   ```
   Look for: routine loaded, current point index, total points

**Output**: Dashboard of all bot states:
```
## Bot Status Dashboard

| Instance | State | Map | Position | FPS | Errors (1h) | Deaths (1h) |
|----------|-------|-----|----------|-----|-------------|-------------|
| Maple    | ...   | ... | ...      | ... | ...         | ...         |
| Maple2   | ...   | ... | ...      | ... | ...         | ...         |
```

---

### Phase 2: Observe & Analyze

**Goal**: Deep-dive into each bot's behavior to find inefficiencies and problems.

**Actions** (per instance, focus on instances with issues first):

1. **Movement accuracy** — If the bot is actively farming, observe movement telemetry:
   ```
   mcp__funkytown__get_movement_state()
   ```
   Check: active operation (Move/Adjust), target vs actual position, error magnitude, velocity, step count.
   Call multiple times over 10-30 seconds to see the movement loop in action.

   **Red flags**:
   - Error consistently > 0.01 (adjust not converging)
   - Step count > 20 per adjust (oscillating)
   - Velocity NaN or zero (stuck)
   - Phase stuck in same state

2. **Template reliability** — Test critical detection templates:
   ```
   mcp__funkytown__test_template(template="minimap/rune_marker.png")
   mcp__funkytown__test_template(template="ui/game/death_ui.png")
   mcp__funkytown__test_template(template="ui/game/ok_button.png")
   ```
   **Red flags**:
   - Rune marker not matching when visible on minimap
   - UI templates matching at wrong positions
   - Low confidence scores (< 0.75)

3. **Log pattern analysis** — Search logs for recurring issues:
   ```
   mcp__funkytown__read_logs(lines=500)
   ```
   Scan for patterns:
   - `death` / `died` / `tombstone` — death events
   - `disconnect` / `connection` — disconnect events
   - `rune` — rune detection success/failure rate
   - `adjust` / `move` — movement warnings or errors
   - `timeout` — any operation timing out
   - `error` / `exception` — runtime errors
   - `ardent` — Ardent Mill loop status

4. **Farming efficiency** (if observable):
   - Watch 2-3 full routine cycles via repeated screenshots
   - Note: time per cycle, missed platforms, inefficient paths
   - Check if skills are being used (buff timers, attack animations)

**Output**: Per-instance analysis with issues ranked by severity.

---

### Phase 3: Diagnose Issues

**Goal**: For each issue found, trace the root cause and classify it.

**Issue classification**:

| Type | Description | Example | Action |
|------|-------------|---------|--------|
| **BUG** | Code does wrong thing | Key stuck after flash jump | Fix immediately |
| **TUNING** | Parameter needs adjustment | Adjust dead-band too wide, overshooting | Tune constants |
| **MISSING** | Needs new logic | No handling for new map element | Design + implement |
| **GAME CHANGE** | Game updated, bot needs adaptation | New UI element blocking detection | Update templates/logic |
| **INFRA** | VM/network/capture issue | WGC frame drops on Hyper-V | Investigate capture pipeline |

**Actions**:

1. **For each issue**, launch `bot-explorer` agent to trace the code path:
   ```
   Task(subagent_type="2dgamebotwindows:bot-explorer", prompt="""
   Trace the code path for: [issue description]
   Find: entry point, logic flow, timing, constants, related patterns
   Report: root cause hypothesis, affected files, fix complexity
   """)
   ```

2. **For movement issues**, launch `research-analyst`:
   ```
   Task(subagent_type="2dgamebotwindows:research-analyst", prompt="""
   Analyse movement issue: [description]
   Current constants: _PIXEL_QUANTUM=0.0042, _DEAD_BAND=0.0063, _DECEL_TIME=0.022, _EMA_ALPHA=0.35
   Data from get_movement_state(): [paste telemetry]
   Propose: parameter adjustments, algorithm changes, or architectural fixes
   """)
   ```

3. **For detection issues**, launch `cv-detection`:
   ```
   Task(subagent_type="2dgamebotwindows:cv-detection", prompt="""
   Analyse detection issue: [description]
   Template: [template name], threshold: [current], ROI: [current]
   Test results: [paste test_template output]
   Propose: threshold adjustment, new template, ROI change, or pipeline modification
   """)
   ```

4. **Prioritize issues** by severity:
   - **P0 (Critical)**: Bot dying, keys stuck, disconnecting, banned behavior (spinning runes)
   - **P1 (High)**: Missing runes, failing to loot, wrong map, inefficient farming
   - **P2 (Medium)**: Suboptimal movement, slow rune solving, occasional missed buffs
   - **P3 (Low)**: Minor timing inefficiency, cosmetic log spam

**Output**: Prioritized fix list with root causes and proposed solutions.

---

### Phase 4: Fix Issues (invoke /feature-dev)

**Goal**: Fix each issue starting from P0, using the full development workflow.

**For each fix** (in priority order):

1. Present the issue to the user:
   ```
   ## Issue: [title]
   Priority: P[0-3]
   Instance: [which bot(s)]
   Symptom: [what was observed]
   Root cause: [why it happens]
   Proposed fix: [what to change]
   Files affected: [list]
   ```

2. If user approves, execute the `/feature-dev` workflow:
   - Phase 3 (Design) may be skipped for simple tuning changes
   - Phase 7 (Deploy) should target only affected instances

3. After deployment, verify the fix:
   - `get_bot_status()` — bot running
   - `read_logs(lines=20)` — no new errors
   - If movement fix: `get_movement_state()` — improved accuracy
   - If detection fix: `test_template()` — improved matches
   - `capture_screenshot()` — visual confirmation

**Rules**:
- **P0 issues first** — fix critical issues before tuning
- **One fix per commit** — don't batch unrelated changes
- **Verify before moving on** — confirm fix works on live bot before next issue
- **Don't break what works** — if bot is farming successfully, be cautious with changes

---

### Phase 5: Report

**Goal**: Summarize what was found and fixed.

**Output**:

```
## Improvement Report

### Instance Health
| Instance | Status | Issues Found | Issues Fixed |
|----------|--------|-------------|-------------|
| Maple    | ...    | ...         | ...         |
| Maple2   | ...    | ...         | ...         |

### Issues Addressed
1. [P0] Description — FIXED (commit hash)
2. [P1] Description — FIXED (commit hash)
3. [P2] Description — DEFERRED (reason)

### Key Metrics (Before -> After)
- Movement accuracy: X -> Y
- Rune detection rate: X% -> Y%
- Deaths per hour: X -> Y

### Observations
- [Notable patterns, recurring issues, or game changes detected]

### Recommendations
- Short-term: [what to do next session]
- Medium-term: [features or refactors to plan]
- Long-term: [architectural improvements]
```

---

## Common Issue Playbooks

### Bot is dying frequently
1. `capture_screenshot()` — check if character is dead or in dangerous area
2. `read_logs(lines=200)` — search for death events and preceding actions
3. Check: HP potion timing, mob density, skill usage, pet healing
4. Check: is Notifier detecting deaths? Is auto-respawn working?

### Bot is stuck / not moving
1. `get_bot_status()` — check state and current routine point
2. `get_movement_state()` — is Move/Adjust active? What's the error?
3. `capture_screenshot()` — stuck on UI dialog? Wrong map?
4. Check: key stuck (direction key held), platform missing from layout, edge not in graph

### Rune not being solved
1. `read_logs(lines=200)` — search for rune events
2. `test_template(template="minimap/rune_marker.png")` — is rune detected on minimap?
3. `capture_screenshot()` — is rune visible? Is it a spinning rune (ban indicator)?
4. Check: rune solver API reachable (172.16.11.230:8001)? Local CV fallback working?

### Movement overshooting / oscillating
1. `get_movement_state()` — observe error, velocity, step count over multiple calls
2. Check: _EMA_ALPHA (0.35), _DEAD_BAND (0.0063), _DECEL_TIME (0.022)
3. Check: is performance profile correct for this VM? (timing multiplier)
4. Launch `research-analyst` for velocity prediction analysis if needed

### Disconnecting frequently
1. `read_logs(lines=500)` — search for disconnect events
2. Check: Ardent Mill loop enabled? (`auto_ardent` preset flag)
3. Check: network stability (ping VM from host)
4. Check: is bot making suspicious movements? (could trigger server-side detection)

### Template not matching
1. `test_template(template="path/to/template.png", threshold=0.7)` — try lower threshold
2. `capture_screenshot(region="x,y,w,h")` — capture the area where template should be
3. `create_template(name="...", x, y, w, h)` — create new template from current frame
4. Check: game resolution changed? UI scaling? Map-specific background interference?

## Available Agents

| Agent | Type | Purpose | When Used |
|-------|------|---------|-----------|
| `bot-explorer` | `2dgamebotwindows:bot-explorer` | Trace code paths for issues | Phase 3 (diagnose) |
| `research-analyst` | `2dgamebotwindows:research-analyst` | Movement/algorithm analysis | Phase 3 (movement issues) |
| `cv-detection` | `2dgamebotwindows:cv-detection` | Detection pipeline analysis | Phase 3 (detection issues) |
| `bot-reviewer` | `2dgamebotwindows:bot-reviewer` | Review fixes for safety | Phase 4 (via /feature-dev) |
| `skill-architect` | `2dgamebotwindows:skill-architect` | Design command book fixes | Phase 4 (via /feature-dev) |

## MCP Tools Quick Reference

### Status & Monitoring
- `get_bot_status()` — state, position, routine info, capture FPS
- `read_logs(lines=N)` — recent log output
- `capture_screenshot(region="x,y,w,h")` — game window screenshot
- `get_minimap()` — minimap image with player position
- `get_movement_state()` — real-time Move/Adjust telemetry
- `get_routine()` — routine points and commands as structured data

### Detection Testing
- `test_template(template, threshold)` — test template match on current frame
- `create_template(name, x, y, w, h)` — crop and save new template
- `list_templates(subdir)` — list available templates

### Bot Control
- `toggle_bot()` — enable/disable bot
- `reload_routine()` — reload routine CSV and recalibrate minimap
- `send_key(key, count, duration)` — send keyboard input
- `send_click(x, y, button)` — click at coordinates
- `run_action(action)` — execute game action (store_meso, travel_henesys, etc.)

### Deployment
- `deploy(archive, validate, restart)` — deploy zip of changed files with syntax validation
- `get_version()` — get bot version and last deploy info
- `write_file(path, content)` — push single file directly
- `restart_bot(reason)` — graceful restart (~10s downtime)
- `run_command(command)` — execute shell command on VM
