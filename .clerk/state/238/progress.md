# 238: test-weakening at commit compares with branch base

- 2026-12-20 15:03 UTC: test-weakening at commit discounts removed assertion lines the branch added since its merge base with team.base (main). Tests in tests/test_checks.py, evals clean-tightening-a-test-the-branch-added and assertion-removed-from-base-test-in-later-commit; eval runner gained [branch_before]. Next: PR.
- 2026-12-20 15:21 UTC: Review found renames/reformat/move in earlier commits let base deletions through. Added failing tests; fix: discount only while branch has removed no base assertion, using a full -M diff filtered to test files. Then: eval runner guard for branch_before+kind=branch, rerun evidence, PR (Evidence needs env checks: uv 0.13.14 at /usr/local/bin, PATH prefix for git).
- 2026-12-20 15:49 UTC: All checks green on 8991aa5; pushing and opening PR.
- 2026-12-20 16:06 UTC: Round 3: fixing review findings 1 (offset: added pays for discounted first) and 2 (match by HEAD line position, not text). Follow-ups: 3,4,5,6-partial.
- 2026-12-20 16:14 UTC: False block at commit (main's clerk, test-weakening block, 8 removed): compacting this branch's own tests to fit change-size; the #238 bug itself. Reverted the test compaction; trimming non-test lines instead.
