# Clerk of Works

[![CI](https://github.com/clerk-of-works-org/clerk-of-works/actions/workflows/ci.yml/badge.svg)](https://github.com/clerk-of-works-org/clerk-of-works/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/clerk-of-works-org/clerk-of-works)](https://github.com/clerk-of-works-org/clerk-of-works/releases/latest)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENCE)

Deterministic guardrails for AI-assisted development. Independent checks that agents cannot switch off, red lines that never bend, and an evidence trail of who changed what and who approved it. Works with any coding agent or anything that uses git, any language, no runtime dependencies.

> On a building project, the clerk of works inspects the contractor's work for the client, against the spec. This tool does the same for code.

## Why this exists

AI models get better, but some problems do not go away:

- **Agents can bypass their own instructions.** The clerk's checks are code, not instructions, so the agent cannot talk its way past them. CI runs them again where the agent cannot reach.
- **Secrets, protected files and safety checks need hard boundaries.** Red lines always block: no setting, prompt or commit message can switch them off.
- **Evidence and accountability matter.** Every accepted finding is recorded with a reason. Commits record AI assistance and the accountable person. Accepting findings and approving shared-core changes is for people, and an agent that tries is refused.
- **Not every team runs frontier models.** The checks are deterministic code, not model calls, so they work the same with any model, any agent, and make no model calls.

The clerk only looks at what changes, so existing code never blocks you. Add it to a large old codebase on day one.

## What it looks like

The clerk works alongside the agent through a whole piece of work, not just at the end:

| When                                                      | What happens                                                                                                                 |
| --------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| The agent commits a secret or a `.env` file               | Blocked. Red line: no setting can override it                                                                                |
| The agent edits protected files (clerk config, CI, hooks) | Blocked. Only a person can change these through review                                                                       |
| The agent tries to skip hooks or weaken safety checks     | Commits made with hooks skipped are reported, if `require_checked` is on. A force push is left to your platform's branch rule |
| The agent edits files outside the task scope              | Blocked, with instructions to ask a person to widen it                                                                       |
| A finding is wrong                                        | A person can accept it once, on record. Agents cannot                                                                        |
| The change gets too big to review                         | Warned, then blocked, with a suggestion to split                                                                             |
| The agent tries to install a package that does not exist  | Blocked. Invented names are a supply-chain risk whether the model meant to or not                                            |
| The agent deletes assertions to make tests pass           | Flagged: change tests only when the spec changed                                                                             |

What the agent sees is short and says how to fix it:

```text
src/auth/login.py [block] scope-fence: outside task PAY-12's scope (src/pay/**) | fix: stay within the task's scope, or ask the user to widen it with `clerk task scope PAY-12 <paths>`
config.py:14 [block] secrets: possible AWS access key (value withheld) | fix: remove it, load from a secret manager or env var, rotate it if real
tests/test_refund.py [warn] test-weakening: 2 assertions removed and not replaced | fix: do not weaken tests to make code pass; change tests only when the spec changed
```

The same checks run inside the agent as it works, before each commit and in CI. CI is the one that cannot be skipped. **[Try it in 10 minutes →](https://clerk-of-works-org.github.io/clerk-of-works/tutorials/try-it-in-10-minutes/)**

## How people use it

**Most people never type a clerk command.** You install it, run `clerk init`, and from then on it works in the background: checking agent actions as they happen, blocking bad commits, and running in CI.

1. **Set it and forget it.** Install, init, commit the generated files. The hooks and CI do the rest. You only notice the clerk when it catches something.

2. **Talk to your agent, not the terminal.** Tell the agent what to work on in plain language. `AGENTS.md` and the skills teach it which clerk commands to run and when. The hooks enforce the rules whether or not anyone remembers them. See [How the clerk works](https://clerk-of-works-org.github.io/clerk-of-works/explanation/how-it-works/#talk-to-your-agent-not-the-terminal) for how this works in practice.

## Quick start

```sh
pip install clerk-of-works   # or: pipx install clerk-of-works
cd your-project
clerk init                   # detects your agent, sets up hooks
```

Requires Python 3.11 or newer. On Ubuntu 22.04 or WSL, the system Python is 3.10; use `uv tool install clerk-of-works`, `pipx install --python python3.11 clerk-of-works`, or `mise use -g pipx:clerk-of-works` instead. If your agent is started from a desktop app, check `clerk doctor` from inside it; see [#49](https://github.com/clerk-of-works-org/clerk-of-works/issues/49).

`init` detects which agent you use, fills in your test and lint commands from `package.json`, `pyproject.toml`, `go.mod` or a Makefile, and never overwrites your files. Your existing code will not block you: checks only look at what you change from now on.

New to it? **[Try it in 10 minutes](https://clerk-of-works-org.github.io/clerk-of-works/tutorials/try-it-in-10-minutes/).** Everything else is in the [documentation](https://clerk-of-works-org.github.io/clerk-of-works/).

**Building it into how you or your team work?** See [Work on your own](https://clerk-of-works-org.github.io/clerk-of-works/how-to/work-solo/), [Work in a team](https://clerk-of-works-org.github.io/clerk-of-works/how-to/work-in-a-team/), [How the clerk works](https://clerk-of-works-org.github.io/clerk-of-works/explanation/how-it-works/) (including how to drive it by talking to your agent) and [How this repository builds itself](https://clerk-of-works-org.github.io/clerk-of-works/explanation/how-this-repository-builds-itself/).

## What it checks

All checks are deterministic code, not model calls, so they are fast, predictable and make no model calls. They work the same in C, C++, C#, Dart, Go, Java, JavaScript, Kotlin, PHP, Python, Ruby, Rust, Scala, Swift and TypeScript, and in Terraform for infrastructure.

**Red lines (always block, cannot be overridden):** secrets, forbidden files such as `.env` and Terraform state, protected clerk and CI files, and hook bypasses. No prompt, setting or commit message can switch them off.

**People stay in charge:** approving edits to shared files, widening a task's scope and accepting a wrong finding (other than a red line) are for a person, and `clerk` refuses them in an agent's shell. Each acceptance is recorded in the commit with a reason, for the person who approves the pull request. [What this does not stop](docs/explanation/runtime-guards.md#people-only-commands).

**Security and supply chain:** a Semgrep scan of changed code, new packages and Terraform modules checked against their registry for invented or brand-new names, and unpinned dependencies.

**Tests:** weakened or deleted tests, new code with no test change, how much of the changed code the tests run (`clerk coverage`), and whether they would notice a bug (`clerk mutate`).

**Session guardrails:** package installs checked before they run, writes fenced to the task scope, a retry budget for failing tests, context-window warnings, loop detection, and a stop guard that refuses to let the agent claim done while blocking checks fail.

**Code quality:** functions that are too complex, too long, too deeply nested or take too many parameters; copied blocks; new code nothing uses; swallowed errors; imports of modules that do not exist; commented-out code; debug leftovers; and TODOs without tickets. These matter more with some models than others; all are tuneable in `.clerk/config.toml`.

**Working as a team:** when several agents or people work on one codebase, the clerk shows clashes with teammates' branches before you push, warns about shared-core changes (migrations, schemas, API contracts), and can test all active branches merged together. See [Working in a team](https://clerk-of-works-org.github.io/clerk-of-works/how-to/work-in-a-team/).

> **What the clerk does not do:** it does not replace your linter or formatter. Run `ruff`, `eslint`, `black` or whatever your project uses alongside it. The clerk checks the things linters miss: secrets, test weakening, scope violations, and the mistakes AI agents make that linters were never built to catch.

## Commands you will actually use

Most of the time you need three commands:

```sh
clerk init          # once, to set up
clerk check         # to see what the clerk finds (also runs automatically on commit)
clerk explain       # to understand a rule
```

When you want deeper checks, tell your agent (or run yourself):

```sh
clerk coverage      # how much of your changed code the tests run
clerk mutate        # would the tests notice if the code were wrong?
clerk scan          # Semgrep security scan of changed code
clerk doctor        # what is set up, what is missing
```

The full [command reference](https://clerk-of-works-org.github.io/clerk-of-works/reference/commands/) also covers tasks and teams. See also [CI output formats](https://clerk-of-works-org.github.io/clerk-of-works/how-to/show-findings-in-ci/) and [accepting wrong findings](https://clerk-of-works-org.github.io/clerk-of-works/how-to/handle-a-wrong-finding/).

## Agent support

| Agent                                      | How it connects                                                                            | Status                                                                   |
| ------------------------------------------ | ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------ |
| Claude Code                                | `.claude/settings.json` hooks, `CLAUDE.md` imports `AGENTS.md`, skill in `.claude/skills/` | Built to the documented hook format and covered by tests                 |
| GitHub Copilot (CLI, cloud agent, VS Code) | `.github/hooks/clerk.json`, reads `AGENTS.md` and skills                                   | Built to the documented hook format; not yet tested in a live session    |
| Kiro                                       | `.kiro/hooks/clerk.json`, reads `AGENTS.md`, steering file                                 | Hook payload fields are not documented; not yet tested in a live session |
| Any other agent                            | Git pre-commit hook and CI                                                                 | No agent hooks: checks run at commit and in CI                           |

Every check also runs before each commit and in CI. Agent hooks are early feedback and best effort: a missing or crashed clerk never blocks work. CI is the enforcement layer. (Exception: Kiro Crew fails closed on any hook error or timeout, so run `clerk doctor` before enabling hooks there; see [#49](https://github.com/clerk-of-works-org/clerk-of-works/issues/49) for a known gap in that check.)

## Standards packs

Packs add sector-specific guidance and checks on top of the baseline. `clerk init --pack uk-public-sector` adds:

- a skill setting out which duties apply: the accessibility regulations (WCAG 2.2 AA), Secure by Design, the Algorithmic Transparency Recording Standard, the Service Standard and Technology Code of Practice, the Software Security Code of Practice, UK GDPR and PECR
- checks on every change: images without alt text and pages without a language (block), positive tabindex, analytics loaded without consent and unencrypted `http://` links (warn)

Your own `.clerk/config.toml` always wins over a pack. Built to complement [ArcKit](https://github.com/tractorjuice/arc-kit): ArcKit governs the architecture, Clerk of Works governs the code written to it.

## Configuration

`.clerk/config.toml` overrides defaults. See [Configuration](https://clerk-of-works-org.github.io/clerk-of-works/reference/configuration/) and [Checks](https://clerk-of-works-org.github.io/clerk-of-works/reference/checks/).

## Troubleshooting

**`pip install` says "from versions: none":** your Python is older than 3.11. Ubuntu 22.04 and most WSL defaults ship Python 3.10. Use `uv tool install clerk-of-works`, `pipx install --python python3.11 clerk-of-works`, or `mise use -g pipx:clerk-of-works`. The `safe_path` crash on older pipx versions is a pipx bug, not ours.

**`clerk` command not found after install:** if you installed into a virtual environment, `clerk` is only available when the venv is active. For system-wide access, use `pipx install clerk-of-works` instead.

**Git hook says "clerk-of-works is not installed":** re-run `clerk init` to get the latest hook, which automatically finds clerk in a `.venv/` directory. If you installed somewhere else, either use `pipx` (which makes `clerk` available globally) or add the venv's bin folder to your shell profile.

**`clerk:allow-secret` marker but push is still blocked:** the `clerk:allow-secret` comment suppresses the clerk's own scanner, but hosting platforms like GitHub have their own push protection that scans independently. You may need to also allow the push through your platform's secret scanning settings.

**`clerk check` passes but CI fails on formatting:** the clerk checks code quality rules (secrets, test weakening, complexity), not linting or formatting. Run your linter and formatter separately: the clerk complements them, it does not replace them.

## Design and evidence

- [Architecture](https://clerk-of-works-org.github.io/clerk-of-works/explanation/architecture/): how the parts fit together, with a diagram
- [Design principles](https://clerk-of-works-org.github.io/clerk-of-works/explanation/design-principles/): the decisions behind guardrails, teams and token efficiency
- [Evidence](https://clerk-of-works-org.github.io/clerk-of-works/explanation/evidence/): the research behind each default
- [Product principles](https://clerk-of-works-org.github.io/clerk-of-works/explanation/product-principles/) and the [review checklist](https://clerk-of-works-org.github.io/clerk-of-works/reference/review-checklist/): for anyone changing the clerk

**Testing it?** Start with the [guide for testers](https://clerk-of-works-org.github.io/clerk-of-works/how-to/pilot-the-clerk/). **How well does it work?** See the [evals](https://clerk-of-works-org.github.io/clerk-of-works/how-to/add-an-eval-case/).

## Development

The repository uses [mise](https://mise.jdx.dev) for its tools and tasks:

```sh
mise install && mise run setup
mise run test
mise run lint
mise run check
```

`mise tasks` lists the rest. See [CONTRIBUTING.md](CONTRIBUTING.md) for the full setup.

The core uses only the Python standard library (3.11+) so it runs in locked-down environments.

## Licence

[MIT](LICENCE), the licence GDS and most government departments use for open source code.
