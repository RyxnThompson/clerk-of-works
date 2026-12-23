---
title: "Work in a team"
description: "Share rules, run parallel agents and see each other's work."
icon: lucide/users
---

Everything in [Work on your own with the clerk](work-solo.md) still applies. A team adds three things: shared rules, awareness of each other's work, and a record of who did what. [Team mode](../explanation/team-mode.md) explains how the team features work underneath.

## Share the rules

Commit everything `clerk init` creates: `AGENTS.md`, `.clerk/config.toml`, `.clerk/bin/hook`, the agent hook settings, the skills and the pipeline. Each person runs `clerk init` once after cloning to install their own git hooks.

Someone who hasn't installed the clerk is not locked out: their hooks say it is missing and let them carry on, and CI still checks their pull requests.

Decide together:

- **Which packs apply**, for example `packs = ["uk-public-sector"]` for accessibility and government standards.
- **Whether warnings fail CI.** `ci_fail_on = "warn"` under `[checks]` makes warnings fail in CI, but only on lines a pull request adds. New projects get this from `clerk init`. Set it to `"block"` if you only want blocking findings to fail CI.
- **What is shared core.** List migrations, schemas and API contracts under `[paths] shared_core`. Agents need a person's `clerk approve <path>` before they change them, and teammates are warned when a branch touches them.
- **Who is accountable.** Commits made with agent help get `AI-Assisted-By` and `Accountable-Human` trailers. If your git identity is shared or a bot, each person sets `CLERK_ACCOUNTABLE` to their own name. When you squash-merge, keep the commit messages in the squash commit's description: a squash that keeps only the title drops these lines from your main branch for good. Reports such as `clerk task summary` read the lines wherever a squash merge leaves them in the message.

## Run several agents at once

Give each task its own branch, folder, ports and database suffix, so agents don't collide:

```sh
clerk task start PAY-12 "Refund flow" --worktree --scope 'src/payments/**'
```

Then `cd` into the folder it prints. `--scope` fences the agent into the files the task needs. Read `.clerk/local/slot.env` in the worktree for the task's port range, database suffix and temp folder.

With three agents already active, `task start --worktree` asks you to finish one first. Use `--force` to override.

## See each other's work

- **Before each push**, the clerk checks your branch against every active branch for real merge conflicts and shared-core changes. It only reports conflicts in files your branch changes, so you are not blamed for other people's.
- **At the start of each agent session**, a short brief tells the agent who else is working nearby and on what.
- **On demand**, `clerk team status --fetch` shows active branches, conflicts and task progress. Add `--json` for machine-readable output. Set `git config fetch.prune true` so merged branches drop out. For a simpler file-level check, use `clerk overlap`.

## Check merges before they land

| You want to                                         | Run                                                                                                                 |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| Check your branch still works once merged with main | `clerk merge-check` (run `git fetch` first to test against the latest main)                                         |
| Check all active branches work once merged together | `clerk team merge-gate`. It is opt-in because it runs other people's code. Use `--pair A B` to test a specific pair |

## Approve a shared-core change

When an agent needs to change a migration, schema or API contract, a person runs:

```sh
clerk approve "db/migrations/**"
```

Run `clerk approve --revoke "db/migrations/**"` afterwards.

## Keep a record

- **Decisions.** `clerk decide "Use Postgres for sessions because..." --task PAY-12` adds to a shared decisions log that only grows. To change a decision, add a new one.
- **AI-assisted commits.** Nothing to do: commits made soon after an agent was active get `AI-Assisted-By` and `Accountable-Human` trailers. Commits made without the clerk's hooks are not labelled.
- **Task summary.** `clerk task summary` (or `clerk task summary PAY-12 --base origin/main`) writes task progress, AI-assisted share, what a person should review and accepted findings as Markdown, for CI or review. The AI-assisted count comes from the `AI-Assisted-By` line the clerk adds to commit messages, and is still read after a squash merge moves it out of the trailer block. Commits made without the clerk's hooks are not counted, and neither is a squash merge that kept only the title. Any line that starts with `AI-Assisted-By:` counts, so a commit that shows one as an example in its message, or uses one as its subject, is counted too.

## Tidy up after merging

```sh
clerk task finish PAY-12
```

This removes the worktree and clears the scope fence. The branch is kept.
