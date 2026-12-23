---
title: "How the clerk works"
description: "Why the same checks run in agent hooks, git hooks and CI."
icon: lucide/layers
---

The clerk is a set of deterministic checks that run in three places: inside the agent as it works, before each commit and push, and in CI. This page explains why it is built that way and what that means for how you use it.

## Three layers, one set of checks

The same checks run in each layer. Each catches what the one before it missed.

| Layer           | When it runs                                                           | What it is for                                                             | If it is missing                                                          |
| --------------- | ---------------------------------------------------------------------- | -------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| **Agent hooks** | Before and after each agent action, and when the agent says it is done | Early feedback, so the agent fixes problems while it still has the context | The agent works without guardrails; commits and CI still check everything |
| **Git hooks**   | On each commit, push and commit message                                | A person's last check before work is shared                                | CI still checks everything                                                |
| **CI**          | On every pull request                                                  | Enforcement: nothing merges without passing                                | Nothing enforces the rules                                                |

Agent hooks and git hooks **fail open**: if the clerk is not installed, or has a bug, they say so and let you carry on. A teammate who has not installed the clerk is never locked out. CI is the layer that must not be skipped, so set it up first if you can only do one thing.

The commit hook and CI read what actually changed, so they are the security boundary. The agent hooks read commands before they run, which makes them early feedback rather than a guarantee. [Runtime guards](runtime-guards.md) explains the difference.

A change to a tracked file is read the same way at commit, in CI, by `clerk check --worktree` and when the agent stops: git's own list of changed files, then each file's content as git stores it. For the working folder, the clerk puts that content in a temporary copy of git's index, so your repository does not change. A new file that git does not track yet is read from disk.

## What never bends

A few rules never bend: secrets, forbidden files (such as `.env`), protected paths (the clerk's own config and your CI files) and hook bypasses such as an agent accepting its own finding. Protected paths are refused while an agent works. At commit and in CI a change to one is [named for a person to review](../reference/checks.md#changes-to-what-judges-a-change), whoever made it. Their exceptions are always visible in the change itself, such as a `clerk:allow-secret` comment. A force push to main is not one of these rules: your hosting platform's branch rule refuses it, if you have turned the rule on.

Everything else can be tuned in `.clerk/config.toml`, and a person can accept a wrong finding once, on record, with `clerk accept <id>`. An agent that runs it is refused. [Why exceptions work this way](exceptions.md) explains the reasoning.

## Only what changes

The clerk judges only what a change adds. Existing code never blocks you, so you can add it to a large old codebase on day one. This also means a healthy project-wide number, such as overall coverage, cannot hide an untested new feature.

## Checks are code, not model calls

Every check is a script, so it is fast, gives the same answer every time and costs almost no tokens. Each finding names the file, line, rule and fix in one line, so the agent can act on it without rerunning anything. No gate depends on a model judging its own work. [Design principles](design-principles.md) covers this in more detail.

## Talk to your agent, not the terminal

You don't have to learn the commands. The clerk is built so that people work in plain language and agents run the commands. `AGENTS.md` and the skills teach the agent which commands to run and when, and the hooks enforce the rules whether or not anyone remembers them.

In practice you give short instructions and the agent does the rest:

| You say                    | The agent does                                                                                                                                                                                                   |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| "Pick up issue 88"         | Reads the issue and its comments, starts a task, writes a failing test, fixes it, runs `clerk check --base origin/main` and the evals, follows the self-review skill, and opens a pull request with the evidence |
| "Review PR 99"             | Checks out the branch, reruns the evidence, probes the risky cases, and leaves line-by-line comments. Best done by a second agent session that didn't write the code                                             |
| "Rereview"                 | Checks what changed since its last review, resolves fixed comments, and raises anything new                                                                                                                      |
| "Is PR 99 ready to merge?" | Checks CI is green, the branch merges cleanly, and reports whether it is ready for a human to merge                                                                                                              |
| "Why was that blocked?"    | Runs `clerk explain <rule>` and tells you                                                                                                                                                                        |
| "Release 0.7.2"            | Assembles the changelog, bumps the version and opens the release pull request                                                                                                                                    |

You are accountable for the code, so you decide how much to hand over. A person merges: the accountable human reviews an exact revision and decides it goes in. Agents prepare the evidence, confirm CI is green and the branch merges cleanly, and report when a pull request is ready, but they do not merge. This is enforced by the platform (branch protection rules and who holds merge rights), not by the clerk. A few other decisions also stay with a person: accepting a wrong finding, approving shared-core changes and widening a task's scope. The clerk refuses an agent that runs `clerk accept`, `clerk approve` or `clerk task scope`, or that edits the clerk's config or CI files. This stops an agent doing it in passing, not one that hides what it is, so your approval of the pull request is still the control. [People-only commands](runtime-guards.md#people-only-commands) lists the limits.

## It does not replace your linter

The clerk checks the things linters miss: secrets, test weakening, scope violations and AI-specific mistakes. Run your project's linter and formatter as usual.
