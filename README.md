# engineering-harness

Model-agnostic guardrails and workflow for AI-assisted software delivery, designed for public sector teams and built to complement [ArcKit](https://github.com/tractorjuice/arc-kit): ArcKit governs the architecture, this harness governs the code written to it.

> **Status: 0.3.0, pre-release.** Phases 1 and 2 are built: guardrails, team mode, quality gates, dependency checks, GitHub, GitLab and Azure DevOps support, and the first standards pack. Its own [evals](docs/evals.md) check it catches realistic slop and stays quiet on good code. It is being used on the author's own projects before pilots, so interfaces may change. See [CHANGELOG.md](CHANGELOG.md).

## Standards packs

Packs add sector-specific guidance and checks on top of the industry baseline. `harness init --pack uk-public-sector` adds:

- a skill agents load when relevant, setting out which duties apply to whom: the accessibility regulations (WCAG 2.2 AA), Secure by Design, the Algorithmic Transparency Recording Standard, the Service Standard and Technology Code of Practice, the Software Security Code of Practice, UK GDPR and PECR
- checks on every change: images without alt text and pages without a language (block), positive tabindex, analytics loaded without consent and unencrypted `http://` links (warn)

Your own `.harness/config.toml` always wins over a pack.

## Agent support

| Agent | How it is wired | Status |
| --- | --- | --- |
| Claude Code | `.claude/settings.json` hooks, `CLAUDE.md` imports `AGENTS.md`, skill in `.claude/skills/` | Built to the documented hook format and covered by tests |
| GitHub Copilot (CLI, cloud agent, VS Code) | `.github/hooks/harness.json`, reads `AGENTS.md` and skills | Built to the documented hook format; not yet tested in a live session |
| Kiro | `.kiro/hooks/harness.json`, reads `AGENTS.md`, steering file | Hook payload fields are not documented; not yet tested in a live session |
| Any other agent | Git pre-commit hook and CI | Always on |

Every check also runs before each commit and in CI, so an untested or missing adapter never leaves a gap.

## What it does

- **Stops AI slop at the source.** Deterministic checks run in agent hooks, git hooks and CI: secrets, forbidden files, oversized changes, weakened tests, debug leftovers, TODOs without tickets.
- **Holds red lines no prompt can talk past.** Secrets, forbidden files, protected harness and CI files, and hook bypasses always block and cannot be switched off.
- **Guards the session, not just the code.** Context budget warnings at 50%, 70% and 85%, loop detection on repeated tool calls, and a stop guard that will not let an agent claim done while blocking checks fail.
- **Keeps state in the repository.** Task state under `.harness/state/<task-id>/` lets any session, on any model, resume where the last stopped. One folder per task, so parallel work does not collide.
- **Works with any agent.** One core, thin adapters for Claude Code, GitHub Copilot and Kiro. Every check also runs as a git hook and in CI, so agents without hooks are still covered.
- **Costs very little.** Checks are code, not model calls: a pass sends one line to the model, a failure sends one line per finding. See [token efficiency](docs/design.md#token-efficiency).

**Testing it?** Start with the [guide for testers](docs/testing-guide.md). **How well does it work?** See the [evals](docs/evals.md): realistic slop it must catch, clean changes it must stay quiet on, and its known gaps.

## Quick start

```sh
pip install "engineering-harness @ git+ssh://git@github.com/RyxnThompson/engineering-harness.git"
```

This uses your GitHub SSH key, so it works for the private repository with no token. Other ways to install, and how to give CI access, are in [getting started](docs/getting-started.md#installing).

**New project:**

```sh
mkdir my-service && cd my-service
harness init --init-git
```

**Existing project:**

```sh
cd existing-project
harness init --dry-run     # preview every change first
harness init
```

`init` works out which agent you use, fills in your test and lint commands from `package.json`, `pyproject.toml`, `go.mod`, a Makefile and others, and never overwrites your files: it adds a marked section or tells you the one line to add. Your existing code will not block you, because checks only look at what you change.

The full walkthrough is in [docs/getting-started.md](docs/getting-started.md).

## Commands

| Command | Purpose |
| --- | --- |
| `harness init [--dry-run] [--init-git] [--agents claude,kiro,copilot] [--ci github\|gitlab\|azure] [--pack uk-public-sector]` | Set up the harness (start here) |
| `harness check [--staged \| --worktree \| --base REF \| --all]` | Check changes. Exit 1 if anything blocks. `--format json` for tools, `--format sarif` for code scanning, `--format codequality` for GitLab, `--format junit` for Jenkins and other CI. `--strict` makes warnings fail |
| `harness explain [rule]` | What a rule checks, why it exists and how to fix it |
| `harness doctor` | What is set up, what is missing and how to fix it |
| `harness task start <id> "<title>"` / `log <id> "<note>"` / `status` | Save progress so the next session can pick up |
| `harness task feature <id> add "<desc>"` / `done <n>` / `list` | Track features; done means its tests pass |
| `harness task start <id> "<title>" --scope "src/pay/**"` / `task scope <id> <paths>` | Fence what an agent may change; only people can widen it |
| `harness task start <id> "<title>" --worktree` / `task finish <id>` | Team mode: own branch, folder, ports and database suffix per task |
| `harness overlap` | Warn if another branch changes the same files |
| `harness merge-check` | Test your branch merged onto the latest main before it lands |
| `harness coverage` | How much of your changed code the tests run, from your test tool's coverage report |
| `harness mutate` | Would the tests notice if your changed code were wrong? Shows surviving mutants |
| `harness scan` | Security analysis of your changed code with Semgrep's OWASP rules |
| `harness deps` | Check new dependencies exist on their registry and are not brand new (catches invented package names) |
| `harness decide "<decision>"` | Add a dated, attributed line to the team decisions log |
| `harness accept <id> --reason "..."` | (People only) let the next commit past one wrong finding, recorded in the commit for reviewers and CI |
| `harness approve <path>` | (People only) let agents edit a shared migration, schema or contract |

Git hooks also warn about overlapping branches before each push and label AI-assisted commits with the tool and the accountable person.
| `harness uninstall` | Remove hooks and generated files, keeping your own content |
| `harness hook <event> --agent <name>` | Used by agent hooks; reads the event JSON on stdin |

## Configuration

`.harness/config.toml` overrides defaults. See [docs/configuration.md](docs/configuration.md).

## Design and evidence

- [docs/architecture.md](docs/architecture.md): how the parts fit together, with a diagram
- [docs/design.md](docs/design.md): the decisions behind guardrails, teams and token efficiency
- [docs/evidence.md](docs/evidence.md): the research behind each default

## Development

```sh
pip install -e .
python -m unittest discover -s tests -t .
ruff check src tests && ruff format --check src tests
harness check --worktree
```

The core uses only the Python standard library (3.11+) so it runs in locked-down environments.

## Licence

[MIT](LICENCE), the licence GDS and most government departments use for open source code.
