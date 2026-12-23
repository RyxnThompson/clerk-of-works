# 133: Name every change to the things that judge a change

- 2026-12-23 16:45 UTC: source and listed tests done; next: unit tests, docs, changelog, self-review, evidence steps
- 2026-12-23 16:55 UTC: Built: notice level, protected-change, policy-change as a notice, claims, [paths] reported, docs, evals. Full suite, evals and check:branch pass. Next: act on the fresh review, run the evidence steps, open the pull request.
- 2026-12-23 17:09 UTC: Fresh review: fixed a submodule hidden by .gitmodules, a line break in a file name, long lists of notices hiding other findings, and doc claims. Left: unused lines in test_card_133.py, which the brief says to leave. Next: evidence steps, pull request.
- 2026-12-23 17:50 UTC: Pull request 379 is open. Windows CI failed on one new test, whose set-up git on Windows refuses; the test now gives the name to the rule itself. Next: evidence steps again, then hand over.
