# 240: fix: AI-Assisted-By can name the wrong model, because CLERK_MODEL is set per environment, not per session

- 2026-12-20 15:02 UTC: Model for AI-Assisted-By now: session payload > Co-Authored-By in message > CLERK_MODEL; note on disagreement; unsafe names ignored. Docs updated. Next: commit, branch checks, PR. Open: Claude Code sends no model on Pre/PostToolUse; a SessionStart hook would need a human to edit agent hook settings.
- 2026-12-20 15:08 UTC: Committed fix (1e9a567), test-output fixup, changelog fragment. All five pre-PR tasks pass. Real-hook e2e passes 5 scenarios. Waiting on mutate and an independent review, then push and PR. Open: Claude Code sends no model on Pre/PostToolUse; SessionStart wiring needs a human (agent hook settings are protected).
