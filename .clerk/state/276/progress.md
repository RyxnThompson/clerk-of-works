# 276: bug: clerk init: writes hooks machine-wide under a global hooksPath, never runs after an existing hook's early exit, breaks commits when run in a subfolder, and follows symlinks out of the repository

- 2026-12-22 09:27 UTC: Built: one check over the whole plan in setup.py, the block goes first in existing hooks, doctor reads position. Tests in tests/test_init_stays_inside.py. Next: gates, self-review, PR with loop-report, then wait for the review.
