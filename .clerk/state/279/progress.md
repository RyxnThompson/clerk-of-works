# 279: fix: Clerk fails or passes silently on SHA-256 repositories, broken config values, unreadable hook input, FIFOs and clean worktrees

- 2026-12-22 11:39 UTC: Read code, baseline green (1223 tests). Design settled: Problem list on Config, config.merged() for branches. Next: tests, then config.py.
- 2026-12-22 11:48 UTC: All five parts built, tests and eval cases added, docs and changelog written. Next: commit, gates, self-review, PR.
