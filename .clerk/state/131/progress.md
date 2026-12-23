# 131: harden: make the security scan fail loudly when it cannot load its rules

- 2026-12-22 02:43 UTC: Baseline green (1143 tests; run with </dev/null, a test reads stdin). Reproduced all gaps on main. Next: tests in tests/test_security_scan.py, then security.py, docs, changelog, PR per brief.
- 2026-12-22 02:44 UTC: Fix, tests, docs and changelog written; 18 scan tests pass. Next: gates on the commit, self-review, PR, then the review loop in the brief.
- 2026-12-23 20:46 UTC: Baseline on main measured for D1-D4 (all exit 0 in CI). Plan: security.scan(required=...) set from _in_ci() in cli._scan; tests in tests/test_scan_in_ci.py
- 2026-12-23 20:48 UTC: Built: scan(required=) blocks in CI for D1-D4; docs, rules text, eval case and changelog written. Next: full steps, sub-agent self-review, PR
- 2026-12-23 21:00 UTC: Self-review by a fresh sub-agent done, its findings fixed. Next: evidence steps, push, PR, then the review loop. Follow-ups are in the PR.
