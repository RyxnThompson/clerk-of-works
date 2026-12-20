# 251: test-weakening: own lines free while the branch stays in credit

- 2026-12-20 19:56 UTC: Replaced the all-or-nothing fallback in test-weakening with a per-hunk position rule (_own_lines). Tests, two eval cases, docs, changelog done. Next: commit, gates, self-review, PR. Open: a branch that removed or moved a base assertion without replacing it in place still falls back.
- 2026-12-20 20:07 UTC: Ryan decided (issue comment 20:06Z): per-commit check uses CI's net count against the merge base; delete own-line discounting and 6b06dbb hunk matching; gap eval pointing at #112. Rebuilding.
- 2026-12-20 20:11 UTC: Net-count rule built: _on_branch adds the branch's committed net to the change's; tests, evals (3 old must-reports now gap- cases pointing at #112, 1 gutted gap, 1 must-report, 2 clean), docs, changelog. Next: gates, self-review, PR.
