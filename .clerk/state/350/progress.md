# 350: Documentation links still point at the old address

- 2026-12-23 00:28 UTC: PR #355. lychee-only commit 075d4df shown failing with 404s (job 158140608280, log in scratchpad/links.log). Fix + tests in; main 10df5b6 merged (b285dac), all five gates pass. Next: push, wait CI, fill Evidence and loop block, set head:, wait review. Loop tools in scratchpad/loop-tools; instructions tools/loop/engineer.md. Stay until merged/closed, up to 3h after ready, poll every 8 min; merge main before each head:.
- 2026-12-23 00:47 UTC: Round 0 review: ready (b285dac, main 10df5b6). Watching PR 355 until merged/closed or ~03:45Z 23 Dec. If main moves: merge, rerun all gates and Evidence, head: with round+1. Nit (schemeless old address) left.
- 2026-12-23 01:12 UTC: Round 1: main moved to 4207358 after ready, merged (eabefa8). Following the new tools/loop/engineer.md evidence steps. Then push, CI, compare, head:, keep watching until merged/closed or ~03:45Z.
- 2026-12-23 08:35 UTC: Round 2: main moved to 66a9074, merged on Ryan's ask (not a fix round). Running evidence steps, push, CI, compare, head:, review, then watch until merged/closed.
