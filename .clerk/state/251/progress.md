# 251: test-weakening: own lines free while the branch stays in credit

- 2026-12-20 19:56 UTC: Replaced the all-or-nothing fallback in test-weakening with a per-hunk position rule (_own_lines). Tests, two eval cases, docs, changelog done. Next: commit, gates, self-review, PR. Open: a branch that removed or moved a base assertion without replacing it in place still falls back.
