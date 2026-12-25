# 372: Tokens for each phase

- 2026-12-25 12:37 UTC: Built tokens.py, tokens_claude_code.py and tokens.toml; all 11 card tests pass with the marks off. A fresh sub-agent is trying to break it. Next: act on its findings, add in-process tests to tests/test_loop_evidence.py (coverage needs them), merge main, run the evidence steps, push, open the pull request. Start record: issue 372 comment 8066180636.
- 2026-12-25 12:45 UTC: Acted on the sub-agent's findings; 22 planted faults are caught. Next: evidence steps, push, open the pull request.
