# Agent instructions: clerk-of-works

This repository builds the clerk itself. Only non-obvious rules live here.

<!-- clerk-of-works:start -->
## Red lines

- Never commit secrets, `.env` files or keys. Test fixtures build fake secrets at runtime (see `tests/helpers.py`) so the repository's own scan stays clean.
- Never edit `AGENTS.md`, `.clerk/config.toml`, agent hook settings or CI config. Ask a human.
- Never skip hooks (`--no-verify`) or weaken tests to make code pass.
<!-- clerk-of-works:end -->

## Rules for this codebase

- Core package (`src/clerk_of_works/`) uses the Python standard library only. No runtime dependencies: the clerk must run in locked-down environments.
- Checks must be deterministic code, never model calls. Output stays terse but always includes file, line, rule and fix.
- Adapters (`src/clerk_of_works/adapters.py`) only route events to the hook launcher; rules never live in adapters.
- Never print a detected secret value.

## Commands

- Set up for development: `mise install && mise run setup`. `mise tasks` lists every task.
- Test: `mise run test`
- Lint and format: `mise run lint` (`mise run fmt` fixes)
- Self-check while working: `mise run check` (uncommitted changes only)
- Before opening a PR, after committing: `mise run check:branch` and `mise run evals`. Fix any warning in code you changed. CI fails on warnings in lines a PR adds.
- Then follow the self-review skill (`.agents/skills/self-review/SKILL.md`) and put the commands you ran, with their output, in the PR's Evidence section.
- One issue per PR. Start a fresh session for each issue.
- Changed lines tested: `mise run coverage`
- Tests catch bugs (after committing): `mise run mutate`
- New files and directories must be added to `.gitignore`, which ignores every path it doesn't name.

## Detail on demand

Workflow skill: `.agents/skills/engineering-workflow/SKILL.md`. Design and evidence: `docs/`.
