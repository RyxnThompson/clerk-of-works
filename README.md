# engineering-harness

Model-agnostic guardrails and workflow for AI-assisted software delivery, designed for public sector teams and built to complement [ArcKit](https://github.com/tractorjuice/arc-kit): ArcKit governs the architecture, this harness governs the code written to it.

> **Status: phase 1 (pre-release).** Being tested on the author's own projects before pilots. Interfaces may change.

## What it does

- **Stops AI slop at the source.** Deterministic checks run in agent hooks, git hooks and CI: secrets, forbidden files, oversized changes, weakened tests, debug leftovers, TODOs without tickets.
- **Holds red lines no prompt can talk past.** Secrets, forbidden files, protected harness and CI files, and hook bypasses always block and cannot be switched off.
- **Guards the session, not just the code.** Context budget warnings at 50%, 70% and 85%, loop detection on repeated tool calls, and a stop guard that will not let an agent claim done while blocking checks fail.
- **Keeps state in the repository.** Task state under `.harness/state/<task-id>/` lets any session, on any model, resume where the last stopped. One folder per task, so parallel work does not collide.
- **Works with any agent.** One core, thin adapters. Phase 1 ships Claude Code and Kiro; every check also runs as a git hook and in CI, so agents without hooks are still covered.
- **Costs very little.** Checks are code, not model calls: a pass sends one line to the model, a failure sends one line per finding. See [token efficiency](docs/design.md#token-efficiency).

## Quick start

```sh
pip install "engineering-harness @ git+https://github.com/RyxnThompson/engineering-harness"
cd your-project
harness init --agents claude,kiro      # add --ci github for a CI workflow
harness doctor
```

`init` detects your setup and adapts: existing CI is left alone (profile A), no CI means hooks do the work (profile B), and no git repository stops with a prompt to create one so every agent change can be undone (profile C).

## Commands

| Command | Purpose |
| --- | --- |
| `harness check [--staged \| --worktree \| --base REF \| --all]` | Run checks. Exit 1 if anything blocks. `--format json` for machines |
| `harness hook <pre-tool\|post-tool\|stop> --agent <claude\|kiro\|generic>` | Agent hook handler; reads the event JSON on stdin |
| `harness init` | Install config, AGENTS.md, skills, agent adapters and the git hook |
| `harness doctor` | Show what is installed and what is missing |
| `harness task start <id> "<title>"` / `log <id> "<note>"` / `status` | Task state for handoff between sessions |

## Configuration

`.harness/config.toml` overrides defaults. See [docs/configuration.md](docs/configuration.md).

## Design and evidence

- [docs/design.md](docs/design.md): architecture, guardrails and token efficiency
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

Not yet chosen. Until a licence is added, all rights are reserved.
