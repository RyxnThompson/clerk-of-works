# 240: fix: AI-Assisted-By can name the wrong model, because CLERK_MODEL is set per environment, not per session

- 2026-12-20 15:02 UTC: Model for AI-Assisted-By now: session payload > Co-Authored-By in message > CLERK_MODEL; note on disagreement; unsafe names ignored. Docs updated. Next: commit, branch checks, PR. Open: Claude Code sends no model on Pre/PostToolUse; a SessionStart hook would need a human to edit agent hook settings.
