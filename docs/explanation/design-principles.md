---
title: "Design principles"
description: "The principles and decisions the clerk's code implements."
icon: lucide/compass
---

This page records the decisions the code implements. [Architecture](architecture.md) shows how the parts fit together, and [Evidence](evidence.md) the research behind the defaults. The more detailed design of each area is in [How the checks work](how-the-checks-work.md), [Runtime guards](runtime-guards.md), [Team mode](team-mode.md) and [Why exceptions work this way](exceptions.md).

## Principles

1. **The agent proposes, the clerk verifies.** No gate depends on a model judging its own work.
2. **Portable core, thin adapters.** Rules and checks are written once. Adapters only route agent events to `clerk hook`.
3. **Degrade gracefully.** Where an agent cannot block, the same checks run at commit (git hook) and merge (CI).
4. **Bring your own pipeline.** Plain exit codes and JSON output fit any CI.
5. **Explain every block.** Each finding names the rule, the location and the fix.
6. **Red lines do not move.** `secrets`, `forbidden-files`, `protected-paths` and `hook-bypass` always block.
7. **Language agnostic.** Quality checks work in every common language: C, C++, C#, Dart, Go, Java, JavaScript, Kotlin, PHP, Python, Ruby, Rust, Scala, Swift and TypeScript, and Terraform for infrastructure. A check that cannot cover a language says so in its description, and a new check is not finished until it covers them or explains why it cannot.

## Setup behaviour

- `init` builds a plan of file actions first, so `--dry-run` shows every change.
- Files the user wrote are never overwritten: `AGENTS.md` and `CLAUDE.md` get a marked section appended, Claude Code settings are merged, and existing git and husky hooks get a block at the top or are left with an instruction, as a pre-commit config is.
- `init` and `uninstall` never write or delete outside the repository. `init` checks the whole plan before it writes anything, so a refusal leaves nothing half done.
- `doctor` reads a git hook and never runs it, because a person's own hook can have side effects.
- Agent hooks and the git hook call `.clerk/bin/hook`, a small launcher. If the clerk is not installed it says so and lets work continue, so a teammate is never locked out; CI still enforces the checks.
- Re-running `init` is safe: it skips what is current and upgrades older clerk files.
- `uninstall` removes hooks and generated files but keeps `AGENTS.md`, config and task state.

## Adapter notes

- **Claude Code:** blocking uses exit code 2; advice after a tool call is returned as `additionalContext`. `CLAUDE.md` imports `AGENTS.md`.
- **Kiro:** reads `AGENTS.md` natively. Hooks use the documented `version`/`hooks`/`trigger`/`action` schema. Kiro's current docs say exit code 2 from a pre-tool command blocks the tool (the clerk blocks with 2), and that stdout from a successful command is added to the agent's context. Kiro runs hook commands with `/bin/sh` on macOS and Linux but cmd.exe on Windows, so the hook calls `clerk hook ... --agent kiro` directly rather than the `sh` launcher. If the clerk is not installed, that fails with a code other than 2, which does not block. Older Kiro builds blocked on any non-zero exit; on those, a missing install would block every tool. Kiro does not document its stdin payload fields, so `hooks.normalise` accepts several common field names. **To verify in a live Kiro session before pilots.**
- **GitHub Copilot:** uses camelCase repository hooks (`preToolUse`, `postToolUse`, `agentStop`). Decisions go back as JSON on stdout: `permissionDecision: "deny"` with a reason, `additionalContext`, and `decision: "block"` for stop. Copilot also runs hooks from `.claude/settings.json`, so the Claude hook command falls back to the current directory when `CLAUDE_PROJECT_DIR` is not set, and the hook handler recognises the same tool call arriving through both configs and counts it once. The launcher prints `{}` for Copilot when the clerk is missing, so a missing install never blocks every tool. PowerShell commands are provided for Windows but are untested.
- **Agents without hooks:** covered by the git pre-commit hook and CI.

## Token efficiency

| Lever                         | Implementation                                                                                        |
| ----------------------------- | ----------------------------------------------------------------------------------------------------- |
| Checks in code, not the model | Every check is a script; a pass prints one line                                                       |
| Stable context prefix         | Adapters write static files only; nothing changing is injected at the start of context                |
| Load detail on demand         | Workflow lives in an Agent Skill; `AGENTS.md` stays short and `agents-md-size` warns above 100 lines  |
| Do not over-compress          | Findings drop noise but always keep file, line, rule and fix, so agents do not need to rerun commands |
| Quiet by default              | Hooks print nothing when all is well; context warnings fire once per level                            |

Context usage comes from the agent's transcript when it reports token usage (Claude Code does); otherwise it is estimated from tool traffic at about four characters per token plus a fixed baseline.

## Hosting platforms

Everything runs on plain git, so it behaves the same on GitHub, GitLab, Azure DevOps, Bitbucket or a self-hosted server. Platform-specific code is limited to output formats (SARIF; GitLab Code Quality, a subset of the CodeClimate format, with fingerprints that ignore line shifts) and pipeline templates. `init --ci` never edits an existing pipeline: it writes a separate file and says how to include it.

## Not yet built

Coaching (autonomy levels, a maturity report), an independent AI reviewer, time and token budgets, legacy mode, ArcKit handoff, evals of agent behaviour, live verification of the Kiro adapter, and more adapters (Codex, Gemini).
