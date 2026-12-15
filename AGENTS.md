# Agent instructions: engineering-harness

This repository builds the harness itself. Only non-obvious rules live here.

<!-- engineering-harness:start -->
## Red lines

- Never commit secrets, `.env` files or keys. Test fixtures build fake secrets at runtime (see `tests/helpers.py`) so the repository's own scan stays clean.
- Never edit `AGENTS.md`, `.harness/config.toml`, agent hook settings or CI config. Ask a human.
- Never skip hooks (`--no-verify`) or weaken tests to make code pass.
<!-- engineering-harness:end -->

## Rules for this codebase

- Core package (`src/harness/`) uses the Python standard library only. No runtime dependencies: the harness must run in locked-down environments.
- Checks must be deterministic code, never model calls. Output stays terse but always includes file, line, rule and fix.
- Adapters (`src/harness/adapters.py`) only route events to the hook launcher; rules never live in adapters.
- Never print a detected secret value.

## Commands

- Install for development: `pip install -e .`
- Test: `python -m unittest discover -s tests -t .`
- Lint and format: `ruff check src tests && ruff format --check src tests`
- Self-check: `harness check --worktree`
- Changed lines tested: `coverage run -m unittest discover -s tests -t . && coverage xml && harness coverage --worktree`
- Tests catch bugs (after committing): `harness mutate`

## Detail on demand

Workflow skill: `.agents/skills/engineering-workflow/SKILL.md`. Design and evidence: `docs/`.
