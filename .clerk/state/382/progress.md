# 382: The test suite runs side by side, and each evidence step has its own time limit

- 2026-12-23 21:00 UTC: Design: tools/run_tests.py runs each test file as its own process group, answers in a JSON file, a pipe to the runner tells a child it is orphaned, coverage data in a temp folder then combine. Then evidence LIMITS table, 'ran: x of y not noticed', engineer.md/reviewer.md time lines. Baseline of 3 runs is in the scratchpad today1-3.txt.
