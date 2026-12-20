# 243: test: evals that measure real behaviour: must-report cases, pinned severity, real events and a history replay

- 2026-12-20 16:34 UTC: Runner: pins, cannot_check, scan kind, merge_gate, branch_before (as #247). Replay: scripts/measure_firing_rates.py blocks per rule. Cases added. Next: docs, changelog, full checks, PR.
- 2026-12-20 16:36 UTC: Built all four Done-when items uncommitted: 698 changed lines, over the 400 limit. Asked user to choose a split (A: eval runner pins + cannot_check + cases + docs; B: history replay script + tests + evidence doc). Nothing committed yet.
- 2026-12-20 16:45 UTC: HANDOFF (context full). Committed 1414b2e + changelog drop; user chose ONE PR over 400 lines. PR NOT opened. Fresh review found, all to fix before PR:
1+2) replay judges old diffs against TODAY's files (run_all reads config.root from disk): run each commit in a git.temp_worktree checked out at the sha, with dataclasses.replace(config, root=work) to keep today's config; then RERUN and replace the evidence.md numbers (reviewer got 5 of 206: debug-statements 3, secrets 2; mine said 10 - wrong).
3) use hook diff flags: -c core.quotePath=false diff --no-color --no-ext-diff --no-textconv -U0 --diff-filter=ACMRD (color.ui=always zeroes it).
4) call git.fill_raw(root, changes, sha) so NUL-byte files are scanned for secrets.
5) refuse a rule pinned twice in expect. 6) refuse empty or non-string message_contains/severity.
7) _path_without: if git no longer on PATH, raise clear error; add test with a fake semgrep on PATH proving the scan case still reports 'not installed'.
8) #238 gap: main WARNS (test-weakening warn, eval default config), not blocks: fix wording in how-to and case note.
Minor: scorecard print found on pin failure; _run_ci_check annotation -> list[Found]; refuse message_contains on push cases.
Then: rerun test/lint/check:branch/evals/coverage, fails-on-main (worktree of HEAD with evals/runner.py + scripts/measure_firing_rates.py from origin/main), PR per user's 7 steps. Catches so far: commit-layer change-size warn x1 (true). Manual clerk check --worktree blocked run_case complexity+long-function (true, fixed by extracting _run_change).
- 2026-12-20 17:07 UTC: Review findings fixed (a5a8121). All checks pass; fails-on-main done. Waiting on the user to accept change-size (816 lines) before the push and PR. PR body draft: /tmp/claude-0/s/379637409864/scratchpad/pr.md
