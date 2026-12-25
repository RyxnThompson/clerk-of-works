---
title: "Commands"
description: "Every clerk command and its options."
icon: lucide/terminal
---

Every command takes `-C ROOT` to run in another project folder. `clerk --version` prints the version and `clerk <command> --help` lists a command's options.

Commands marked **people only** are refused in a shell an agent's tool started, with exit code 2, and blocked by the agent hook. Run them from your own terminal. [People-only commands](../explanation/runtime-guards.md#people-only-commands) says what this does not stop.

## Setup

| Command                                   | What it does                                                                                                                                       |
| ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `clerk init`                              | Sets up this repository, from any folder in it: hooks, `AGENTS.md` and `.clerk/config.toml`. Never writes outside it, and is safe to re-run        |
| `clerk init --agents claude,kiro,copilot` | Sets up only the named agents (default: detect)                                                                                                    |
| `clerk init --ci github`                  | Also adds a pipeline: `github`, `gitlab` or `azure`. The GitLab and Azure templates have not yet been run on those platforms by this project       |
| `clerk init --pack uk-public-sector`      | Adds a standards pack. Repeatable                                                                                                                  |
| `clerk init --dry-run`                    | Shows what would change and changes nothing                                                                                                        |
| `clerk init --init-git`                   | Creates a git repository first if needed                                                                                                           |
| `clerk doctor`                            | Shows what is set up, what is missing and whether git's hooks reach the clerk, and checks for a new release                                        |
| `clerk uninstall`                         | **People only.** Removes the hooks and generated files inside the repository. Keeps `AGENTS.md`, config and task state                             |

## Checking changes

| Command                                          | What it does                                                                                 |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| `clerk check`                                    | Checks staged changes (the default, as the commit hook does)                                 |
| `clerk check --worktree`                         | Checks everything not yet committed                                                          |
| `clerk check --base origin/main`                 | Checks every change since a ref, as CI does                                                  |
| `clerk check --all`                              | Audits every file in the repository. Large audits are summarised by rule                     |
| `--format text\|json\|sarif\|codequality\|junit` | Output format for `clerk check`. See [Show findings in CI](../how-to/show-findings-in-ci.md) |
| `--strict`                                       | Warnings fail too, the same as `[checks] fail_on = "warn"`                                   |
| `--full`                                         | Lists every finding, even in big audits                                                      |
| `--verbose`                                      | Shows which checks ran and which were skipped                                                |
| `clerk explain [rule]`                           | Explains a rule: what it catches, why, and how to fix it. With no rule, lists every rule     |

## Deeper checks

These take `--base REF` (default: `[team] base`) to compare with a branch. `coverage`, `deps` and `scan` also take `--worktree` for uncommitted changes only.

| Command          | What it does                                                                                                                                                                                                                  |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `clerk coverage` | Reads the coverage report your tests wrote (Cobertura, JaCoCo or LCOV) and judges only the lines you changed. `--report PATH` names the report                                                                                |
| `clerk caught`   | Counts what the clerk caught before CI, by layer, rule and severity, as markdown for a pull request. `--since REF` leaves out lines logged before this branch left REF (the merge base). Counts only: no paths, lines or text |
| `clerk mutate`   | Makes up to 10 small deliberate bugs in your committed changes, in a throwaway copy, and lists any your tests miss. `--max N` changes the limit                                                                               |
| `clerk deps`     | Looks up each new dependency on PyPI, npm, crates.io, the Go proxy or the Terraform Registry, and flags names that do not exist or are brand new                                                                              |
| `clerk scan`     | Runs Semgrep on the files you changed and reports the injection, unsafe deserialisation, weak cryptography and similar flaws that the change caused, and each changed file that could hold code and was not read. `--all` audits it all. Needs `pip install semgrep`. In CI, a scan that did not run or finish fails, and so do warnings where `ci_fail_on = "warn"` |

## Judging a build

`clerk judge --approved COMMIT --tests FILE` runs the approved copy of a test file on a build, out of the build's reach. It answers `passes:` (exit code 0), `refused:` (3: a test failed, or the build changed the test file) or `could not judge:` (6: neither a pass nor a failed build, and the line says why). Any other exit code is no answer. Nothing requires this command yet. Run an installed clerk from main, in a full clone that no build could write to: a program that can change the git folder can move the base. `--approved` is the id of the commit in which you approved the tests, and `--build` that of the build (default: `HEAD`): 7 characters or more, never the name of a branch or tag. `--base` must hold the approved commit (default: `origin/main`, always the remote's branch; give any other ref by its full name, such as `refs/heads/main`). `--limit SECONDS` is for the whole run (default: 900). If the command is killed, no program of the build is left running. To write and judge such tests, see [Judge a build by its approved tests](../how-to/judge-a-build.md).

- **What it needs.** Linux, and tests written with `unittest` in `tests/` or `test/`, which import only Python's own modules and that folder, and start the build with `subprocess`. To start a program of the tests' own files, use `python -I`: without it a build can replace the modules that program imports, and the answer is `could not judge:`. Some Linux machines, GitHub's among them, isolate programs only with `sudo`. There, `--allow-sudo` lets `sudo` set the isolation up, without a password and for that alone: no test and no program of the build runs with its rights. Without the option `sudo` is never used.
- **What a pass does not show.** That no build can cheat. Judge only on a machine you can throw away, never where your own files are: a build can swap a link while a test opens it, and the test then reads or writes your file. A build still passes if it knows the tests' own data and answers only that, or forges what its test's temporary folder holds. Every pass lists these and the other ways that are left, under `Not shown:`. A test that passed before the build shows nothing. Whether a program can break out through a fault in Linux itself was not tried. So try cases of your own.

## Exceptions and approvals

| Command                                 | What it does                                                                                                                                           |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `clerk accept <id> --reason "why"`      | **People only.** Lets the next commit past one wrong finding of `clerk check`, or one file that `clerk scan` could not read, recorded as a `Clerk-Accepted` trailer. Not for red lines. With no id, lists acceptances |
| `clerk approve <path-or-glob>`          | **People only.** Lets agents edit a shared-core file in this worktree. With no path, lists approvals                                                   |
| `clerk approve --revoke <path-or-glob>` | **People only.** Removes the approval                                                                                                                  |

`clerk accept` also refuses `protected-change`, `policy-change` and `unchecked-commit`: an acceptance of these is [only a claim](../explanation/exceptions.md#a-claim-changes-nothing).

## Tasks

| Command                                       | What it does                                                                                                              |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `clerk task start <id> "<title>"`             | Starts a task so the next session can pick up. Agents cannot while a task is fenced                                       |
| `--worktree`                                  | Gives the task its own branch (`task/<id>`), folder and slot (team mode)                                                  |
| `--from BASE`                                 | Branch to start from (default: `HEAD`)                                                                                    |
| `--scope "<glob>"`                            | Fences the agent into these paths. **People only.** Repeatable                                                            |
| `--force`                                     | Ignores the active agent limit                                                                                            |
| `clerk task scope <id> [globs...]`            | **People only.** Replaces a task's allowed paths with the full new list. No globs removes the fence                       |
| `clerk task log <id> "<note>"`                | Adds a progress note                                                                                                      |
| `clerk task feature <id> add "<description>"` | Adds a feature to the task's definition of done                                                                           |
| `clerk task feature <id> done\|undo <n>`      | Marks feature `n` done, or not done                                                                                       |
| `clerk task feature <id> list`                | Lists the task's features                                                                                                 |
| `clerk task status`                           | Lists tasks                                                                                                               |
| `clerk task summary [id] [--base REF]`        | Writes a Markdown summary of task progress, AI-assisted share, notices and accepted findings, for CI or review            |
| `clerk task finish <id>`                      | Removes the task's worktree, if any, and clears its scope. The branch is kept. `--force` works even with uncommitted work |

## Team

| Command                               | What it does                                                                                                                                                              |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `clerk team status`                   | Shows active branches, merge conflicts, shared-core changes and task progress. `--fetch` fetches and prunes from the remote first; `--json` gives machine-readable output |
| `clerk team merge-gate`               | Merges all active branches together in a throwaway copy and runs the gate commands. Opt-in, because it runs other people's code. `--pair A B` tests one pair              |
| `clerk merge-check`                   | Merges this branch onto the latest base in a throwaway copy and runs the gate commands. `--base` names the base                                                           |
| `clerk overlap`                       | Warns if other unmerged branches change the same files. A simpler, file-level check than `team status`                                                                    |
| `clerk decide "<text>" [--task <id>]` | Adds a line to the append-only team decisions log, `.clerk/decisions.md`                                                                                                  |

## Used by hooks

You don't run these yourself. The hooks `clerk init` installs call them.

| Command                                  | Called by                                                                                                                                                                                                                     |
| ---------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `clerk hook <event> --agent <name>`      | Agent hooks, with the event as JSON on stdin                                                                                                                                                                                  |
| `clerk pre-push`                         | The git pre-push hook                                                                                                                                                                                                         |
| `clerk trailers <message-file> [source]` | The git prepare-commit-msg hook, to add `AI-Assisted-By`, `Accountable-Human`, `Clerk-Accepted` and `Clerk-Caught` trailers, and the commit-msg hook (source `commit-msg`), to check `Clerk-Caught` once the message is final |

## Exit codes

`clerk check` exits non-zero when a finding at or above the `fail_on` level is found (see [What fails a check](configuration.md#what-fails-a-check)). Agent hooks block a tool call with exit code 2 and the reason on stderr, except for GitHub Copilot, which receives JSON on stdout.
