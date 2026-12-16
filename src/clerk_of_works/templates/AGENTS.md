# Agent instructions

Keep this file short. Only add what an agent cannot work out from the code.

## Red lines

- Never commit secrets, `.env` files or keys.
- Do commit `.clerk/state/` on the task branch. `.clerk/local/` is per-machine and gitignored.
- Never edit `AGENTS.md`, `.clerk/config.toml`, agent hook settings or CI config. Ask a human.
- Never skip hooks (`--no-verify`) or weaken tests to make code pass.

## How to work

1. Agree a short spec and acceptance tests before writing code.
2. Write the failing test first, then the smallest change that passes it.
3. Keep each change small (under 400 changed lines) and on its own branch.
4. Run `clerk check --worktree` before saying you are done.
5. Record progress with `clerk task log <id> "<note>"` so the next session can resume.

## Commands

<!-- Fill in: how to install, run, test and lint this project. -->

- Test: (add your test command)
- Lint: (add your lint command)
- In a team, `clerk team status` shows other branches and conflicts

## Detail on demand

Workflow and standards live in skills (`.agents/skills/`). Load one only when the task needs it.
