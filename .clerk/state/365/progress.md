# 365: Carry evidence over when only main has moved, in place of running everything again

- 2026-12-25 21:43 UTC: Built carry, carry.toml, evidence_carry.py, compare's carried and ci checks, engineer.md. Next: own tests in tests/test_loop_evidence_carry.py, fresh sub-agent attack, evidence, draft PR. Brief: issue 365 comment 8076958606.
- 2026-12-25 22:00 UTC: Sub-agent attack done: submodule, line-break names, settings types, compare wording fixed, tests added. Next: evidence steps on the last commit, push, draft PR, CI, hand over. Known limit: a dirty checkout refuses before an earlier carry is dropped. Clerk false block: protected-paths on a heredoc that edited no protected file.
- 2026-12-25 23:12 UTC: Merged #433 and #434; engineer.md keeps both. Planted 17 false beliefs; two tests were too weak and are fixed. PR 435 open. Next: evidence steps with main's newest tools, push, CI, hand over round 0.
- 2026-12-26 00:11 UTC: Round 0 review: size held only by two layout marks. Removed them and simplified carry(); 274 lines. Round 1: steps, push, CI, hand over, one comment that answers every finding.
