---
name: resume
description: >
  Resume outstanding tasks from a previous session. Reads the task list, shows pending work,
  and asks the user which task to pick up next. Use when starting a new session, switching context,
  or the user wants to continue where they left off. Also triggers on: continue, pick up, what's next,
  outstanding, pending, backlog.
argument-hint: "[optional: task number or area to focus on]"
---

# Resume Workflow

Pick up outstanding work from previous sessions. Presents pending tasks and asks the user to choose what to work on next.

## Phase 1: Gather Context

**Actions**:

1. **Read task list** — Check for any pending/in-progress tasks:
   - Use TaskList to see all current tasks
   - Identify tasks that are `pending` or `in_progress`
   - Note any blocked tasks and what blocks them

2. **Check memory** — Read MEMORY.md for session context:
   - Recent decisions and TODOs
   - Any "IN PROGRESS" markers
   - VM infrastructure state

3. **Check git status** — See what's changed since last session:
   - `git status` for uncommitted work
   - `git log --oneline -5` for recent commits
   - Any stashed changes (`git stash list`)

4. **Check PRIORITY.md** (if in mushroom-world) — Current roadmap position

## Phase 2: Present Status

**Present to the user**:

1. **Summary** — One-line overview of where things stand
2. **Outstanding tasks** — Numbered list with status and brief description
3. **Recommended next task** — The highest-priority unblocked task, with reasoning
4. **Uncommitted changes** — Flag any work that needs committing

Format:
```
## Session Status

**Last session**: [brief summary from memory/git log]
**Uncommitted changes**: [yes/no — list if yes]

## Outstanding Tasks

1. [BLOCKED] Task description (blocked by: #N)
2. [PENDING] Task description ← Recommended next
3. [PENDING] Task description

## Recommended Next

**Task #2: [title]**
Reason: [why this should be next]
```

## Phase 3: Ask User

**ALWAYS ask the user before proceeding**:

- Present the recommended task
- Ask: "Want to proceed with this task, pick a different one, or make changes first?"
- Wait for user confirmation
- Use AskUserQuestion with the task options

**Do NOT auto-start any task. Always get explicit user approval.**

## Phase 4: Execute

Once the user picks a task:

1. Mark the task as `in_progress` via TaskUpdate
2. If it's a code change → invoke `/feature-dev` workflow
3. If it's monitoring/improvement → invoke `/improve` workflow
4. If it's documentation/cleanup → handle directly
5. When done, mark task as `completed` and loop back to Phase 2 to ask about the next task
