---
title: "Set up a project"
description: "Add the clerk to a new or existing project, audit it, and remove it."
icon: lucide/folder-plus
---

`clerk init` detects which agents you use, fills in your test and lint commands from `package.json`, `pyproject.toml`, `go.mod` or a Makefile, and never overwrites your files.

## Start a new project

```sh
mkdir my-service && cd my-service
clerk init --init-git
```

`--init-git` creates a git repository first, so every change an agent makes can be undone. Then:

1. Open `AGENTS.md` and fill in how to run tests and lint, if the clerk could not work it out.
2. Commit: `git add -A && git commit -m "Add Clerk of Works"`.
3. Start your agent and ask it to build something. The clerk steps in only when something is wrong.

## Add it to an existing project

```sh
cd existing-project
clerk init --dry-run      # see exactly what would change
clerk init
```

What happens to things you already have:

| You already have                    | What the clerk does                                                                                                                                                                    |
| ----------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `AGENTS.md` or `CLAUDE.md`          | Keeps your content and adds a short, clearly marked section at the end                                                                                                                 |
| `.claude/settings.json`             | Keeps your settings and adds its hooks alongside yours                                                                                                                                 |
| Git hooks of your own               | Adds a short block at the top of each hook it uses. See [Your own git hooks](#your-own-git-hooks)                                                                                      |
| Husky                               | Adds the same block at the top of the files in `.husky/`                                                                                                                               |
| The pre-commit framework            | Leaves your config alone and tells you the one entry to add                                                                                                                            |
| CI (GitHub, GitLab, Azure, Jenkins) | Leaves it alone. Use `--ci github`, `--ci gitlab` or `--ci azure` for a ready-made pipeline. If you already have one, the clerk writes a separate file and tells you how to include it |

Your existing code will not block you. Checks look only at what you change, so years of history do not suddenly fail.

### Your own git hooks

- The clerk's block goes straight after the `#!` line, so an early `exit` or `exec` in your hook cannot skip it. If the clerk refuses the commit or push, your commands do not run.
- A `pre-push` hook still gets everything git sends it on standard input, and every hook still gets its arguments.
- Your `prepare-commit-msg` and `commit-msg` hooks run after the clerk's, so they can still change the message, including the lines the clerk added.
- The clerk leaves a hook unchanged, and says what to do, when the hook is not a shell script, is not executable (git ignores it) or is one file serving several hooks.

### Where it writes

`clerk init` writes only inside the repository. In a subfolder, it sets up the repository's top folder. It writes nothing at all, says why and exits 2 when:

- **Git's hooks folder is outside the repository**, usually because `core.hooksPath` is set for the whole machine. It prints the command that gives this repository its own hooks folder. That also stops the machine-wide hooks running in this repository, so the clerk never runs it for you.
- **A file it would write is a link to somewhere outside the repository.** Links that stay inside work, such as `AGENTS.md` linked to `CLAUDE.md`.

## Audit the whole codebase once

```sh
clerk check --all
```

Large audits are summarised by rule. Add `--full` to see every finding.

## Add the pipeline

```sh
clerk init --ci github   # or gitlab, or azure
```

The GitLab and Azure templates have not yet been run on those platforms by this project. Their tests run each check script under the platform's shell, but check the result of your first run. See [Show findings in CI](show-findings-in-ci.md) for what each platform displays.

## Apply UK public sector standards

```sh
clerk init --pack uk-public-sector
```

On an existing project, also add `packs = ["uk-public-sector"]` at the top of `.clerk/config.toml`, before any `[section]`.

## Make warnings fail

When your team is used to the clerk, run `clerk check --strict` for one run, or set `fail_on = "warn"` under `[checks]` in `.clerk/config.toml` to make warnings block everywhere. See [What fails a check](../reference/configuration.md#what-fails-a-check).

## Remove it

```sh
clerk uninstall
```

This removes the hooks and generated files. It keeps `AGENTS.md`, `.clerk/config.toml` and task notes, because those may hold your own content. Delete them yourself if you want.

Your own git hooks go back to how they were. Anything outside the repository, such as a machine-wide hook or the target of a link, is left alone and listed.
