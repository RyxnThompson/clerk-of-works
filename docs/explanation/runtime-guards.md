---
title: "Runtime guards"
description: "What the agent hooks guard, how they read shell commands, and their limits."
icon: lucide/shield-alert
---

Runtime guards run in the agent hooks, while the agent works, not at commit time. The [runtime guardrails table](../reference/checks.md#runtime-guardrails) lists each one.

## Early feedback, not the security boundary

The boundary is the commit hook and CI, which read what actually changed, so secrets and forbidden files are refused there whatever happened while the agent worked. A change to a protected file is not refused there: it is [named for a person to review](../reference/checks.md#changes-to-what-judges-a-change). The runtime guards stop most mistakes and prompt-injected actions before they happen and tell the agent why, which saves a wasted commit.

A shell has endless spellings, and the guards read commands, not running programs, so they are best effort. A gap is fixed when it is common or cheap to close, not chased spelling by spelling.

There is also a gap between check and write. A hook judges a tool call before it runs, so it cannot refuse what changes in between, such as a symlink swapped or a file written by another process. For protected files and git hooks, [the look after each call](#changes-to-protected-files-and-git-hooks) reports it. Any other file is not seen until commit.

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

A program's own file writes, such as a script, a patch read from a file or a build step, do not appear in the command line. Naming a protected file is enough to block, so `python -c "open('AGENTS.md', 'w')"` is caught, but a path built at run time is not refused. Shell variables the hook cannot see, `cd -` and unusual quoting are treated as unknown and allowed.

A protected file changed this way is reported after the call, and named again as `protected-change` at commit and in CI. The end-of-turn check leaves that second name out. Other changes still show up in `git diff`, so the commit hook and CI check them like any other change.

## Changes to protected files and git hooks

Before the first tool call of a session, the clerk notes what is in every protected file, in git's hooks and in `core.hooksPath`. It looks again after each call and when the agent stops, and says what differs from that first look. It reads the disk, not the command and not git, so it does not matter what made the change, or whether git ignores the file, was told to skip it or has already committed it.

- **After a call,** a change is said once, as a block. The call has already run, so this undoes nothing: it makes the agent read the report. It tells the agent not to undo the change and to tell you. A report names up to 50 paths and counts the rest, which are named after the next calls.
- **When the agent stops,** it is held for one more turn and told once more, then it may stop. After three holds in a row it is told without being held.
- **It accuses nobody.** Your own edit, `clerk approve`, `clerk accept`, a branch switch or a merge is reported too. The clerk does not know who or what made a change.
- **A file that changes again** is said again. A file that is put back is not mentioned. A git hook that Clerk installs during the session counts as the new starting point, so removing it is said.
- **What the clerk could not check** is said, never taken for "nothing changed": a file it cannot read, git failing, or its record of the first look lost.

These stay quiet: files inside folders named `node_modules`, `.venv` or `site-packages`, except a protected path that is written out in full, such as `.venv/bin/clerk`; and the git hooks that `clerk init` installs, when it adds its own hook where there was none, or its own lines to a hook of yours. An older Clerk hook that it upgrades is reported. An unlisted tool's folder that holds rules files makes noise.

Setting a project up is quiet too: `.venv/bin/clerk`, installed where there was none before the session, is not reported while all of this holds:

- The file is, letter for letter, what uv or pip writes there, and it can run.
- It starts the Python beside it, in `.venv/bin`.
- That Python, by the name `python` or `python3`, leads to a compiled program outside the project whose own name starts with `python`.
- Neither the file, `.venv/bin` nor `.venv` is a link.

This is asked again at each look, so a later change that breaks one of these is reported. A change that breaks none of them is not, such as deleting the file again or pointing `python` at another compiled `python`. Any other file at that place is reported as before, and so is any change to a file that was there when the session began, a reinstall included.

Some ordinary set-ups are still reported:

- Every one on Windows, where a good `clerk.exe` cannot be told from a bad one.
- One by an installer whose text the clerk does not know, such as a new version of uv or pip.
- One whose file names its Python another way, such as `python3.11`. pip does this in a `.venv` made by `python3.11 -m venv`.
- One in a project whose path has a space, unless uv made it, or one with other letters than plain English ones, if the installer puts that path in the first line.
- One with a copied Python (`venv --copies`), or with PyPy.

It does not see:

- What `.venv/bin/clerk` runs in the end. The clerk looks at the file and at the Python it starts, not at what that Python then loads: Clerk's own code, or code added to `.venv`. It does not check that the program is a genuine Python either. So a script that sets up `.venv` and also changes one of these is not reported. Nor is a set-up over a fake file that was reported earlier in the session: the agent is not told of that fake again when it stops.
- A Python swapped beside a `.venv/bin/clerk` that was there when the session began.
- A change undone before the next look, such as within one call.
- Clerk's hooks being switched off. Emptying `.clerk/bin/hook`, or a setting that stops the agent running hooks, silences the report as well.
- Files outside the repository, and the network. If a protected folder is a link to one, only the files directly in it are compared. The session watches the repository it first looked at, so another one, or another worktree, that the agent moves to is not watched.
- Clerk's own state in `.clerk/local/`, except `approvals.json` and `accepted.json`. Someone who rewrites the record of the first look there hides a change.
- The rest of `.git/`, such as other git settings that run programs. Hooks are the files directly in git's hooks folder, not a script that one of them calls.
- What changed before all of `.clerk/local/` was deleted, when that happened in a call that failed or between two calls, such as by `git clean -fdx`. The next look then counts as the first.
- A look that takes longer than the agent waits for a hook, such as over very many or very slow files. The agent then hears nothing.
- A linked folder in the middle of a pattern with a wildcard before it, such as `docs/x` for `docs/*/rules.md`.
- A commit that differs from the file on disk ([#197](https://github.com/clerk-of-works-org/clerk-of-works/issues/197)). The commit hook and CI check commits.

A file over 10 MB is compared by its size and times, so putting one back is still reported. An agent that sends no session id shares one record for the repository, so changes made between its sessions are reported too.
