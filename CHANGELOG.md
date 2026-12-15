# Changelog

All notable changes. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/). Until 1.0, minor versions may change interfaces.

## [Unreleased]

## [0.4.0] - 2026-12-15

First public release. Runtime guards while agents work, security and code shape checks, one-off audited exceptions, update notices and safer pipeline templates.

### Security

- The GitHub workflow template no longer pastes `github.base_ref` and `github.event_name` into shell commands. They now reach the shell as environment variables, so a crafted branch name cannot inject commands. Found by running `harness scan` on the harness's own CI. Teams can regenerate their workflow with `harness init --ci`.
- The GitHub workflow template's checkout no longer saves the job's token in git config, where later steps could read it, and a new push cancels the older run. Found with [zizmor](https://docs.zizmor.sh), which now checks the harness's own workflows in CI.

### Added

- Update notice, like pip's: when a newer release is tagged on the repository the harness was installed from, commands say so with the command to update. Checked at most daily in the background; off in CI, hooks and pipes, or with `HARNESS_NO_UPDATE_CHECK=1`. `harness doctor` shows it too.
- `harness accept <id> --reason`: a person can let the next commit past one wrong finding. It is recorded as a `Harness-Accepted` trailer, and CI honours it (#30).
- Runtime guards in the agent hooks: package installs checked against the registry before they run, a once-per-session notice for untrusted web and MCP content, a names-only notice for credentials in the environment, a test retry budget (`retry-budget`), and a scope fence for writes outside the project or outside a task's `--scope` (`scope-fence`).
- `harness task start --scope` and `harness task scope` (people only).
- `[checks] fail_on` and `harness check --strict`: warnings can fail commits, CI and the agent's stop guard, not just blocking findings.
- `harness scan`: security analysis of changed code with Semgrep's OWASP rules (telemetry off), reported like any other check. High-severity findings block. A scan that cannot run is a visible warning. The pipeline templates run it.
- Code shape checks (warn): `complexity` (Python, scored exactly as ruff's C901), `duplication` (6+ added lines repeating existing code, any language) and `unused-code` (new Python functions and classes nothing refers to, on whole branches only).
- `--format junit` for Jenkins and other CI systems that display JUnit results.
- Packs can declare red lines. The `uk-public-sector` pack makes missing alt text and missing page language red lines that projects using it cannot switch off, as the research design intended for accessibility.

### Fixed

- Secrets: key names are matched by how they end, so `tokenUrl` and `clientSecretEnv` are no longer flagged and prefixed keys such as `DB_PASSWORD` now are. `$(env:...)` substitutions, environment variable names and plain URLs are not treated as secrets (#30).
- `change-size`: `"warn"` now only warns, and whole deleted files are not counted (#30).
- `test-weakening` no longer flags conditional skips (`skipIf`, `skipUnless`, pytest's `skipif`), which skip for a stated reason such as a missing tool. Unconditional skips are still flagged. Found when the harness flagged one of its own tests.

## [0.3.0] - 2026-12-15

New checks for common AI slop, evals that prove the harness catches it, and safer config.

### Security

- A project's own `paths.protected` or `paths.forbidden` list used to replace the built-in one, so setting it could drop protection from files such as `.harness/config.toml` or `.env`. These lists now only grow.

### Added

- Evals for the harness itself (`python -m evals`, also run by the test suite): realistic slop it must catch, clean changes it must stay quiet on, and known gaps.
- `swallowed-error` check (warn): a handler that catches every error and does nothing. Narrow handlers, and handlers with a comment saying why, are left alone. Closes a known gap from the evals.
- `invented-import` check (warn): imports of project modules that do not exist, in Python and in JavaScript and TypeScript, resolved against the repository. Third-party packages are left to `harness deps`. Closes a known gap from the evals.

### Changed

- Path lists in config add to the defaults instead of replacing them; `!pattern` removes a default (not allowed for red-line lists). Previously, adding one entry to `debug_allow` silently dropped the built-in ones.
- `test-weakening` now flags assertions removed and not replaced even when no source code changed in the same commit, because agents often delete a failing assertion on its own. It counts across all test files in the change, so moving assertions between files is not flagged. Found by the first eval run.

## [0.2.0] - 2026-12-15

Phase 2: teams, quality gates, supply chain, platforms and standards packs.

### Security

- Protected and forbidden file checks now ignore case. Windows and macOS disks usually ignore case, so an agent writing `.Harness/Config.toml` or `AGENTS.MD` changed the protected file without the red line catching it.

### Added

- **Team mode:** `task start --worktree` gives each task its own branch, folder and slot (ports, database suffix, temp folder); `task finish`; `harness overlap`, which also runs before each push; shared-core files that need a person's `harness approve`; agents blocked from hand-editing lockfiles; `harness merge-check`; a once-per-session warning when team rules change on main; an active-agent limit; and an append-only decisions log (`harness decide`) that merges without conflicts.
- **Accountability:** commits made soon after agent activity get `AI-Assisted-By` and `Accountable-Human` trailers. Bot identities are recorded as `unknown` rather than named as accountable.
- **Quality gates:** `harness coverage` (diff coverage from Cobertura, JaCoCo or LCOV reports) and `harness mutate` (mutation testing on changed lines in a throwaway worktree).
- **Supply chain:** offline checks for unpinned, git or URL sourced dependencies and lockfile drift; `harness deps` blocks invented package names and warns on brand-new packages, with configurable registry mirrors.
- **Platforms:** `--format sarif` and `--format codequality`; `init --ci gitlab` and `init --ci azure`, which never edit an existing pipeline.
- **Standards packs:** `packs = [...]` in config and `init --pack`. The first pack, `uk-public-sector`, adds a guidance skill and accessibility, consent and transport security checks.
- `SECURITY.md`, `CONTRIBUTING.md` and this changelog.
- A guide for testers, and issue forms for wrong findings, missed problems and bugs. The check output links to the wrong-finding form.
- `harness doctor` checks for Git Bash on Windows, which Claude Code needs to run hooks.
- Install over SSH, using your GitHub key, so the private repository needs no token: `pip install "engineering-harness @ git+ssh://git@github.com/RyxnThompson/engineering-harness.git"`.
- Pipelines from `init --ci` install over SSH when a `HARNESS_SSH_KEY` secret (a read-only deploy key) is set, trusting only GitHub's published host keys.

### Changed

- Agent hooks fail open if the harness itself errors, so a harness bug cannot stop an agent; git hooks and CI still apply. Previously an unexpected error made Copilot deny every tool call.
- The CLI reports every user-fixable error as one line with exit code 2.

### Fixed

- Kiro hooks now work on Windows, where Kiro runs hook commands with cmd.exe, which has no `sh`.
- `harness merge-check` no longer fails on Windows when it cannot create a symlink for `node_modules`.

## [0.1.0] - 2026-12-15

Phase 1: the core.

### Added

- Deterministic checks: secrets, forbidden and protected files, change size, test weakening, markers without tickets, debug statements, `AGENTS.md` size.
- Runtime guardrails for agents: context budget warnings, loop detection, a stop guard, and high-risk path advice.
- Task state for handing work between sessions (`harness task`).
- Adapters for Claude Code, Kiro and GitHub Copilot; git pre-commit hook; GitHub Actions template.
- `harness init`, `doctor`, `explain` and `uninstall`, for new and existing projects.

[Unreleased]: https://github.com/RyxnThompson/engineering-harness/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/RyxnThompson/engineering-harness/releases/tag/v0.4.0
[0.3.0]: https://github.com/RyxnThompson/engineering-harness/releases/tag/v0.3.0
[0.2.0]: https://github.com/RyxnThompson/engineering-harness/releases/tag/v0.2.0
[0.1.0]: https://github.com/RyxnThompson/engineering-harness/commit/705f86a
