# 264: Loop guard: count review rounds and flag a fix loop that is not converging

- 2026-12-21 23:21 UTC: Tests written first (tests/test_loop_guard_rules.py, fixtures from recorded reviews). Next: tools/loop_guard/rules.py (pure), guard.py (GitHub layer), config.toml, draft loop-guard.yml, dry run, gates, PR.
- 2026-12-21 23:23 UTC: Built tools/loop_guard (rules.py, guard.py, config.toml, README, draft loop-guard.yml) with 70 tests; dry run on #252/#255/#258/#300-#303 done; zizmor clean on the draft. Next: gates, fresh-reviewer self-review, PR with loop-report. Lint does not cover tools/: ask Ryan to add it to .mise/config.toml.
- 2026-12-21 23:42 UTC: Fresh-reviewer findings fixed: ready needs head-reviewed to match and not be dismissed; comment-posted reviews count; round limit sticks; guard line anchored; brief header in config. Next: final gates, push, PR. For Ryan: 7 of 7 briefs on #289-#297 used '**brief-...' so would escalate; lint line for tools/.
- 2026-12-22 00:22 UTC: Ryan's two decisions built (brief comment 7931252419): both brief header styles; PRs with no loop block left alone unless an agent account opened them. Rebased on Ryan's acceptance commit. Next: gates, push, PR.
- 2026-12-22 01:07 UTC: PR #306 fix round 1. F16 cause: unclosed HTTPError in tests and in find_comment; on 3.15 its cleanup prints a ResourceWarning into another test's captured output. Next: tests for F1-F11, fixes, gates, PR update.
- 2026-12-22 01:08 UTC: Round 1 fixes done for F1-F11 and F16 with tests; next: 3.15 proof, gates, push, PR description and comment.
