# 239: fix: merge-check reports a tool set-up failure as a clash with the base branch

- 2026-12-20 16:57 UTC: Fix done: run_command reruns a failing gate command on the base; same exit code and first error line means warn (set-up/base), else block (clash). PR #252 open. Nothing outstanding.
- 2026-12-20 17:57 UTC: Round 3 done (e4d124e): base-also-red shows both error lines, still block; two tests made Windows-portable (not run on Windows). PR #252 updated and commented. Nothing outstanding.
