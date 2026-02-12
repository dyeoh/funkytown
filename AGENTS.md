# Agents Workflow Guide

This document defines a strict workflow for working with agents to ensure consistent problem-solving, documentation, and code quality across the Funkytown project.

---

## Table of Contents

- [Workflow Overview](#workflow-overview)
- [Step 1: Identify Problem](#step-1-identify-problem)
- [Step 2: Research Solutions](#step-2-research-solutions)
- [Step 3: List Solutions & Choose](#step-3-list-solutions--choose)
- [Step 4: Implement & Simplify Code](#step-4-implement--simplify-code)
- [Step 5: Update Documentation](#step-5-update-documentation)
- [Step 6: Create Commit](#step-6-create-commit)
- [Agent Plugins](#agent-plugins)
- [Documentation Organization](#documentation-organization)
- [Commit Guidelines](#commit-guidelines)
- [Live Test & Monitor](#live-test--monitor)

---

## Workflow Overview

Every agent task must follow this 6-step process to maintain code quality and documentation consistency:

```
┌─────────────────────────────────────────────────────────┐
│ 1. IDENTIFY PROBLEM                                     │
│    - Describe current behavior (bug) or feature gap      │
│    - Provide context and evidence (logs, code refs)      │
│    - State expected behavior or requirement              │
│    - Review /docs/ for related past fixes & patterns     │
└──────────────┬──────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────┐
│ 2. RESEARCH SOLUTIONS (research-analyst plugin)         │
│    - Use research-analyst for complex/unfamiliar topics   │
│    - Research control theory, algorithms, best practices │
│    - Analyze codebase patterns and prior art              │
│    - Gather data-driven insights before designing fix    │
└──────────────┬──────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────┐
│ 3. LIST SOLUTIONS & CHOOSE BEST                         │
│    - Consult docs for past working implementations       │
│    - Generate 2-4 possible approaches                    │
│    - Evaluate: input lag, frame drops, CPU/memory        │
│    - Pick objectively best solution (effort irrelevant)  │
│    - Only prompt if solutions are equally viable         │
└──────────────┬──────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────┐
│ 4. REVIEW SKILLS, IMPLEMENT & SIMPLIFY CODE             │
│    - Run skill-architect on command book changes          │
│    - Write the implementation                            │
│    - Run code-simplifier on modified files               │
│    - Follow project coding standards                     │
└──────────────┬──────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────┐
│ 5. UPDATE DOCUMENTATION                                 │
│    - Create or update relevant doc in /docs/             │
│    - Keep consistent format (Problem, Solution, Usage)   │
│    - Regroup docs if structure needs reorganization      │
│    - Reference problem statement and solution            │
└──────────────┬──────────────────────────────────────────┘
               │
┌──────────────▼──────────────────────────────────────────┐
│ 6. CREATE COMMIT                                        │
│    - Use commitizen: cz commit                           │
│    - Type: feat (feature) or fix (bug fix)               │
│    - Include affected file/module                        │
│    - Reference problem and solution briefly              │
└─────────────────────────────────────────────────────────┘
```

---

## Step 1: Identify Problem

### Required Information

When identifying a problem, provide:

1. **Problem Statement** (1-2 sentences)
   - What is broken or missing?
   - What is the current behavior?

2. **Context** (code references, logs, screenshots)
   - File paths affected: `src/module/file.py`
   - Line numbers: `line 154-160`
   - Error messages or unexpected output
   - Reproduction steps if applicable

3. **Expected Behavior** (1-2 sentences)
   - What should happen instead?
   - What is the desired outcome?

4. **Impact** (optional but helpful)
   - Severity: Critical / High / Medium / Low
   - Affected classes or features
   - User-facing vs. internal

### Consult Existing Documentation

Before proposing solutions, **always review `/docs/`** for related fixes or features:

1. **Search for related topics** — Scan doc filenames and headings for the affected system (e.g., movement, timing, GUI).
2. **Check past solutions** — A similar problem may have been solved before. Reuse or extend the existing approach rather than reinventing.
3. **Compare against working implementations** — Docs record what values, thresholds, and patterns worked. Use these as baselines when debugging regressions or tuning behavior.
4. **Identify patterns** — If multiple docs describe related fixes (e.g., several movement tweaks), the pattern may reveal a deeper root cause or a reusable abstraction.

**Current doc index** (keep up to date):

| Doc | Covers |
|-----|--------|
| `action-type-timing-system.md` | Centralized action categorization, grounded check, per-command timing, mech migration |
| `ardent-revival-state-fix.md` | Ardent/revival race condition, state overwrite prevention, notifier refactor, server disconnect detection |
| `click-verification-system.md` | ROI pixel-change click verification, cursor-excluded MAD, verified pet/storage clicks, verified tab selection |
| `codebase-simplification.md` | Code cleanup decisions, dead code removal, refactoring rationale |
| `gui-theme-updates.md` | GUI styling and theming |
| `keyboard-hook-cleanup.md` | Keyboard hook & interception driver cleanup on exit, WH_KEYBOARD_LL bug |
| `login-flow.md` | Login sequence, channel/character select, PIN entry, shared PinKeyboard |
| `menu-window-interface.md` | GameInterface ABC (`src/game/`), VALID_STATES, CursorSafety, state enforcement, 8 controllers, Security GUI |
| `mobbing-key-management.md` | Mobbing key hold/release, direction key safety |
| `movement-improvements.md` | Adjust, micro-walk, teleport, edge detection, rune positioning, stabilization, rope removal, VM profile, layout-guided rope search, mobbing key animation lock, shortest-path loop fix, teleport-away detection |
| `performance-optimizations.md` | CV pipeline, frame capture, template matching, rune solving |
| `rune-solver-module.md` | Rune solver extraction, API vs local CV toggle, GUI config, color-agnostic gradient detection |
| `smooth-cursor-movement.md` | Cursor interpolation and smoothing |
| `startup-optimizations.md` | Init sequence, device setup, freeze prevention, calibration popup |
| `unified-base-commands.md` | Unified base classes for command books, class-variable config, hook methods, ~1,089 lines eliminated |
| `x-axis-oscillation-analysis.md` | X-axis oscillation root cause, dead-band analysis |
| `state-transition-fixes.md` | Auto CC and black screen recovery ENABLED→IDLE bugs, transition map |
| `dependency-optimization.md` | 3-tier capture (bettercam→windows-capture→mss), pygame→miniaudio, keyboard→GetAsyncKeyState swaps |

> **Rule:** If you find a related doc, reference it in your problem statement and link to the specific section. If no doc exists for the affected system, note that a new doc may be needed in Step 3.

### Example

```
PROBLEM: The Adjust class is triggering double-tap dash for Mechanic

CONTEXT:
- File: src/routine/components.py, lines 334-460 (_micro_walk method)
- File: resources/command_books/mech.py, lines 191-201 (Dash class)
- The _micro_walk method performs: safety_check → probe step → main walk
- Each tap is detected as a separate direction key press

EXPECTED: Adjust should only walk in a single direction without triggering dash
IMPACT: High - Mechanic class uncontrollably dashes during position adjustment
```

---

## Step 2: Research Solutions

### When to Use research-analyst

Use the `research-analyst` plugin (via subagent) for problems that involve:

- **Unfamiliar domains** — control theory, algorithm design, signal processing, etc.
- **Complex trade-offs** — multiple viable approaches with non-obvious performance implications
- **External best practices** — how game engines, other bots, or industry standard tools solve similar problems
- **Data-driven decisions** — when log analysis or pattern recognition is needed to identify root causes
- **Cross-platform concerns** — solutions that must work across VMs, low-end, and high-end machines

### How to Invoke

```
Use research-analyst to research [specific topic].
Focus on: [2-3 specific research questions].
Evaluate approaches for: [criteria relevant to this project].
```

### Research Deliverables

The research agent should return:
1. **Root cause analysis** — why the problem occurs, with evidence
2. **Approach comparison** — 3-4 options ranked by precision, input lag, cross-platform reliability
3. **Recommended approach** — with pseudocode and rationale
4. **Relevant theory** — applicable concepts (dead-band, hysteresis, PID, quantization, etc.)
5. **Risks and trade-offs** — what could go wrong with each approach

### Example

```
Use research-analyst to research X oscillation in discrete position systems.
Focus on: why velocity prediction fails at sub-pixel distances,
          how dead-band controllers handle quantized feedback,
          whether opposite-direction braking reduces overshoot.
Evaluate for: precision, input lag, VM compatibility.
```

### Skip Research When

- The fix is straightforward (typo, config change, obvious bug)
- A documented pattern in `/docs/` already solves the problem
- The problem and solution are well-understood from prior experience

---

## Step 3: List Solutions & Choose

### Evaluation Criteria (Priority Order)

When evaluating solutions, prioritize these factors:

1. **Input Lag** - Minimize delay between command and action
2. **Frame Drops** - Avoid solutions that cause stuttering or dropped frames
3. **Computational Resources** - Prefer lightweight solutions (CPU, memory)
4. **Reliability** - Consistent behavior across different systems
5. **Code Simplicity** - Prefer clean, maintainable implementations

**Note:** Effort/complexity is NOT a deciding factor. Choose the objectively best solution regardless of implementation difficulty.

### Reference Past Implementations

Before generating new solutions, check `/docs/` for prior art:

- **Reuse proven patterns** — If a past fix solved a similar problem (e.g., key re-tap for stuck detection in `movement-improvements.md §12`), adapt it rather than designing from scratch.
- **Respect existing thresholds** — Docs record tuned values (tolerances, timeouts, retry counts). Don't override these without understanding why they were chosen.
- **Avoid contradicting past fixes** — A new solution should not undo a previous one. Cross-check that your approach is compatible with documented behavior.
- **Cite the reference** — When a solution builds on a documented pattern, note it: *"Based on zero-movement detection (movement-improvements.md §12)"*.

### For Each Solution, Provide

1. **Approach Name** (concise title)
2. **How It Works** (1-3 sentences)
3. **Performance Impact**:
   - Input lag: None / Low / Medium / High
   - Frame impact: None / Low / Medium / High
   - CPU/Memory: Minimal / Low / Medium / High
4. **Pros** (list 2-3 advantages)
5. **Cons** (list 2-3 disadvantages)

### Decision Process

```
┌─────────────────────────────────────────┐
│ 1. List all viable solutions            │
├─────────────────────────────────────────┤
│ 2. Evaluate each against criteria:      │
│    - Input lag                          │
│    - Frame drops                        │
│    - Computational cost                 │
│    - Reliability                        │
│    - Accuracy                           │
├─────────────────────────────────────────┤
│ 3. Evaluate COMBINATIONS of solutions   │
│    - Can two approaches be combined?    │
│    - Does A+B cover more edge cases?    │
│    - Does combining add complexity or   │
│      increase resource usage?           │
│    - Use comparison table for clarity   │
├─────────────────────────────────────────┤
│ 4. Is there a clear winner?             │
│    YES → Proceed with best solution     │
│    NO  → Prompt user to choose          │
└─────────────────────────────────────────┘
```

### Combination Evaluation

Always consider whether solutions can be **combined** to produce a stronger outcome:

1. **Complementary coverage** — If A handles 80% of cases and B handles 20%, combining them may cover 100% 
2. **Layered strategies** — A data-driven approach (layout search) + a heuristic fallback (walk to center) is more robust than either alone
3. **Resource check** — Only combine if the overhead is additive (not multiplicative). Check total CPU, memory, and step/time budget
4. **Compare in a table** — Use a comparison table with all criteria columns (input lag, accuracy, reliability, CPU, etc.) to visually identify dominance. The combined approach should dominate or match on every dimension

Example (from §29 Layout-Guided Rope Search Walk):
```
| Criterion | A: Layout Search | B: Progressive Blind | D: A+B Combined |
|---|---|---|---|
| Input Lag | None | Low | None |
| Accuracy | High | Medium | Highest |
| Reliability | High | Medium | Highest |
| Invasiveness | Low | Low | Low |
→ D dominates: A's accuracy + B's fallback = no blind spots
```

### Example

```
SOLUTION A: Skip Walk Probes for Double-Tap Classes
- Skip safety check and probe steps, use only continuous walk
- Performance: Input lag: None | Frames: None | CPU: Minimal
- Pros: Simple, minimal changes, preserves edge detection during main walk
- Cons: Loses early edge detection from probes

SOLUTION B: Longer Direction Hold Time
- Hold direction key longer before releasing, prevent double-tap recognition
- Performance: Input lag: Medium | Frames: None | CPU: Minimal
- Pros: Works for all classes, no code changes
- Cons: Slower movement, adds artificial delay

SOLUTION C: Hold Direction Continuously (Loop-Level Management)
- Keep direction key held across entire adjustment phase, release only on direction change
- Performance: Input lag: None | Frames: None | CPU: Minimal
- Pros: Zero double-tap risk, smoothest movement, fewest key events
- Cons: Requires refactoring key management to main loop

BEST SOLUTION: C
- Lowest input lag (no artificial delays)
- No frame impact
- Most efficient (fewest key events = least CPU)
- Most reliable (impossible to trigger double-tap)

→ PROCEEDING WITH SOLUTION C
```

### When to Prompt User

Only ask for user input when:
- Two or more solutions have **equivalent performance characteristics**
- Trade-offs are subjective (e.g., memory vs CPU, both acceptable)
- Solution affects user-facing behavior that requires preference

```
Multiple solutions are equally viable:
A) Memory-optimized approach (lower RAM, slightly higher CPU)
B) CPU-optimized approach (lower CPU, slightly higher RAM)

Both have: No input lag, no frame drops, acceptable resource usage.
Which do you prefer?
```

---

## Step 4: Review Skills, Implement & Simplify Code

### Skill Design Review (skill-architect plugin)

Run the `skill-architect` plugin on affected files **before writing the implementation**. This ensures the design follows state machine, timing, and error recovery best practices, so the implementation is planned correctly from the start.

```
Use skill-architect to review [file/skill].
Context: [what will change and why].
Focus on: [state machine / timing / error recovery / key management].
```

The skill-architect returns: assessment vs. best practices, prioritized recommendations, suggested code structure, state diagrams, and test scenarios. Use these outputs to guide your implementation.

Skip when changes are purely cosmetic (rename, formatting).

### Implementation

Write the implementation following the chosen solution from Step 3 and the skill-architect's recommendations (if applicable). Ensure:

- Clear separation of concerns — each function/class has a single responsibility
- Consistent naming — descriptive variable and function names
- Proper error handling — handle edge cases explicitly
- Inline documentation — docstrings for public methods, comments only for non-obvious logic

### Code Simplification (code-simplifier plugin)

After writing or modifying code, **always run the code-simplifier** on all modified files. The code-simplifier:

1. **Preserves functionality** — never changes what the code does, only how it's expressed
2. **Reduces complexity** — eliminates unnecessary nesting, redundant abstractions, dead code
3. **Improves readability** — clear names, explicit logic, no cleverness over clarity
4. **Enforces consistency** — consistent patterns across the codebase
5. **Removes noise** — comments that describe obvious code, unused imports

### Simplification Rules

- **Avoid nested ternaries** — use if/else or early returns
- **Prefer explicit over compact** — a 5-line if/else is better than a dense one-liner
- **Single responsibility** — functions should do one thing. If a function needs comments explaining its sections, split it
- **No magic numbers** — use named constants with clear purpose
- **Reduce indentation depth** — max 3 levels; use early returns and guard clauses
- **Group related code** — related constants, methods, and logic should be adjacent

### When to Run code-simplifier

- After implementing any code changes (Step 4)
- After fixing bugs that touched multiple methods
- When reviewing existing code during research
- Periodically on the full codebase (quarterly with doc reviews)

### Example

```
1. Run skill-architect on resources/command_books/mech.py (if skills changed)
2. Write the implementation using skill-architect's recommendations
3. Run code-simplifier on src/routine/components.py
4. Run code-simplifier on src/common/movement.py
5. Verify functionality is preserved
6. Proceed to Step 5 (documentation)
```

---

## Step 5: Update Documentation

### Types of Docs to Update

1. **Problem/Solution Doc** (in `/docs/`) if it's a system-level change
   - Create new doc if no existing topic covers it
   - Example: `docs/double-tap-dash-prevention.md`

2. **Code Documentation** (docstrings in relevant files)
   - Update method/class docstrings to explain behavior
   - Reference the solution approach

3. **README.md** or relevant guide
   - If it affects user-facing features
   - Add to Table of Contents if creating new doc

### Documentation Format Template

```markdown
# [Problem Title]

## Problem Statement

[1-2 sentence description of the issue]

## Context

- Affected files: `src/path/file.py`
- Related classes/functions: ClassName, function_name()
- Severity: [Critical/High/Medium/Low]

## Root Cause

[Explain why the problem occurs]

## Solution

### Approach

[How the solution works, what changed]

### Implementation

[File changes and code examples]

### Usage

[How to use/configure the solution]

## Testing

[How to verify the fix works]

## Related Issues

- Issue/PR reference
- Related docs
```

### Renaming & Regrouping

If docs need reorganization:
- Check if existing topics can be merged or split
- Keep file naming consistent (`kebab-case.md`)
- Update Table of Contents and cross-references
- Example: If docs cover "movement" broadly, could split into:
  - `movement-system.md` (overview)
  - `adaptive-timing.md` (timing details)
  - `double-tap-prevention.md` (class-specific avoidance)

---

## Step 6: Create Commit

### Using Commitizen

Install if needed:
```bash
pip install commitizen
# or npm install -g commitizen
```

Create a commit:
```bash
cz commit
```

Follow the interactive prompts:

1. **Type**: Select `feat` (feature) or `fix` (bug fix)
   - `feat`: New functionality or improvement
   - `fix`: Bug fix or correction

2. **Scope** (optional): Which component?
   - Examples: `adjust`, `mech`, `movement`, `timing`
   - Leave blank if affects multiple components

3. **Subject** (50 chars max): What changed?
   - Start with verb: Add, Fix, Update, Improve
   - Reference the problem briefly
   - Example: "prevent double-tap dash during adjust"

4. **Body** (optional but recommended):
   - Explain what changed and why
   - Reference the doc or problem statement
   - Example:
     ```
     Merged safety check and probe into continuous direction hold with
     opposite-direction braking to prevent double-tap dash.
     
     This prevents Mechanic (and similar classes) from triggering
     dash ability during position adjustment.
     
     Closes: #15
     ```

5. **Breaking Changes?**: Usually `no`

### Commit Examples

#### Example A: Bug Fix
```bash
$ cz commit
Type [feat|fix]: fix
Scope (optional): [adjust]: adjust
Subject: prevent double-tap dash triggering during micro-walk
Body: Merged probe into continuous direction hold with opposite-direction
braking. Removes _skip_walk_probes workaround for Mechanic.
Breaking: n
```

Result:
```
fix(adjust): prevent double-tap dash triggering during micro-walk

Merged probe into continuous direction hold with opposite-direction
braking. Removes _skip_walk_probes workaround for Mechanic.
```

#### Example B: Feature Addition
```bash
$ cz commit
Type [feat|fix]: feat
Scope (optional): [timing]: timing
Subject: add performance profile detection for low-end systems
Body: Implemented auto-detection of system performance profile based
on benchmark tests. Automatically scales adaptive timings accordingly.
Breaking: n
```

Result:
```
feat(timing): add performance profile detection for low-end systems

Implemented auto-detection of system performance profile based
on benchmark tests. Automatically scales adaptive timings accordingly.
```

### Best Practices

- **Atomic commits**: One logical change per commit
- **Descriptive messages**: Future developers should understand the "why"
- **Reference docs**: If committing code that updates docs, do it in same commit
- **Test before commit**: Ensure changes work and don't break other tests
- **Link issues**: Use `Closes: #123` in body if fixing a GitHub issue

---

## Agent Plugins

Agent plugins live in `/claude-plugins/` and extend the workflow with specialized capabilities.

### Available Plugins

| Plugin | File | Purpose | Used In |
|--------|------|---------|---------|
| **research-analyst** | `claude-plugins/research-analyst.md` | Deep research on unfamiliar domains, algorithm design, control theory, cross-platform analysis | Step 2: Research Solutions |
| **skill-architect** | `claude-plugins/subagent-skills/skill-architect.md` | State machine design, timing, error recovery, and key management best practices for command book skills | Step 4: Review Skills, Implement & Simplify |
| **code-simplifier** | `claude-plugins/code-simplifier.md` | Simplify code for clarity, consistency, and maintainability while preserving functionality | Step 4: Review Skills, Implement & Simplify |

### research-analyst

**Model:** Sonnet (fast, cost-effective for research)  
**Tools:** Read, Grep, Glob, WebFetch, WebSearch  
**Invocation:** Via subagent with detailed research prompt

Use when you need to:
- Understand root causes in unfamiliar systems
- Compare 3-4 algorithmic approaches with evidence
- Research control theory, signal processing, or game engine patterns
- Analyze logs to identify statistical patterns
- Evaluate cross-platform trade-offs (VM vs high-end)

### skill-architect

**Model:** Opus (high quality for architectural review)  
**Tools:** Read, Grep, Glob  
**Invocation:** Via subagent on command book files or skill classes

Use when you need to:
- Plan implementation before writing code
- Design a new skill with proper state machine, cooldown tracking, and error recovery
- Audit existing code for anti-patterns (orphaned keys, unbounded waits, silent failures)
- Refactor timing to use the action type system instead of hardcoded sleeps
- Review skill composition (combos, sequential casts, interruptible chains)
- Ensure key management safety (paired press/release, direction key conflicts)

Returns: assessment vs. best practices, prioritized recommendations, suggested code structure, state diagrams, test scenarios.

### code-simplifier

**Model:** Opus (high quality for code refactoring)  
**Invocation:** Via subagent on specific files or directories

Use when you need to:
- Clean up code after implementing changes
- Reduce complexity and nesting depth
- Remove dead code, redundant abstractions, obvious comments
- Enforce consistent naming and patterns
- Ensure separation of concerns

### Adding New Plugins

Create a new `.md` file in `/claude-plugins/` with YAML frontmatter:

```yaml
---
name: plugin-name
description: "What this plugin does"
tools: Read, Grep, Glob, WebFetch, WebSearch
model: sonnet
---

[System prompt for the plugin agent]
```

Then reference it in this guide under the appropriate workflow step.

---

## Documentation Organization

### Current Structure

```
docs/
├── action-type-timing-system.md     # Centralized action categorization, per-command timing
├── ardent-revival-state-fix.md      # Ardent/revival race condition, state overwrite
├── codebase-simplification.md       # Code cleanup decisions, dead code removal
├── gui-theme-updates.md             # GUI styling and theming
├── keyboard-hook-cleanup.md         # Keyboard hook & interception driver cleanup on exit
├── menu-window-interface.md         # GameInterface ABC, all game controllers
├── mobbing-key-management.md        # Mobbing key hold/release, direction key safety
├── movement-improvements.md         # Movement system: adjust, micro-walk, teleport, edge detection
├── performance-optimizations.md     # CV pipeline, frame capture, template matching
├── smooth-cursor-movement.md        # Cursor interpolation and smoothing
├── startup-optimizations.md         # Init sequence, device setup, freeze prevention
├── unified-base-commands.md         # Unified base classes, class-variable config, hook methods
├── x-axis-oscillation-analysis.md   # X-axis oscillation root cause, dead-band analysis
```

### Guidelines for New Docs

1. **Name**: Use descriptive, kebab-case names (`feature-description.md`)

2. **Placement**: 
   - System-level changes: `/docs/`
   - Class-specific: Comment in command book or link from overview doc
   - Internal modules: Consider inline docstrings first, then doc if complex

3. **Cross-Reference**: 
   - Link related docs
   - Update main README Table of Contents
   - Reference from code docstrings

4. **Sections to Include**:
   - Problem Statement (what was wrong)
   - Solution (what changed)
   - Implementation (code examples)
   - Usage (how to use it)
   - Related Issues/PRs

### Reorganization Priority

Review docs quarterly to:
- Consolidate overlapping topics
- Split overly long documents (>500 lines)
- Improve clarity and navigation
- Ensure examples are up-to-date

---

## Commit Guidelines

### Commit Types (Commitizen Standard)

| Type | Use When | Example |
|------|----------|---------|
| `feat` | Adding new functionality | "feat: add voice support for rune callouts" |
| `fix` | Fixing a bug | "fix: prevent dash triggering during adjust" |
| `docs` | Documentation changes only | "docs: update movement system guide" |
| `style` | Code style (no logic change) | "style: format timing module" |
| `refactor` | Restructuring code | "refactor: consolidate movement factories" |
| `perf` | Performance improvements | "perf: optimize template matching" |
| `test` | Adding/updating tests | "test: add adjust edge detection tests" |
| `ci` | CI/CD changes | "ci: add pre-commit hooks" |

### Scope Guidelines

Scopes should be specific modules or features:

```
- adjust         (Adjust class in components)
- movement       (Movement system and factories)
- mech, bishop, etc. (Class-specific changes)
- gui            (GUI enhancements)
- timing         (Adaptive timing system)
- detection      (CV and detection)
```

### Subject Line Rules

1. **Keep it short**: 50 characters maximum
2. **Use imperative mood**: "add", "fix", "update" (not "added", "fixes", "updates")
3. **No period at end**: "add feature", not "add feature."
4. **Reference what changed**: "adjust", "mechanic", not just "bug"

❌ **Bad**:
```
Fix mechanic bug
updates the code
fixed the issue where adjust was broken
```

✅ **Good**:
```
fix(adjust): prevent double-tap dash in mechanic
feat(movement): add teleport skip for short distances
docs: update timing configuration guide
```

### Full Commit Structure

```
<type>(<scope>): <subject>

<body>

<footer>
```

**Example Full Commit**:
```
fix(adjust): prevent double-tap dash triggering micro-walk

Merged safety check and probe into continuous direction hold with
opposite-direction braking. Removes _skip_walk_probes workaround.

The probe steps were causing multiple direction key taps, which
triggered the double-tap dash ability. A single continuous hold
with opposite-direction braking achieves edge detection while
preventing dash triggers for all classes.

Tested with Mechanic on various platforms. Edge detection still works
during the main continuous walk phase.

Closes: #42
Related-to: performance-optimizations.md
```

---

## Checklist for Agent Tasks

Before marking a task complete, verify:

- [ ] **Docs reviewed** - Checked `/docs/` for related past fixes, patterns, and thresholds
- [ ] **Problem identified** - Clear problem statement with context and doc references
- [ ] **Research done** - Used research-analyst for complex/unfamiliar problems (or justified skipping)
- [ ] **Solution chosen** - Selected approach documented, compared against past implementations
- [ ] **Skills reviewed** - Ran skill-architect on affected files before implementing
- [ ] **Code implemented** - Changes follow project style, patterns, and skill-architect recommendations
- [ ] **Code simplified** - Ran code-simplifier on all modified files
- [ ] **Docs updated** - New/updated doc in `/docs/` with problem + solution
- [ ] **Docs organized** - Related docs reviewed for consolidation/improvement
- [ ] **Commit created** - Used `cz commit` with type, scope, and referential subject
- [ ] **Tested** - Changes verified to work as intended
- [ ] **No breaking changes** - Or documented explicitly if breaking

---

## Example: Complete Workflow

### Problem Identified
```
Mechanic class dashes uncontrollably during Adjust position fine-tuning due to
multiple direction taps triggering double-tap dash ability.
```

### Solutions Listed
```
A) Continuous direction hold + opposite-direction brake
B) Use longer key holds between taps
C) Skip probes entirely (workaround)
→ CHOOSE: A (most effective, preserves edge detection)
```

### Doc Updated
Updated `docs/movement-improvements.md` §9 explaining:
- Root cause: separate probe taps trigger double-tap dash
- Solution: continuous hold + opposite-direction braking
- Implementation: merged safety+probe into single key press
- Usage: works for all classes automatically

### Commit Created
```bash
$ cz commit
# Type: fix
# Scope: adjust
# Subject: prevent double-tap dash triggering during micro-walk
# Body: [explanation as above]

$ git log --oneline -1
# fix(adjust): prevent double-tap dash triggering during micro-walk
```

---

## Live Test & Monitor

### Overview

The bot writes all console output (stdout/stderr) to `logs/session.log` with timestamps. This enables agents to monitor bot behavior in real-time during test runs without interfering with the GUI or game window.

```
┌─────────────────────────────────────────────────────────┐
│ 1. USER starts bot normally (python main.py)            │
│ 2. Bot auto-creates logs/session.log (line-buffered)    │
│ 3. AGENT reads logs/session.log to monitor behavior     │
│ 4. USER triggers the scenario (e.g. enable routine)     │
│ 5. AGENT analyzes logs, proposes fixes                  │
│ 6. USER stops bot → AGENT applies fix → repeat          │
└─────────────────────────────────────────────────────────┘
```

### How It Works

All `print()` output is automatically mirrored to `logs/session.log` via the log capture system in `src/gui/view/logs.py`:

- **EarlyLogCapture** — captures startup prints before GUI loads
- **TextRedirector** — captures all prints after GUI loads
- Both write to the log file with `[HH:MM:SS.mmm]` timestamps
- Log file is **line-buffered** (flushes every line) for real-time reading
- Log file is **overwritten** each session (not appended)
- `logs/` directory is in `.gitignore`

### Log Format

```
[14:32:01.123] [~] Started main bot loop
[14:32:01.456] [Adjust] Target: (0.500, 0.300), Current: (0.512, 0.298), Error: 0.0124
[14:32:01.789] [Adjust] ✓ Final: (0.501, 0.300), Error: 0.0010, Steps: 3/15
[14:32:02.100] [Rune] Target position: (0.500, 0.300)
```

### Agent Monitoring Workflow

#### Reading Recent Logs

```bash
# Read last 50 lines
Get-Content logs/session.log -Tail 50

# Live tail (continuous monitoring)
Get-Content logs/session.log -Wait -Tail 20

# Search for specific events
Select-String -Path logs/session.log -Pattern "\[Adjust\]"
Select-String -Path logs/session.log -Pattern "\[Rune\]"
```

#### What to Look For

| Pattern | Indicates |
|---------|-----------|
| `[Adjust]` repeated many times | Oscillation or stuck position |
| `Error:` not decreasing | Walk overshoot or wrong direction |
| `[Rune] ⚠` | Rune solving issues |
| `Steps: 15/15` | Hit max steps (didn't converge) |
| Large gap in timestamps | Freeze or blocking call |
| `velocity:` values | Predictive stop behavior (with debug) |

#### Debug Mode

Enable **Debug Adjust** checkbox in the GUI Logs tab to get detailed per-step output:

```
[Adjust] Step 5: pos=(0.512, 0.300) d_x=-0.012 d_y=0.000 priority=1
[Adjust] Walk RIGHT for 0.012, velocity: 0.45/s, predicted_stop: 0.501
```

### Test Run Checklist

Before a test run:

- [ ] Ensure `logs/` directory exists (auto-created on startup)
- [ ] Note which character/class is being tested
- [ ] Enable Debug Adjust if detailed movement logs needed
- [ ] Have the specific scenario ready (rune location, map, etc.)

During monitoring:

- [ ] Watch for oscillation patterns (alternating LEFT/RIGHT in logs)
- [ ] Check error convergence (Error values should decrease)
- [ ] Monitor step counts (high = slow convergence)
- [ ] Note any `⚠` warnings in rune solving

After test run:

- [ ] Copy relevant log sections for analysis
- [ ] Reference specific timestamps and patterns in problem reports
- [ ] Compare against documented thresholds in `/docs/movement-improvements.md`

---

## Questions?

Refer to:
- **Conventional Commits**: https://www.conventionalcommits.org/
- **Commitizen CLI**: https://commitizen-tools.github.io/commitizen/
- **Project README**: [README.md](README.md)
- **Individual Docs**: See `/docs/` folder for specific system documentation
