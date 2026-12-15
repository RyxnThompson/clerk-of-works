## What this changes

<!-- One or two sentences. Link the issue it fixes, for example: Fixes #12 -->

## How it was checked

- [ ] `python -m unittest discover -s tests -t .` passes
- [ ] `ruff check src tests && ruff format --check src tests` passes
- [ ] `harness check --worktree` passes
- [ ] A new or changed rule has tests, eval cases (one it catches, one it stays quiet on) and an entry in `rules.py` and `docs/configuration.md`
- [ ] A new default has its evidence in `docs/evidence.md`
- [ ] `CHANGELOG.md` has a line under Unreleased, if users will notice the change

## AI assistance

<!-- Which tool helped, if any. You are accountable for every line: read and understand it before asking for review. -->
