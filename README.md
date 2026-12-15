# Clerk of Works

[![CI](https://github.com/RyxnThompson/clerk-of-works/actions/workflows/ci.yml/badge.svg)](https://github.com/RyxnThompson/clerk-of-works/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/RyxnThompson/clerk-of-works)](https://github.com/RyxnThompson/clerk-of-works/releases/latest)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENCE)

On a building project, the clerk of works inspects the contractor's work for the client, against the spec. This tool does the same for AI coding agents. It keeps them to small, tested, in-scope changes, stops them claiming work is done when it is not, keeps people accountable for what lands, and explains every finding, so teams learn to use AI well rather than just faster.

It is model-agnostic, designed for public sector teams and built to complement [ArcKit](https://github.com/tractorjuice/arc-kit): ArcKit governs the architecture, Clerk of Works governs the code written to it. The command is `clerk`.

## What it does in practice

It works alongside the agent through a whole piece of work, not just at the end. Some of the moments it steps in:

| When | The clerk |
| --- | --- |
| The agent tries to install a package that does not exist | Blocks it before it runs. AI tools invent package names, and attackers register them |
| The agent edits files outside the task it was given | Blocks it, and tells it to ask a person to widen the scope |
| The same tests have failed five times in a row | Tells the agent to stop changing code, explain what it tried and ask |
| The agent deletes assertions to make tests pass | Flags it: change tests only when the spec changed |
| A function grows too tangled to test or review | Flags it, with how to split it up |
| The change gets too big to review well | Warns, then blocks, and suggests splitting it |
| The context window is filling up | Tells the agent to save its progress for the next session, then compact or start fresh |
| The agent says it is done while checks fail | Refuses to stop, and lists what is left |
| The agent tries to skip the checks with `--no-verify` | Blocks it: fix the check, do not skip it |
| A finding is wrong | A person can accept it once, recorded in the commit. Agents cannot |

What the agent sees is short and says how to put it right:

```text
[block] dependency-missing: `reqeusts-oauth-helper` does not exist on the pypi registry | fix: check the name: AI tools invent package names that attackers then register
src/auth/login.py [block] scope-fence: outside task PAY-12's scope (src/pay/**) | fix: stay within the task's scope, or ask the user to widen it with `clerk task scope PAY-12 <paths>`
tests/test_refund.py [warn] test-weakening: 2 assertions removed and not replaced | fix: do not weaken tests to make code pass; change tests only when the spec changed
```

The same checks run inside the agent as it works, before each commit and in CI, so nothing depends on one layer working. **[Try it in 10 minutes](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/quickstart.md).**

## Standards packs

Packs add sector-specific guidance and checks on top of the industry baseline. `clerk init --pack uk-public-sector` adds:

- a skill agents load when relevant, setting out which duties apply to whom: the accessibility regulations (WCAG 2.2 AA), Secure by Design, the Algorithmic Transparency Recording Standard, the Service Standard and Technology Code of Practice, the Software Security Code of Practice, UK GDPR and PECR
- checks on every change: images without alt text and pages without a language (block), positive tabindex, analytics loaded without consent and unencrypted `http://` links (warn)

Your own `.clerk/config.toml` always wins over a pack.

## Agent support

| Agent | How it is wired | Status |
| --- | --- | --- |
| Claude Code | `.claude/settings.json` hooks, `CLAUDE.md` imports `AGENTS.md`, skill in `.claude/skills/` | Built to the documented hook format and covered by tests |
| GitHub Copilot (CLI, cloud agent, VS Code) | `.github/hooks/clerk.json`, reads `AGENTS.md` and skills | Built to the documented hook format; not yet tested in a live session |
| Kiro | `.kiro/hooks/clerk.json`, reads `AGENTS.md`, steering file | Hook payload fields are not documented; not yet tested in a live session |
| Any other agent | Git pre-commit hook and CI | Always on |

Every check also runs before each commit and in CI, so an untested or missing adapter never leaves a gap.

## What it does

- **Stops AI slop at the source.** Deterministic checks run in agent hooks, git hooks and CI: secrets, forbidden files, oversized changes, weakened tests, swallowed errors, imports of modules that do not exist, tangled or copied code, debug leftovers and TODOs without tickets.
- **Checks security and supply chain.** A Semgrep scan of changed code, new packages checked against their registry for invented or brand-new names, and unpinned dependencies flagged.
- **Holds red lines no prompt can talk past.** Secrets, forbidden files, protected clerk and CI files, and hook bypasses always block and cannot be switched off.
- **Guards the session, not just the code.** Package installs checked before they run, writes fenced to the project and the task's scope, a retry budget for failing tests, context warnings at 50%, 70% and 85%, loop detection, and a stop guard that will not let an agent claim done while blocking checks fail.
- **Leaves people in charge.** Only a person can approve edits to shared files, widen a task's scope or accept a wrong finding, and each acceptance is recorded in the commit.
- **Keeps state in the repository.** Task state under `.clerk/state/<task-id>/` lets any session, on any model, resume where the last stopped. One folder per task, so parallel work does not collide.
- **Works with any agent.** One core, thin adapters for Claude Code, GitHub Copilot and Kiro. Every check also runs as a git hook and in CI, so agents without hooks are still covered.
- **Costs very little.** Checks are code, not model calls: a pass sends one line to the model, a failure sends one line per finding. See [token efficiency](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/design.md#token-efficiency).

**Testing it?** Start with the [guide for testers](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/testing-guide.md). **How well does it work?** See the [evals](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/evals.md): realistic slop it must catch, clean changes it must stay quiet on, and its known gaps.

## Quick start

```sh
pip install clerk-of-works
```

Other ways to install, including pipx and department mirrors, are in [getting started](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/getting-started.md#installing).

**New project:**

```sh
mkdir my-service && cd my-service
clerk init --init-git
```

**Existing project:**

```sh
cd existing-project
clerk init --dry-run     # preview every change first
clerk init
```

`init` works out which agent you use, fills in your test and lint commands from `package.json`, `pyproject.toml`, `go.mod`, a Makefile and others, and never overwrites your files: it adds a marked section or tells you the one line to add. Your existing code will not block you, because checks only look at what you change.

New to it? [Try it in 10 minutes](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/quickstart.md). The full walkthrough is in [docs/getting-started.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/getting-started.md).

## Commands

| Command | Purpose |
| --- | --- |
| `clerk init [--dry-run] [--init-git] [--agents claude,kiro,copilot] [--ci github\|gitlab\|azure] [--pack uk-public-sector]` | Set up the clerk (start here) |
| `clerk check [--staged \| --worktree \| --base REF \| --all]` | Check changes. Exit 1 if anything blocks. `--format json` for tools, `--format sarif` for code scanning, `--format codequality` for GitLab, `--format junit` for Jenkins and other CI. `--strict` makes warnings fail |
| `clerk explain [rule]` | What a rule checks, why it exists and how to fix it |
| `clerk doctor` | What is set up, what is missing and how to fix it |
| `clerk task start <id> "<title>"` / `log <id> "<note>"` / `status` | Save progress so the next session can pick up |
| `clerk task feature <id> add "<desc>"` / `done <n>` / `list` | Track features; done means its tests pass |
| `clerk task start <id> "<title>" --scope "src/pay/**"` / `task scope <id> <paths>` | Fence what an agent may change; only people can widen it |
| `clerk task start <id> "<title>" --worktree` / `task finish <id>` | Team mode: own branch, folder, ports and database suffix per task |
| `clerk overlap` | Warn if another branch changes the same files |
| `clerk merge-check` | Test your branch merged onto the latest main before it lands |
| `clerk coverage` | How much of your changed code the tests run, from your test tool's coverage report |
| `clerk mutate` | Would the tests notice if your changed code were wrong? Shows surviving mutants |
| `clerk scan` | Security analysis of your changed code with Semgrep's OWASP rules |
| `clerk deps` | Check new dependencies exist on their registry and are not brand new (catches invented package names) |
| `clerk decide "<decision>"` | Add a dated, attributed line to the team decisions log |
| `clerk accept <id> --reason "..."` | (People only) let the next commit past one wrong finding, recorded in the commit for reviewers and CI |
| `clerk approve <path>` | (People only) let agents edit a shared migration, schema or contract |

Git hooks also warn about overlapping branches before each push and label AI-assisted commits with the tool and the accountable person.
| `clerk uninstall` | Remove hooks and generated files, keeping your own content |
| `clerk hook <event> --agent <name>` | Used by agent hooks; reads the event JSON on stdin |

## Configuration

`.clerk/config.toml` overrides defaults. See [docs/configuration.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/configuration.md).

## Design and evidence

- [docs/architecture.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/architecture.md): how the parts fit together, with a diagram
- [docs/design.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/design.md): the decisions behind guardrails, teams and token efficiency
- [docs/evidence.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/evidence.md): the research behind each default

## Development

```sh
pip install -e .
python -m unittest discover -s tests -t .
ruff check src tests && ruff format --check src tests
clerk check --worktree
```

The core uses only the Python standard library (3.11+) so it runs in locked-down environments.

## Licence

[MIT](LICENCE), the licence GDS and most government departments use for open source code.
