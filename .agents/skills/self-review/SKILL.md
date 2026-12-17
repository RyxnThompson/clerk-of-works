---
name: self-review
description: Review your own change as a hostile reviewer before opening or updating a pull request on the clerk. Use before every PR, and after addressing review comments.
---

# Self-review before a pull request

Reviews of this repository keep finding the same kinds of problem. Each item below has reached a pull request at least once. Your job is to find them before a reviewer does.

## 1. Prove it, don't claim it

For each thing the change does, run the real scenario and keep the output for the PR's Evidence section. Unit tests are necessary but not enough.

- **Hooks:** run the generated hook the way git or the agent does, through `.clerk/bin/hook`, not by calling Python directly.
- **Git and teams:** use two clones of a shared remote (`TeamRepos`), a real `git push`, and branches that exist only as `origin/...`.
- **Installs and PATH:** run the launcher with a minimal `PATH` (`env -i HOME=$HOME PATH=/usr/bin:/bin sh .clerk/bin/hook ...`).
- **Third-party tools:** use the real one (pre-commit, prek), not a description of it.
- **Processes:** press Ctrl+C mid-run and hit the timeout. Check no child is left running (`ps`), and that nothing waits forever.

## 2. Try to break it

Write down the five most likely ways the change fails in real use, then test each. Start with these, which have all happened:

- **Windows:** `Path.home()` ignores `HOME`; the path separator is `;` not `:`; symlinks need Developer Mode; `clerk.exe` not `clerk`.
- **Other people's work:** pulled or merged commits, branches deleted on the remote but not pruned, squash-merged branches, and agent sessions that share one git identity (in this repo every agent commit is `Claude <noreply@anthropic.com>`).
- **Timing:** `Stop` fires at the end of every turn, not once per session. A reminder that fires on the first turn and never again is wrong.
- **Text that looks like a command:** a commit message, `echo` or `grep` that mentions `clerk` is not running it. Parse commands with `shell.commands()`.
- **Stale inputs:** coverage reports and refs that predate the change. Missing data means "unknown", not "no".
- **User-visible output:** compare `clerk --help`, messages and JSON before and after. A refactor must not change them.

## 3. Check the code

- Run `clerk check --base origin/main` after committing. Fix every warning in code you changed. Don't trade one warning for another (splitting a function so the new one takes seven parameters).
- Reuse shared helpers (`shell.commands()`, `git.run_with_code()`, `team_view()`). Make a function public rather than calling another module's `_private` one.
- Tests assert exact output (`assertEqual` on whole messages, lists and JSON), and each new test fails without the fix. Check that by reverting the fix.
- New behaviour has an eval case (one it catches and one clean case it stays quiet on), and `python -m evals` passes.

## 4. Check the claims

- **Issue thread:** re-read the full issue (description, comments, linked issues) before starting work. The approach may already be settled there, and the PR must reflect the problem as stated.
- **Changelog:** add `changelog.d/<issue>.<type>.md` (not `CHANGELOG.md` directly). Describe what users get compared with the last release, not what changed between review rounds. Name the commands people run, not internal functions.
- **`Closes #N`** only when every item in the issue is done; otherwise `Refs #N`, and say what is left.
- **"Behaviour-preserving"** only after comparing output before and after.
- **"Pre-existing failure"** only after checking the same test fails on `main` in CI.
- **Docs** (README, `docs/`, the maintainer guide) match the final behaviour.

## 5. Get a second pair of eyes

If your tools allow it, ask a fresh sub-agent that has not seen your work to review the diff against this skill and the review checklist in `docs/maintainer-guide.md`. A reviewer who didn't write the code sees more.

Then fill in the PR template's Evidence section with the commands you ran and what they printed.
