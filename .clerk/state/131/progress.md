# 131: harden: make the security scan fail loudly when it cannot load its rules

- 2026-12-22 02:43 UTC: Baseline green (1143 tests; run with </dev/null, a test reads stdin). Reproduced all gaps on main. Next: tests in tests/test_security_scan.py, then security.py, docs, changelog, PR per brief.
- 2026-12-22 02:44 UTC: Fix, tests, docs and changelog written; 18 scan tests pass. Next: gates on the commit, self-review, PR, then the review loop in the brief.
