# 341: A review must cover the main it will merge into

- 2026-12-23 15:43 UTC: Built: history.py (the check by code), the rule in rules.py, --open and a second workflow draft, wait.py's after, standing files. All card tests pass with only the marks removed.
- 2026-12-23 16:02 UTC: All gates pass on a0bea35 (489 lines). Ryan asked for a fresh sub-agent review before the first hand-over: running. Next: check its findings, fix with tests, commit these notes, run every gate again, push, open the pull request.
- 2026-12-23 16:12 UTC: Sub-agent review: 9 findings. Fixed 8 (standing files could leave both sessions waiting; after was quiet on an owner's pasted block; odd mergeable answer; failed reads repeated; wording; 3 missing tests). Left 1: files that cannot be read are shown as waiting for a review.
- 2026-12-23 17:44 UTC: Round 0 review: ready, no blocking findings. Main moved to 7d0afe8 (#377, a card and its tests): brought in as round 1.
- 2026-12-23 18:41 UTC: Round 1 review: ready, no findings. Main moved to c63aad3 (#366, a card, its tests and recordings): brought in as round 2; .gitignore changed on both sides, different lines.
