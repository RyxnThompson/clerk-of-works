# 305: fix: commits made without Clerk's commit hook go unreported here; skip empty and web-editor commits, then turn unchecked-commit on

- 2026-12-22 02:29 UTC: Source and tests drafted: provenance.py, cli.py, config.py, tests/test_clerk_checked.py. Next: docs, rules text, template, changelog, evals, then PR per brief on issue 305 (comment 7934294711). Base 7909900, started 2026-12-22T02:26Z.
- 2026-12-22 02:44 UTC: All gates pass on the first commit. Checked on real PR branches 270, 290, 300, 301. Next: push, open PR, CI, then the review loop (brief steps 6 to 10).
- 2026-12-22 02:59 UTC: Review round 0 on PR 310: finding 1 (submodule test proved nothing) and 3 (no test for an unreadable commit) fixed with tests; 2 (failed git log reads as no commits, same on main) left as a follow-up. Next: gates, push, head pending, round 1, one PR comment.
