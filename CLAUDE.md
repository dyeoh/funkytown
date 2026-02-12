# Funkytown — Claude Code Instructions

See [.github/copilot-instructions.md](.github/copilot-instructions.md) for the full project reference (architecture, coding standards, patterns, commit conventions).

This file adds Claude-specific workflow instructions.

---

## Agent Workflow (6-Step Process)

Every non-trivial task follows this strict process:

### Step 1: Identify Problem
- Problem statement (1-2 sentences): what's broken or missing
- Context: file paths, line numbers, error messages, logs
- Expected behavior
- Check `docs/` for related prior art before proposing solutions

### Step 2: Research Solutions
Use a subagent with the research-analyst prompt (`.github/prompts/research-analyst.prompt.md`) for:
- Unfamiliar domains (control theory, algorithms, signal processing)
- Complex trade-offs with non-obvious performance implications
- External best practices
- Skip when the fix is straightforward or documented in `docs/`

### Step 3: List Solutions & Choose
- Generate 2-4 approaches
- Evaluate each: input lag, frame drops, CPU/memory, reliability, code simplicity
- Consider combinations (A+B may cover more edge cases)
- Pick objectively best solution — effort is NOT a factor
- Only prompt user if solutions are equally viable

### Step 4: Implement & Simplify
- Run skill-architect subagent (`.github/prompts/skill-architect.prompt.md`) on command book changes BEFORE implementing
- Write the implementation
- Run code-simplifier subagent (`.github/prompts/code-simplifier.prompt.md`) on ALL modified files

### Step 5: Update Documentation
- Update the relevant doc in `docs/` (organized by module — see copilot-instructions.md)
- Format: current-state reference, not changelog
- If no doc exists for the affected system, create one

### Step 6: Create Commit
- Use conventional commits: `<type>(<scope>): <subject>`
- Types: feat, fix, docs, refactor, perf, style
- Imperative mood, 50 char max subject

---

## Evaluation Criteria (Priority Order)

1. **Input Lag** — minimize delay between command and action
2. **Frame Drops** — avoid stuttering or dropped frames
3. **CPU/Memory** — prefer lightweight solutions
4. **Reliability** — consistent across VMs, low-end, high-end
5. **Code Simplicity** — clean, maintainable implementations

---

## Task Completion Checklist

- [ ] Checked `docs/` for related prior art
- [ ] Clear problem statement with context
- [ ] Research done (or justified skipping)
- [ ] Solution chosen with comparison
- [ ] Skill-architect run (if command book changes)
- [ ] Code implemented following project patterns
- [ ] Code-simplifier run on modified files
- [ ] Documentation updated in `docs/`
- [ ] Conventional commit created
- [ ] No breaking changes (or documented)
