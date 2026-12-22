---
title: "Runtime guards"
description: "What the agent hooks guard, how they read shell commands, and their limits."
icon: lucide/shield-alert
---

Runtime guards run in the agent hooks, while the agent works, not at commit time. The [runtime guardrails table](../reference/checks.md#runtime-guardrails) lists each one.

## Early feedback, not the security boundary

The boundary is the commit hook and CI, which read what actually changed, so red lines hold there whatever happened while the agent worked. The runtime guards stop most mistakes and prompt-injected actions before they happen and tell the agent why, which saves a wasted commit.

A shell has endless spellings, and the guards read commands, not running programs, so they are best effort. A gap is fixed when it is common or cheap to close, not chased spelling by spelling.

There is also a gap between check and write. A hook judges a tool call before it runs, so anything that changes in between, such as a symlink swapped or a file written by another process, is not seen until commit.

## What is guarded

Only tools that change files are guarded: reading is never blocked, wherever the file is. Every hook takes the project root to be the top of the git repository holding the agent's current folder, so a `cd` into a subfolder, into `.git`, or into a folder with its own `.clerk/config.toml` changes nothing.

## Reading shell commands

Shell commands go through a small reader (`shell.py`), not a full shell. It splits a command line into simple commands, sees past `sudo`, `env`, `VAR=value` and `sh -c "..."`, follows `cd`, and finds what each command writes: redirects, `tee`, `cp`, `mv`, `rm`, `sed -i`, `git rm`, `find -delete` and others. The scope fence applies to those targets as it does to edit tools.

Protected files are stricter, because a reader can never know every program. Any command that is not on a short read-only list (`cat`, `grep`, `git diff` and the like) and names a protected file is blocked, whether the name is a word, part of a quoted word or matched by a wildcard. Removing, moving or copying over a folder counts as touching every protected file inside it.

Text fed to a shell, through `| sh`, `eval`, `<<<` or a heredoc, is treated as code, so every word in it is checked. Patches passed to `apply_patch` or `git apply` are read for the files they change.

## The guards

- **Install check.** Before `pip`, `uv`, `poetry`, `pdm`, `pipenv`, `npm`, `yarn`, `pnpm`, `bun` or `cargo` installs a package, or `npx`, `uvx`, `pipx run`, `pnpm dlx` and similar download one to run it, the clerk asks the public registry whether it exists and how old it is, using the same rules as `clerk deps`. An invented or days-old package name is blocked before anything runs (Spracklen et al. 2025 found 5.2% of packages suggested by commercial models, and 21.7% by open models, did not exist). Offline, it allows the install after a short wait. A tool already in `node_modules/.bin` is not looked up.
- **Untrusted content notice.** The first time a session fetches a web page, searches or calls an MCP tool, the agent is reminded that the content is data, not instructions (OWASP LLM01, prompt injection).
- **Secrets in the environment.** Once per session, the agent is told which environment variables look like credentials, by name only, and asked not to print or send them.
- **Retry budget.** Each failed run of the same test command counts. At `[loops] retry_budget` (5) the agent is told to stop and summarise; at twice the budget, re-running it is blocked (`retry-budget`). A pass resets the count.
- **Loop detection.** The same tool call repeated 3 times in the last 20 is blocked once, with advice to change approach, then the count resets.
- **Context budget.** At 50%, 70% and 85% of the context window, the agent gets one message per level.
- **Scope fence.** See [below](#scope-fence).
- **People-only commands.** An agent that runs `clerk accept` (with an id), `clerk approve` (with a path), `clerk uninstall`, `clerk task scope` or `clerk task start --scope` is refused. So is one that types a `Clerk-Accepted` line in a `git commit` or `git merge` command. [People-only commands](#people-only-commands) says how, and what this does not stop.
- **Force pushes are not matched.** A command that force-pushes, even to `main`, is not blocked before it runs. Reading how a command is typed cannot be made complete. The control is your hosting platform's branch rule, which refuses a force push whoever sends it: on GitHub, a ruleset or branch protection on `main` that blocks force pushes and deletion. Turn it on. The rule protects only the branches it lists: `--mirror`, `--all` and pushes to other remotes, such as a fork, are outside it. Once [#194](https://github.com/clerk-of-works-org/clerk-of-works/issues/194) lands, `clerk doctor` will show whether it is on.
- **Skipped or redirected git hooks are not matched.** A command that skips hooks (`git commit --no-verify` or `-n`) or points git at another hooks folder (`core.hooksPath`) is not blocked before it runs. Reading how a command is typed cannot be made complete, and it blocked ordinary commands that only mentioned the flag. The commit is reported afterwards instead: it has no `Clerk-Checked` line, so `clerk check --base` lists it as [`unchecked-commit`](../reference/checks.md). That report is off by default: turn it on with `[provenance] require_checked`. Set to `"block"`, or to `"warn"` where CI fails on warnings, the `ci` pre-push step and CI refuse the branch. While hooks are redirected the pre-push step does not run either, so only CI sees it. The line is a signal, not proof: it can be typed.
- **Stop guard.** When the agent tries to stop while blocking checks fail on its uncommitted work or this session's commits, it is refused, up to 3 times, then told to report what is outstanding. What git could not read counts as failing (`not-checked`), so the agent hears what was not checked instead of a pass. A commit it has undone is not judged. [The stop hook and session commits](team-mode.md#the-stop-hook-and-session-commits) has the detail.

## Scope fence

The scope fence has two rules. It always blocks agent writes outside the repository (the system temp folders are allowed). When a task has a declared scope (`clerk task start --scope "src/pay/**"`), it also blocks writes inside the repository but outside that scope.

**Allowed:**

- Files matching the task's scope globs
- `.clerk/state/**` and `.clerk/local/**` (task state files)
- The system temp directory and `/tmp` / `/var/tmp`
- Git-ignored files within the repository, such as `dist/`, because they are not changes
- When no task scope is set, any file inside the repository

**Blocked:**

- Files outside the repository (unless in the system temp folder), always
- Files inside the repository but outside the declared scope, when a scope is set

The scope fence is enforced at the agent hook layer, not at the git level. The commit hook and CI do not check it, because they judge the change itself, not where it was written from.

Only people can change the fence. A person runs `clerk task scope <id> <paths...>` with the **full** new list, for example `clerk task scope PAY-12 "src/pay/**" "tests/pay/**"`. With no paths, the task may change anything in the project. Agents are refused `clerk task scope`, `clerk task start --scope`, starting another task while one is fenced, and edits to the file that stores the scope. [People-only commands](#people-only-commands) gives the limits of this. `.clerk/config.toml` is itself protected, so an agent cannot widen the fence by editing the config.

## People-only commands

Two guards refuse these commands. Neither searches text, so a file, a note or a commit message may mention them.

- **The command itself.** `clerk` refuses in a shell that an agent's tool started, before it does anything, with exit code 2. It knows such a shell by a variable the tool sets there: `CLAUDE_CODE_CHILD_SESSION`, `CURSOR_AGENT`, `GEMINI_CLI`, `CODEX_THREAD_ID`, `CODEX_SANDBOX`, `COPILOT_CLI`, `COPILOT_AGENT_SESSION_ID`, `VSCODE_AGENT` or, for Kiro, `AGENT_CONTEXT_OUT`. The message names the one it saw. Your own terminal has none of them, so you can run everything there while an agent works in the same folder.
- **The agent hook.** It blocks the same commands before they run, for tools that set no variable, such as Claude Code before 2.1.172. It reads which program each command runs, and sees past `uv run`, `uvx`, `poetry run`, `mise exec --` and `python -m`. It also blocks a `git commit` or `git merge` whose `-m`, `--message` or `--trailer` holds a line starting `Clerk-Accepted:`, or whose `-c trailer.<name>.key` names it.

This stops an agent doing it in passing. It does not stop these:

- An acceptance line that git reads from a file or an editor (`git commit -F`), or that a script, a git alias or a tool such as `gh` writes. Nothing stops one before the commit.
- An acceptance line in a `git commit` command the hook cannot read in full, because another part of it is worked out as it runs, such as `git -C $(...) commit`.
- An agent that clears the variable, or has none, and runs `clerk` in a way the hook does not see: from a script, through `xargs` or another runner, or with `$(...)` in the command.

The control is a person's approval of the pull request on your hosting platform. CI lists every accepted finding there and says that the clerk cannot tell who wrote the acceptance. Turn on required reviews, and do not let an agent's account approve.

If `clerk` refuses you, your terminal was started by an agent's tool. Open a new one.

## What the runtime guards cannot see

A program's own file writes, such as a script, a patch read from a file or a build step, do not appear in the command line. Naming a protected file is enough to block, so `python -c "open('AGENTS.md', 'w')"` is caught, but a path built at run time is not. Shell variables the hook cannot see, `cd -` and unusual quoting are treated as unknown and allowed.

Those changes still show up in `git diff`, so the commit hook and CI check them like any other change. Protected files changed this way are visible in review.
