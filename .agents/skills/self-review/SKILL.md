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

### Every number must trace back to the output you paste

A figure in the PR that the pasted output does not support is the most dangerous problem in a review, because Evidence sections look rigorous and people trust them.

- Every number, timing, percentage or table in the PR body must appear in, or be derived from, command output pasted in the same Evidence section.
- Derived figures (averages, percentages, speed-ups) show the arithmetic inline. For example: `3 of 8 mutants caught = 37.5%`, not just `37.5%`.
- If a script produces a table or summary, paste the script's actual output from the documented command, not a retyped or reformatted version.
- If a number cannot be traced, delete it or rerun the command and paste the real output.

### Rerun what you cite

Before opening or updating the PR, rerun every command in the Evidence section on the final commit, using the exact invocation the docs give. Stale output from an earlier commit, or from a command that was run differently from its documented usage, is not evidence.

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
- **`Closes #N`** only when every item in the issue is done; otherwise `Refs #N`, and say what is left.
- **"Behaviour-preserving"** only after comparing output before and after.
- **"Pre-existing failure"** only after checking the same test fails on `main` in CI.
- **Docs** (README, `docs/`, the maintainer guide) match the final behaviour.

### Status words

Use precise language for the state of work:

- **"done"** or **"fixed"** means merged to `main`. Not "PR open", not "awaiting review".
- If the PR is open, say **"PR open"**. If review asked for changes, say **"changes requested"**. If it is waiting for review, say **"awaiting review"**.
- Never claim an issue is resolved by opening a PR. The issue is resolved when the fix is merged.

### Changelog: only if users would notice

Add a `changelog.d/<issue>.<type>.md` fragment (not `CHANGELOG.md` directly) only if someone *using* the clerk would notice the difference. Describe what users get compared with the last release, not what changed between review rounds. Name the commands people run, not internal functions.

**Gets a fragment** (user-visible):

- A new check or rule that `clerk check` reports.
- A bug fix that changes what `clerk check` outputs or exits with.
- A new CLI flag or changed command behaviour.
- A performance change big enough that users would feel it (e.g. `clerk check` finishes noticeably faster).

**No fragment** (internal-only):

- Test additions, fixes or refactors (`tests/`).
- Eval suite changes (`evals/`).
- Contributor scripts, CI config or build changes (`scripts/`, `.github/`).
- Documentation or README edits (`docs/`, `*.md` outside `changelog.d/`).
- Internal refactors that do not change any command's output, timing or exit code.
- Performance tweaks users will not feel.

When in doubt, leave it out. A reviewer can always ask you to add one.

## 5. Get a second pair of eyes

If your tools allow it, ask a fresh sub-agent that has not seen your work to review the diff against this skill and the review checklist in `docs/maintainer-guide.md`. A reviewer who didn't write the code sees more.

Then fill in the PR template's Evidence section with the commands you ran and what they printed.
