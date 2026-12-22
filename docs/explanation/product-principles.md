---
title: "Product principles"
description: "What the clerk is for, the principles that settle arguments, and past decisions."
icon: lucide/target
---

Context for anyone changing Clerk of Works, people and AI agents alike: what the product is for, the principles that settle design arguments, and decisions already made and why. The [review checklist](../reference/review-checklist.md) turns these into steps, the [code map](../reference/code-map.md) shows where things live, [Design principles](design-principles.md) gives the reasoning behind each mechanism, and [Evidence](evidence.md) the sources behind each default.

## The product

Clerk of Works is a set of deterministic guardrails for AI-assisted software delivery, aimed at public sector teams and locked-down environments. The same checks run in three places: inside the agent as it works (hooks), before each commit and push (git hooks), and in CI. It complements [ArcKit](https://github.com/tractorjuice/arc-kit), which governs architecture; the clerk governs the code written to it.

## What makes it different: protect these

1. **It works in the background.** Most people never type a clerk command. New capability should reach people through a hook, CI output or the agent's context before it becomes a new command.
2. **Agent-agnostic.** One core with thin adapters for Claude Code, GitHub Copilot and Kiro. Git hooks and CI cover every other agent, so a missing adapter never leaves a gap.
3. **Deterministic.** Checks are code, not model calls. Every finding gives a file, line, rule and fix, and costs the agent one line of context.
4. **Offline, standard library only.** The core has no runtime dependencies, so it installs and runs on locked-down networks. Network calls (registry lookups, the update check) are optional, time-limited, and give up quietly.
5. **Language agnostic.** Quality checks work the same in C, C++, C#, Dart, Go, Java, JavaScript, Kotlin, PHP, Python, Ruby, Rust, Scala, Swift and TypeScript, plus Terraform.
6. **The merge gate runs tests on the merged result.** That catches semantic conflicts, where a clean textual merge still breaks the build.

**Not a differentiator:** detecting overlapping changes across branches. Other tools (Clash, Grove, git-parsec, Mergelock) already do that. Don't build or market features on the claim that nobody else does it.

## Principles that settle arguments

- **The commit hook and CI are the security boundary.** The runtime agent guards are early feedback and best effort. A shell has endless spellings, so close a runtime gap when it is common or cheap, not spelling by spelling. Never describe the runtime guards as the boundary.
- **Red lines always block.** These are secrets, forbidden files, protected paths and hook bypasses. Their exceptions must be visible in the change itself (a `clerk:allow-secret` comment, or `secrets_allow` and `forbidden_allow` in the protected config), never a commit trailer. CI cannot tell who wrote a trailer.
- **Right when it fires.** Keep checks narrow, start new rules as warnings, and treat false alarms as bugs. Noise teaches people to ignore everything.
- **Judge only what a change adds.** Existing code never blocks new work.
- **The clerk's own errors must be handled, not raised.** Hooks fail open when the clerk crashes, so an unhandled exception is a silent bypass.
- **People stay in charge.** Accepting a finding, approving a shared file and widening a task's scope are for a person, and `clerk` refuses them in an agent's shell. That stops an agent doing it in passing. The control is a person's approval on the platform.
- **Weight discipline.** Build features when real use asks for them. Prefer improving an existing check or output over adding a command, setting or concept, and reuse existing configuration (for example `[paths] shared_core`) rather than adding a parallel one.
- **Out of scope:** servers, daemons, messaging between sessions, model-based checks or coordination, file locking, and automatic conflict resolution.

## Decisions and why

| Decision                                                                                                   | Why                                                                                                                                                    |
| ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Red lines cannot be accepted by `clerk accept` or a trailer                                                | An agent could get git to write the trailer for it (`-c trailer.<x>.key=...`), and CI cannot tell who wrote it                                         |
| Protected files are default-deny in shell commands                                                         | No reader can know every program. Anything not on a short read-only list that names a protected file is blocked                                        |
| The project root is the git top level                                                                      | A working folder inside `.git`, or a nested `.clerk/config.toml`, used to move the root and swap in other rules                                        |
| `swallowed-error` flags only catches that take every error, in every language                              | An empty catch of one expected error is usually deliberate, especially in tests. On one real project this cut 84 findings to the one real one          |
| A Terraform git module pinned with `?ref=` is not flagged as a non-registry source                         | It is the normal way to share internal modules without a private registry, and pinning is what the rule asks for                                       |
| Infrastructure code is exempt from `untested-change` by default                                            | Most teams do not test it yet. A project opts in with `tests_optional = ["!**/*.tf"]` under `[paths]`                                                  |
| Path lists in a project's config add to the defaults; `"!pattern"` removes one, except from red-line lists | Setting one path must never silently drop the built-in ones, and red lines can only grow. Removal happens when settings merge, not in the path matcher |
| New projects get `ci_fail_on = "warn"`                                                                     | Pull requests stay warning-free for the lines they add, while local commits stay gentle                                                                |
| Pipeline templates carry the detected lint command; `clerk doctor` warns when no pipeline lints            | The clerk cannot install every toolchain, and it does not replace linters or type checkers                                                             |
| A git timeout is a `GitError`, or empty output with `check=False`                                          | Callers already handle `GitError`, and `check=False` promises not to raise                                                                             |
| `git merge-tree` over file-level overlap for conflict detection                                            | Merge-tree finds real merge conflicts, not just shared filenames. File overlap is still available as a fallback on Git < 2.38                          |
| Committed scope in `.clerk/state/<id>/scope.json` alongside the local copy                                 | Other branches need to read the scope for overlap comparison. The local copy stays for the runtime scope fence                                         |
| Team findings (`conflict`, `shared-core-change`) warn, never block                                         | A finding about someone else's branch cannot be fixed by the pusher. Blocking would stop work over a problem the pusher did not cause                  |
| Hooks and the brief use cached refs only, never fetch                                                      | Fetching is a network call with unpredictable latency. Hooks have a time budget. `clerk team status --fetch` fetches on demand                         |
| The hook launcher falls back to `.venv`'s `clerk`, and those paths are protected                           | Otherwise an agent could plant a fake `clerk` there and switch every hook off                                                                          |
| Releases publish to PyPI by trusted publishing                                                             | No password or token is stored anywhere. The version must match the tag                                                                                |
| `.clerk/state/` is committed in user projects                                                              | Task state on pushed branches is how work is handed between sessions and machines. This repository commits its own too (#226)                          |
| Delivery is in small commits with tests in the same change                                                 | `untested-change` and the change-size rules apply to the clerk too                                                                                     |
