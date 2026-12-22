# 312: feat: standing instructions, a wait command and a model check for engineer and reviewer loops

- 2026-12-22 10:49 UTC: Guard rule and config key written in tools/loop_guard. Next: tools/loop/wait.py, its tests, engineer.md, reviewer.md, README notes, dry runs, PR. Decision: review and head answers only from agent_authors, stops from trusted_authors, as the pasted shell did.
- 2026-12-22 10:53 UTC: wait.py, both standing files, guard rule, README and tests written; 150 loop tests pass. Next: commit, gates, real runs, dry-run guard on #310 #311 #313 #315, PR, then the loop. Staying in this session, as the brief requires.
- 2026-12-22 10:57 UTC: Split printing into tools/loop/cli.py (repo convention). Next: gates, real runs, guard dry-run, PR.
- 2026-12-22 12:21 UTC: Round 0, brief 7950375836, engineer session_012S1x4Y7ZxxkH4HudzCR1gz (claude-sonnet-5-6). Code+tests done (rules.py _MODEL, wait.py failed-read rule, README). Standing files edited, trimming to <= main+80 words (1606/1438). Then commit, gates, self-review, push, PR 'Closes #312', loop per tools/loop/engineer.md on main; loop tools unpacked in scratchpad/loop-tools; since=2026-12-22T12:12:33Z.
