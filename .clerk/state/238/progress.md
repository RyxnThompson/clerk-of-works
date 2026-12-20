# 238: test-weakening at commit compares with branch base

- 2026-12-20 15:03 UTC: test-weakening at commit discounts removed assertion lines the branch added since its merge base with team.base (main). Tests in tests/test_checks.py, evals clean-tightening-a-test-the-branch-added and assertion-removed-from-base-test-in-later-commit; eval runner gained [branch_before]. Next: PR.
