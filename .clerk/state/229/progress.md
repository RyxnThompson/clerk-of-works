# 229: feat: a pre-push step that runs what CI will run, including the coverage gate

- 2026-12-20 13:23 UTC: ci step implemented (ci_step.py, cli pre-push), tests in tests/test_ci_step.py, push eval kind + 2 cases. Next: template default, docs, changelog, full checks, PR. Two false hook-bypass blocks so far (text mentioning the acceptance command).
- 2026-12-20 13:29 UTC: Done: ci step, tests, evals, docs, real push e2e verified. Remaining: amend, full checks, self-review, push, PR. False blocks so far: 4 hook-bypass, all on text naming the acceptance command or the hook-skip flag.
- 2026-12-20 13:39 UTC: PR 237 open. Left out: item 3 (waits on 215) and counting push blocks in Clerk-Caught. Ryan to decide on adding ci to this repo's pre_push.
- 2026-12-20 15:01 UTC: Final round done locally (c907abb): empty-stdin fallback, fail-closed clean copy, rebased on main with sha threaded to _trailers. Not pushed: merge-check fails on the hook's old uv, and the rebase needs a force push; waiting on Ryan.
