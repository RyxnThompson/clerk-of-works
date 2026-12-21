# 264: Loop guard: count review rounds and flag a fix loop that is not converging

- 2026-12-21 23:21 UTC: Tests written first (tests/test_loop_guard_rules.py, fixtures from recorded reviews). Next: tools/loop_guard/rules.py (pure), guard.py (GitHub layer), config.toml, draft loop-guard.yml, dry run, gates, PR.
- 2026-12-21 23:23 UTC: Built tools/loop_guard (rules.py, guard.py, config.toml, README, draft loop-guard.yml) with 70 tests; dry run on #252/#255/#258/#300-#303 done; zizmor clean on the draft. Next: gates, fresh-reviewer self-review, PR with loop-report. Lint does not cover tools/: ask Ryan to add it to .mise/config.toml.
- 2026-12-21 23:42 UTC: Fresh-reviewer findings fixed: ready needs head-reviewed to match and not be dismissed; comment-posted reviews count; round limit sticks; guard line anchored; brief header in config. Next: final gates, push, PR. For Ryan: 7 of 7 briefs on #289-#297 used '**brief-...' so would escalate; lint line for tools/.
