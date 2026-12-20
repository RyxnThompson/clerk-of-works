# 256: fix: merge gate passes git's hook variables to test commands

- 2026-12-20 19:48 UTC: Stopped at step 3 on a false protected-paths block (scratch repo hook path read as the project's). Next: failing worktree push test, then strip git's hook variables in gate.environment(). Open: do Clerk's own git calls misbehave under GIT_DIR; semgrep scan step.
