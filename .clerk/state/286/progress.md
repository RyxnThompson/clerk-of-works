# 286: test: deleting eval cases still passes, and rules and security paths have no tests that would notice a regression

- 2026-12-22 09:14 UTC: Env done, main 3b17764, baseline 1168 tests OK. Plan: evals/index.py (lines built from raw TOML, never filled placeholders), python -m evals --write-index; tests/test_eval_index.py (list agrees + every rule caught + exceptions); stdin='' in two test_team tests; docs; .gitignore entry. Now: probing routes for exception rules (conflict-unchecked/ci-step/not-checked via git_settings). security-scan is covered only by a cannot_check case.
