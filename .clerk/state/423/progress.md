# 423: A normal set-up is reported as a change to a protected file

- 2026-12-25 15:56 UTC: Built from the merged card: outcome.py, page, fragment, two eval cases; the three marks are off. Card tests pass on 3.11 to 3.15. Next: a fresh sub-agent attacks N1 to N5, real installs, evidence steps, push, PR. False block: protected-paths on .venv/bin/clerk (new) after mise run setup, 15:53 UTC, this very issue.
- 2026-12-25 16:05 UTC: A fresh sub-agent found three ways past N2: over 40 links, /proc/self/exe, macOS start bytes on Linux. Reproduced and fixed; the page says what is still reported. The card allows no new test cases, so these are checked by a scratch script only: a question for Ryan in the PR. Next: evidence steps, push, PR, review.
