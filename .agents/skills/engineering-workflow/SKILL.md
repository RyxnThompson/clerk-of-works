---
name: engineering-workflow
description: Spec, test-first, small-change delivery loop with harness checks and session handoff. Use when starting or resuming any coding task.
---

# Engineering workflow

## Start or resume

1. Run `harness task status`, then `harness task feature <id> list`, and read the task's `progress.md`.
2. Run the project's tests once to confirm the starting point is green.
3. Pick the highest-priority failing feature. Work on one at a time.

## Each change

1. If the spec is unclear, ask the user before coding. Do not guess requirements.
2. Write or update a failing test that captures the requirement.
3. Make the smallest change that passes it. No speculative abstraction.
4. Run the tests, then `harness check --worktree`. Fix blocking findings.
5. Commit with a message that says why. Keep changes under 400 lines.
6. Mark it passing with `harness task feature <id> done <n>` only when its tests pass.

## Working alongside others

- If the user works in a team, start tasks with `harness task start <id> "<title>" --worktree` and work only in that folder. Use the ports and database suffix in `.harness/local/slot.env`.
- Run `harness overlap` and `harness merge-check` before pushing and tell the user about any problems.
- If the harness says team rules changed on main, re-read AGENTS.md and rebase before continuing.
- Never edit migrations, schemas or lockfiles without approval. Ask the user.
- When the user makes a design decision, record it with `harness decide "<decision and why>" --task <id>`. Never edit past decisions.

## Before stopping

- Run `harness task log <id> "<what changed, what is next, open questions>"`.
- Never claim done while checks fail. Say what is outstanding instead.

## Context budget

When the harness warns that context is filling up, write progress first,
then compact or start a fresh session. Prefer reading the specific lines you
need over whole files.
