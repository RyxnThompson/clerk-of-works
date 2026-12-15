# Clerk of Works

[![CI](https://github.com/RyxnThompson/clerk-of-works/actions/workflows/ci.yml/badge.svg)](https://github.com/RyxnThompson/clerk-of-works/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/RyxnThompson/clerk-of-works)](https://github.com/RyxnThompson/clerk-of-works/releases/latest)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENCE)

AI coding tools are fast but unreliable: they invent package names, leave secrets in code, delete tests to make things pass, and declare the job done when it is not. Clerk of Works catches those mistakes automatically, so you can use AI tools with confidence.

It works with any coding agent (Claude Code, GitHub Copilot, Kiro, or anything that uses git). The command is `clerk`.

> On a building project, the clerk of works inspects the contractor's work for the client, against the spec. This tool does the same for code.

## What it looks like

The clerk works alongside the agent through a whole piece of work, not just at the end:

| When | What happens |
| --- | --- |
| The agent tries to install a package that does not exist | Blocked before it runs — AI tools invent package names, and attackers register them |
| The agent edits files outside the task scope | Blocked, with instructions to ask a person to widen it |
| Tests have failed five times in a row | The agent is told to stop, explain what it tried, and ask for help |
| The agent deletes assertions to make tests pass | Flagged: change tests only when the spec changed |
| A function grows too tangled to review | Flagged, with guidance on how to split it |
| The change gets too big to review | Warned, then blocked, with a suggestion to split |
| The agent says it is done while checks fail | Refused — it must fix the remaining issues first |
| A finding is wrong | A person can accept it once, recorded in the commit. Agents cannot |

What the agent sees is short and says how to put it right:

```text
[block] dependency-missing: `reqeusts-oauth-helper` does not exist on the pypi registry | fix: check the name: AI tools invent package names that attackers then register
src/auth/login.py [block] scope-fence: outside task PAY-12's scope (src/pay/**) | fix: stay within the task's scope, or ask the user to widen it with `clerk task scope PAY-12 <paths>`
tests/test_refund.py [warn] test-weakening: 2 assertions removed and not replaced | fix: do not weaken tests to make code pass; change tests only when the spec changed
```

The same checks run in three places — inside the agent as it works, before each commit, and in CI — so nothing depends on a single layer. **[Try it in 10 minutes →](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/quickstart.md)**

## Quick start

```sh
pip install clerk-of-works   # or: pipx install clerk-of-works
cd your-project
clerk init                   # detects your agent, sets up hooks
```

`init` detects which agent you use, fills in your test and lint commands from `package.json`, `pyproject.toml`, `go.mod` or a Makefile, and never overwrites your files. Your existing code will not block you — checks only look at what you change from now on.

New to it? **[Try it in 10 minutes](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/quickstart.md).** The full walkthrough is in [docs/getting-started.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/getting-started.md).

## What it checks

The clerk runs deterministic code checks (not model calls), so it is fast and costs almost no tokens.

**Code quality** — secrets, forbidden files, oversized changes, weakened tests, swallowed errors, imports of modules that do not exist, tangled or copied code, debug leftovers, TODOs without tickets.

**Security and supply chain** — Semgrep scan of changed code, new packages checked against their registry for invented or brand-new names, unpinned dependencies flagged.

**Red lines** — secrets, forbidden files, protected clerk and CI files, and hook bypasses always block and cannot be switched off, even by a prompt.

**Session guardrails** — package installs checked before they run, writes fenced to the task scope, a retry budget for failing tests, context-window warnings, loop detection, and a stop guard that refuses to let the agent claim done while blocking checks fail.

**People stay in charge** — only a person can approve edits to shared files, widen a task's scope, or accept a wrong finding. Each acceptance is recorded in the commit.

> **What the clerk does not do:** it does not replace your linter or formatter. Run `ruff`, `eslint`, `black` or whatever your project uses alongside it. The clerk checks the things linters miss: secrets, test weakening, scope violations, and AI-specific mistakes.

## Agent support

| Agent | How it connects | Status |
| --- | --- | --- |
| Claude Code | `.claude/settings.json` hooks, `CLAUDE.md` imports `AGENTS.md`, skill in `.claude/skills/` | Built to the documented hook format and covered by tests |
| GitHub Copilot (CLI, cloud agent, VS Code) | `.github/hooks/clerk.json`, reads `AGENTS.md` and skills | Built to the documented hook format; not yet tested in a live session |
| Kiro | `.kiro/hooks/clerk.json`, reads `AGENTS.md`, steering file | Hook payload fields are not documented; not yet tested in a live session |
| Any other agent | Git pre-commit hook and CI | Always on |

Every check also runs before each commit and in CI, so an untested or missing adapter never leaves a gap.

## Standards packs

Packs add sector-specific guidance and checks on top of the baseline. `clerk init --pack uk-public-sector` adds:

- a skill setting out which duties apply: the accessibility regulations (WCAG 2.2 AA), Secure by Design, the Algorithmic Transparency Recording Standard, the Service Standard and Technology Code of Practice, the Software Security Code of Practice, UK GDPR and PECR
- checks on every change: images without alt text and pages without a language (block), positive tabindex, analytics loaded without consent and unencrypted `http://` links (warn)

Your own `.clerk/config.toml` always wins over a pack. Built to complement [ArcKit](https://github.com/tractorjuice/arc-kit): ArcKit governs the architecture, Clerk of Works governs the code written to it.

## Commands

**Everyday use:**

| Command | Purpose |
| --- | --- |
| `clerk check [--staged \| --worktree \| --base REF \| --all]` | Check changes (exit 1 if anything blocks) |
| `clerk explain [rule]` | What a rule checks, why it exists, how to fix it |
| `clerk doctor` | What is set up, what is missing, how to fix it |
| `clerk accept <id> --reason "..."` | (People only) let the next commit past one wrong finding |
| `clerk approve <path>` | (People only) let agents edit a shared file |

**Tasks and teams:**

| Command | Purpose |
| --- | --- |
| `clerk task start <id> "<title>"` | Start tracking a task; add `--worktree` for an isolated branch |
| `clerk task log <id> "<note>"` / `status` | Record progress so the next session can pick up |
| `clerk task feature <id> add "<desc>"` / `done <n>` / `list` | Track features; done means its tests pass |
| `clerk task scope <id> <paths>` | Fence what an agent may change; only people can widen it |
| `clerk task finish <id>` | Clean up a worktree-based task after merging |
| `clerk overlap` / `clerk merge-check` | Check for conflicting branches before merging |
| `clerk decide "<decision>"` | Add a dated line to the team decisions log |

**Quality and security:**

| Command | Purpose |
| --- | --- |
| `clerk coverage` | How much of your changed code the tests run |
| `clerk mutate` | Would the tests notice if your changed code were wrong? |
| `clerk scan` | Security analysis of changed code with Semgrep |
| `clerk deps` | Check new dependencies exist and are not brand new |

**Setup and output:**

| Command | Purpose |
| --- | --- |
| `clerk init [--dry-run] [--ci github\|gitlab\|azure] [--pack uk-public-sector]` | Set up the clerk (start here) |
| `clerk check --format json\|sarif\|codequality\|junit` | Machine-readable output for CI tools |
| `clerk uninstall` | Remove hooks and generated files, keeping your content |
| `clerk hook <event> --agent <name>` | Used by agent hooks (reads event JSON on stdin) |

Git hooks also warn about overlapping branches before each push and label AI-assisted commits with the tool and the accountable person.

## Configuration

`.clerk/config.toml` overrides defaults. See [docs/configuration.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/configuration.md).

## Troubleshooting

**`clerk` command not found after install:** if you installed into a virtual environment, `clerk` is only available when the venv is active. For system-wide access, use `pipx install clerk-of-works` instead.

**Git hook says "clerk-of-works is not installed":** the pre-commit hook runs outside your virtual environment. Either install with `pipx` (which makes `clerk` available globally) or add the venv's bin folder to your shell profile.

**`clerk:allow-secret` marker but push is still blocked:** the `clerk:allow-secret` comment suppresses the clerk's own scanner, but hosting platforms like GitHub have their own push protection that scans independently. You may need to also allow the push through your platform's secret scanning settings.

**`clerk check` passes but CI fails on formatting:** the clerk checks code quality rules (secrets, test weakening, complexity), not linting or formatting. Run your linter and formatter separately — the clerk complements them, it does not replace them.

## Design and evidence

- [docs/architecture.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/architecture.md): how the parts fit together, with a diagram
- [docs/design.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/design.md): the decisions behind guardrails, teams and token efficiency
- [docs/evidence.md](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/evidence.md): the research behind each default

**Testing it?** Start with the [guide for testers](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/testing-guide.md). **How well does it work?** See the [evals](https://github.com/RyxnThompson/clerk-of-works/blob/main/docs/evals.md).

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
