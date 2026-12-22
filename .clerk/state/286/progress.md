# 286: test: deleting eval cases still passes, and rules and security paths have no tests that would notice a regression

- 2026-12-22 09:14 UTC: Env done, main 3b17764, baseline 1168 tests OK. Plan: evals/index.py (lines built from raw TOML, never filled placeholders), python -m evals --write-index; tests/test_eval_index.py (list agrees + every rule caught + exceptions); stdin='' in two test_team tests; docs; .gitignore entry. Now: probing routes for exception rules (conflict-unchecked/ci-step/not-checked via git_settings). security-scan is covered only by a cannot_check case.
- 2026-12-22 09:18 UTC: Committed. Next: gates, mutation of revert, self-review, PR, CI, review loop. Exceptions 7 (not 10): ci-step, not-checked, conflict-unchecked have cases via git_settings.
- 2026-12-22 09:18 UTC: Handoff: branch claude/kind-maxwell-immmhn committed. Brief = issue #286 comment 7944761944. Running gates now, then PR, CI wait, review loop.
- 2026-12-22 10:30 UTC: Round 1: cases added for loop-detected, retry-budget, conflict-unchecked; 5 exceptions remain (mutation, overlap, dependency-missing, dependency-new, security-issue). The earlier note saying 7 is out of date.
