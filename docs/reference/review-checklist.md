---
title: "Review checklist"
description: "Checks to run on every change to the clerk, drawn from real mistakes."
icon: lucide/clipboard-check
---

Every item here comes from a mistake that reached a pull request. Agents get the same list as steps in the [self-review skill](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/.agents/skills/self-review/SKILL.md), to run before opening a pull request. [Product principles](../explanation/product-principles.md) explains the principles behind it.

- **Every language.** Test a change in at least two languages other than Python. If a language cannot be covered, the rule's explanation says so and why.
- **Real projects.** Run new or changed checks over real open-source projects and look for false alarms. Passing evals is necessary but not enough.
- **Real events become eval cases.** A false block becomes a clean case. A miss becomes a caught case, or a `known_gap` case until it is caught.
- **Can it fire?** Write the test that reproduces the problem first, and see it fail. Tests have passed while the check could never fire: a NUL check searched JSON, which escapes NUL, and a triple-quote test contained no triple quotes.
- **A team is many machines.** Read remote branches and committed state, not just local worktrees and the slot registry. Test team features with a branch that exists only as `origin/...` (the `TeamRepos` fixture in `tests/helpers.py`).
- **Hook timing.** In Claude Code and Kiro, `Stop` fires at the end of every turn. Claude Code's `SessionEnd` has about 1.5 seconds. `SessionStart` output goes into the agent's context. Never write files from a per-turn hook.
- **Subprocesses.** Every call has a timeout, the timeout is handled, and `check=False` never raises.
- **Trust.** Anything an agent can write that the clerk will run or rely on must be protected.
- **Paths.** Handle names git quotes, spaces and Windows separators; prefer `-z` output.
- **Regexes on untrusted input** must not backtrack exponentially. CodeQL has caught one.
- **Before adding a command,** check whether a hook, the CI summary or the agent's context could carry the information instead.
- **Test against the real tool.** For hooks, installs and team features, unit tests are not enough. Run the real thing: a `git push` through the installed hooks, real pre-commit with the printed config, two clones of a shared remote, the launcher with a minimal `PATH`, and Windows, where `HOME` and `USERPROFILE` can differ. Each of these found a bug that passing unit tests missed.
- **Assert exact output.** Compare whole messages, lists and JSON with `assertEqual`. `assertIn` let "1 files" and git's own messages leaking into a file list pass review.
- **Use public helpers across modules.** If another module needs a function, make it public. Calling `_private` helpers from elsewhere has been flagged in review more than once.
- **Check your own warnings.** Run `clerk check --base origin/main` after committing and fix any warning in code you changed. Warnings left on main return on every run and teach people to ignore the clerk.
- **Claims match the work.** Use `Closes #N` only when every item in the issue is done, and `Refs #N` otherwise. When review changes the behaviour, update the changelog fragment to match. Before calling a test failure pre-existing, check that it also fails on main in CI.
- **Keep everything in step:** update the rule explanation (`clerk explain`), the docs, the changelog fragment and the evals together with the behaviour.
- **Changelog fragments, not CHANGELOG.md.** For user-visible changes, add `changelog.d/<issue>.<type>.md` (one line, starting with `- `). Valid types: `added`, `changed`, `fixed`, `security`. At release time, `python scripts/changelog.py <version> --apply` assembles them.
- **Writing:** UK English, plain words, no em dashes.
