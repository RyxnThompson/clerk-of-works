# 226: Task state is lost between sessions: .gitignore ignores .clerk/state/

- 2026-12-20 13:18 UTC: Un-ignored .clerk/state/ in .gitignore; .clerk/local/ stays ignored. Next: doctor warning when .clerk/state/ is git-ignored, test-first.
- 2026-12-20 13:19 UTC: Added doctor warning when .clerk/state/ is git-ignored, with tests and a changelog fragment. Next: full checks, self-review, PR.
- 2026-12-20 13:23 UTC: Review fixes: doctor probes a nested state file and stays quiet on git errors. Tightening existing asserts to assertEqual was blocked by test-weakening (believed false block); left as is. Next: rerun checks, open PR.
- 2026-12-20 13:26 UTC: Final checks rerun on 698eefa, all green. Next: open PR. Tightening the doctor tests to assertEqual was blocked by test-weakening (believed false); left for a person to decide.
