# Changelog

All notable changes. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/). Until 1.0, minor versions may change interfaces.

## [Unreleased]

### Added

- `clerk check --verbose` lists which checks ran and which were skipped (with reasons). With `--format json`, the `ran` and `skipped` keys appear in the same JSON document.

### Changed

- The engineering-workflow skill tells agents to run `clerk check --base <main branch>` before saying a task is done if they committed during it, since `--worktree` only sees uncommitted changes (#38).
- Stack detection recognises `.pre-commit-config.yaml` and reports `prek` or `pre-commit` as the lint runner when no language-specific linter was found (#41).
- `clerk init` and `clerk doctor` print the exact `repo: local` YAML block to paste into `.pre-commit-config.yaml` when it exists but has no clerk hooks (#37).
- `clerk mutate` now reports a breakdown of outcomes: killed, survived, timed out, errored and untested lines. When a coverage report is present, mutations on lines no test covers are skipped and reported separately (#43).
- `clerk task status` shows a hint when a task has no features tracked, suggesting `clerk task feature <id> add` (#44).
- The engineering-workflow skill handles fresh repos and review-only sessions: step 1 now branches on whether a task exists (#44).
- `clerk check` summary now includes file and line counts (e.g. "5 checks passed (3 files, 42 lines)"). JSON output includes `files_checked` and `lines_checked` keys (#38).
- When `clerk check --worktree` finds nothing uncommitted but the branch has commits ahead of the base, the output suggests `clerk check --base` instead of silently reporting zero checks (#38).
- The protected-paths guard now names the blocked command and suggests read-only alternatives (Read tool, `cat`, `grep`, `git show`) instead of a generic message (#39).
- Install documentation now notes that Python 3.11 or newer is required, with workarounds for Ubuntu 22.04 and WSL where the system Python is 3.10 (#36).
- AGENTS.md template and `clerk init` output clarify that `.clerk/state/` should be committed on the task branch, while `.clerk/local/` is per-machine and gitignored (#40).
- README agent-support table no longer says "Always on"; it now explains that agent hooks are early feedback and best effort, CI is the enforcement layer, and Kiro Crew is an exception that fails closed (#45).
- Configuration reference documents the scope fence: what it allows, what it blocks, and how to widen it (#42).
- `clerk team status --fetch` now prunes deleted remote branches, so squash-merged branches no longer appear as active in clones that do not set `fetch.prune`.
- `clerk doctor` reports when `fetch.prune` is not set, with the command to enable it.
- Scope overlap detection now compares fixed folder prefixes when no tracked files match either scope, so two tasks declaring `src/payments/**` before either creates any files are warned.
- `clerk task finish` validates that the task id exists (worktree, state directory or scope) before proceeding, and only reports "scope fence cleared" when one was actually set.
- `clerk team merge-gate` now names every merged branch in each failure message and appends a `--pair` hint, so the user can narrow down which combination broke.
- When all branches merge cleanly but no gate command is configured, the merge gate's warning now says the combined code was not tested, instead of only "no test command found".
- Documentation now clarifies AI-trailer counting, locale independence of line counts, and the minimum git version for merge-tree.

- The stop hook now checks only the session's own committed changes (filtered by `--author`), so a `git pull` or merge from another developer does not trigger blocking findings.
- The session brief shows the active task's first failing feature from structured data instead of parsing display strings.
- The log reminder now keys on HEAD and re-triggers after new commits, instead of firing once per session.
- Session head is recorded on the first pre-tool hook rather than post-tool, so the stop hook's commit range is accurate even when the first tool call makes a commit.
- Clerk command detection uses the shell parser (`shell.commands()`) instead of a regex, correctly handling quoting and compound commands.

### Fixed

- The hook launcher now finds `clerk` in mise shims (`~/.local/share/mise/shims/`) and pipx/uv-tool (`~/.local/bin/`) when it is not on the non-interactive PATH (#49).
- `clerk doctor` probes the actual launcher script in a minimal environment to report whether hooks can find clerk, rather than mirroring the search in Python.
- Scope overlap read an old merged task's scope instead of the branch's own when both existed on the same ref (#29).
- Task summary line counts were wrong under non-English git locales; `--numstat` is now used instead of `--stat`.

## [0.6.0] - 2026-12-16

### Added

- The hook launcher finds `clerk` in the project's `.venv` (on Linux, macOS and Windows) when it is not on PATH, so git hooks work from an IDE without the virtual environment active.
- **Team awareness across branches.** `clerk team status` shows every active branch (unmerged, not stale, not a bot branch, not already squash-merged), pairwise merge conflicts detected with `git merge-tree` (Git 2.38+, falling back to file overlap on older Git), shared-core changes that affect other branches, and task progress from committed state. Add `--fetch` to fetch first, `--json` for machine-readable output.
- **Session brief.** When an agent session starts, the first post-tool hook injects a one-off summary of active branches, conflicts and shared-core changes into the agent's context.
- **Unpushed work warning.** The stop hook warns (once per session, re-triggered by new commits) when the branch has unpushed commits that teammates will not see.
- **Task summary for CI.** `clerk task summary` writes a Markdown summary of task progress, attribution and accepted findings; run it in CI to add it to the job summary. Pipeline templates include the summary step for GitHub (`$GITHUB_STEP_SUMMARY`), Azure (`##vso[task.uploadsummary]`) and GitLab (collapsible section). When a task id is given, decisions are filtered to that task.
- **Multi-branch evals.** A new `multi-branch` eval kind creates multiple branches in a temporary repository and runs pairwise conflict and shared-core detection, so the conflict engine is covered by the same eval harness as single-change rules.
- **Full merge gate.** `clerk team merge-gate` merges all active branches sequentially onto base and runs the gate commands, catching semantic conflicts where pairwise merges succeed but tests fail. Use `--pair A B` to test a specific pair.
- Committed scope: `clerk task start --scope` and `clerk task scope` now write `scope.json` to `.clerk/state/<id>/`, so teammates on other machines can check for scope overlap.

### Changed

- The default `[team] pre_push` is now `["conflicts", "shared-core"]` instead of `["overlap"]`. Existing projects that relied on overlap running by default before each push should add `"overlap"` to their `[team] pre_push` list. `overlap` is still available as a command and a pre-push option.
- New configuration keys under `[team]`: `stale_days` (14), `ignore_branches` (dependabot and renovate by default), `max_conflict_branches` (20).
- New check severities: `conflict` (warn), `conflict-unchecked` (warn) and `shared-core-change` (warn).
- `resolve_base` now follows the current branch's upstream remote (falling back to `origin`), so a branch tracking `upstream/main` resolves base there instead of hardcoding `origin`.

### Security

- Agents cannot write `.venv/bin/clerk` or `.venv/Scripts/clerk(.exe)`: a fake one there would have switched every hook off once the launcher fell back to it.
- A NUL character anywhere in a tool call is blocked, including inside nested fields such as a multi-edit's list of edits. The earlier check could never fire, and its first fix only looked at top-level fields.

### Fixed

- Triple-quoted strings are masked again in Java, C# and Dart (and Dart's `'''`), so a text block holding an unbalanced brace no longer throws off where functions end.
- Git commands time out instead of hanging. A timeout is reported as a normal git error, or as no output where the caller asked not to fail, so CI shows a clear message instead of a traceback; slow trailers no longer fail a commit, and a slow merge is a merge-gate finding.
- `clerk task finish` explains that it applies only to tasks started with `--worktree`.
- Coverage with no executable lines no longer divides by zero, and JUnit output escapes every field.

## [0.5.0] - 2026-12-15

Published on PyPI. Code quality checks in every common language and Terraform, stronger enforcement, and guardrails hardened after an independent review. One behaviour change: red lines can no longer be accepted by commit trailer (see Security).

### Added

- **Install from PyPI:** `pip install clerk-of-works`. Each GitHub release is published by trusted publishing, with no stored password or token, and the version must match the tag. The update notice suggests `pip install --upgrade clerk-of-works` for PyPI installs. Pipeline templates install from PyPI.

- **Terraform support.** Registry modules and providers need a `version`, git modules a `?ref=`, and adding providers must update `.terraform.lock.hcl`. `clerk deps` checks modules and providers exist on the Terraform Registry (`[deps] terraform_registry` for a mirror). A local module `source` must exist, unused variables and locals are flagged on branches, `.terraform/` folders join state files as forbidden, commented-out resources and duplicated blocks are caught, `*.tftest.hcl` files count as tests, and Terraform projects get `terraform test` and `terraform fmt` or `tflint` as their commands. `clerk doctor` recognises tflint, Checkov, tfsec, Trivy and terrascan in pipelines. Function rules do not apply: Terraform has no functions.

- **Code quality checks in every common language.** A small reader finds functions in C, C++, C#, Dart, Go, Java, JavaScript, Kotlin, PHP, Python, Ruby, Rust, Scala, Swift and TypeScript, using only the standard library. On it, `complexity` now covers every language, and three new rules warn on new or changed functions: `long-function` (over 60 lines of code), `deep-nesting` (control blocks over 4 deep) and `many-parameters` (over 5). Limits are `[limits] function_lines`, `nesting` and `parameters`.
- `unused-code` covers private definitions in every language: unexported Go names, non-exported JavaScript and TypeScript, `private` members in Java, Kotlin, C#, PHP, Scala and Swift, non-`pub` Rust items, `static` C functions and Ruby methods under `private`.
- `swallowed-error` covers Go (`if err != nil {}`), Ruby (bare `rescue`, `rescue nil`), PHP, Dart, Swift and C++.
- `invented-import` covers Go (`go.mod`), Java, Kotlin and Scala (declared packages), C# (declared namespaces), PHP (PSR-4 in `composer.json` and `__DIR__` includes), Ruby `require_relative`, Rust `mod` and C/C++ quoted includes.

- `untested-change` warns when a change adds 20 or more lines of code outside tests and changes no test file (`[limits] untested_lines`, `[paths] tests_optional`).
- `commented-out-code` warns on two or more comment lines in a row that read as code, in any common language. Prose, doc comments and examples are left alone.
- `[checks] ci_fail_on`: with `"warn"`, warnings fail pull requests in CI for the lines they add, while commits stay gentle. New projects get it from `clerk init`; existing projects are unchanged. CI is recognised on GitHub, GitLab, Bitbucket, CircleCI, Azure Pipelines, Jenkins and TeamCity.
- Pipeline templates carry the project's detected lint command, and `clerk doctor` warns when no pipeline runs a linter or type checker.
- Docs for proxies and TLS inspection, and the runtime guards are documented as early feedback with the commit hook and CI as the boundary, including the gap between check and write.

### Changed

- The code reader handles quotes nested in string templates (`"${join(", ", x)}"`, `"#{h["k"]}"`) in Terraform, JavaScript, Ruby and other languages, so a brace after such a string is no longer misread.

- Default test paths cover every common language and build layout: nested `tests/` and `test/` folders (including Maven and Gradle's `src/test`), `spec/`, and test file names for Java, Kotlin, Scala, C#, PHP, Ruby, Dart and Swift. Rules that skip or judge tests now see them.
- `debug-statements` ignores text in strings, docstrings and comments, in every language.
- Rule explanations (`clerk explain`) for `swallowed-error`, `invented-import`, `unused-code` and `debug-statements` describe every language they cover, and say why Rust and Scala are not checked for swallowed errors.
- `swallowed-error` in brace languages only flags catches that take every error, as it always did in Python. An empty `catch (IOException e) {}` is a choice, common in tests; an empty `catch (Exception e) {}` is still flagged. Over the okio project this cut 84 findings to the one real one.

### Security

- **Red lines can no longer be accepted with `clerk accept` or a `Clerk-Accepted` trailer.** An independent review showed an agent could get git to write the trailer itself (`git -c trailer.<x>.key=Clerk-Accepted`) and pass a secret through CI, which cannot tell who wrote a trailer. Exceptions to red lines now always show in the change: a `clerk:allow-secret` comment, or the new `[paths] secrets_allow` and existing `forbidden_allow` lists in the protected config. An acceptance for any other rule now counts only for the rule it names. This changes behaviour: a secret accepted the old way now blocks.
- Agents can no longer get round the guardrails with shell commands. Protected files and the scope fence now apply to redirects, `tee`, `cp`, `mv`, `rm`, `sed -i`, `git rm` and `find -delete`, including after `cd`, inside `sh -c`, behind `sudo` or `env`, and without spaces (`echo x >file`). Removing a folder counts as touching the protected files in it. Any command that is not read-only and names a protected file is blocked, by word, quoted fragment or wildcard, and text fed to a shell (`| sh`, `eval`, `<<<`, heredocs) is checked as code. Patches given to `apply_patch` or `git apply` are read for the files they change.
- When an agent's shell was in a subfolder, the hooks loaded no config: protected files and the scope fence were silently off. The project root is now the top of the git repository, from any folder, including inside `.git`, and a nested `.clerk/config.toml` cannot replace the project's.
- A secret in a file whose name git quotes (accents, quote marks) was not scanned at commit or in CI, and its lines could be reported against another file. Quoted names are now read correctly.
- Agents cannot redirect git hooks with `core.hooksPath`, skip hooks with any abbreviation of `--no-verify` or a `-n` cluster, force-push a protected branch (including the current one with no refspec), run `clerk accept`, `clerk uninstall` or `clerk task scope` by any spelling, set or reset a task's scope, or write a `Clerk-Accepted` trailer through any tool.
- The install check covers `uv pip`, `pdm`, `pipenv`, `bun`, `cargo install`, and tools that download and run a package (`npx`, `uvx`, `pipx`, `pnpm dlx`, `yarn dlx`, `bunx`), sees through `sudo` and `sh -c`, checks scoped npm packages, which it used to skip, and reads packages after options such as `--platform`, `--with` and `--from`. Local wheels and archives are not looked up.
- Notebook edits are guarded like other writes.
- File names are passed after `--` to Semgrep and git, so a file named like an option stays a file.

### Added

- [Try it in 10 minutes](docs/quickstart.md): install, see a bad commit stopped, deal with a wrong finding, use an agent and add the pipeline.
- The GitHub workflow from `clerk init --ci github` runs [zizmor](https://docs.zizmor.sh) on the workflow files a change touches, catching injection, leaked credentials and unpinned actions. Existing workflows are not checked, so they never block a team. Semgrep is now pinned there too.

### Changed

- The GitLab and Azure DevOps pipeline templates pin Semgrep, as the GitHub one does.
- Docs brought up to date after a full review: the runtime-guard rules and `clerk accept` in the configuration guide, new guardrails for testers to try, and current eval numbers.

### Fixed

- Reading was blocked: an agent could not read `AGENTS.md`, the config, CI files, files outside its task's scope, or library code outside the project. Only tools that write are guarded now.
- The scope fence no longer blocks git-ignored paths such as `dist/` or `node_modules/`, or a filtered `find -delete`.
- `clerk` commands run from a subfolder use the project's config, not the defaults.
- A setting of the wrong type, or `packs` that is not a list, now warns and keeps the default instead of crashing the hook.
- Fewer false alarms, found by running the clerk over requests, flask, express and fastapi: example credentials in URLs, password hashes, sample secrets and JWTs in documentation, tests that raise and catch an error on purpose, and printing in `examples/` and `docs/`.
- Six secret patterns that the false-alarm work had quietened too far are caught again: passwords in URLs with digits, keys named `hash`, every match on a line, `.txt` files and lines split by a form feed.
- A `try` block holding a conditional `raise` no longer hides a swallowed error.
- A file path containing ` b/` in a diff header is read from the `+++` line, not guessed.
- Leftover "Engineering clerk" wording from the rename in generated files, templates and `clerk init`'s suggested commit message.

## [0.4.0] - 2026-12-15

First public release, under a new name. Runtime guards while agents work, security and code shape checks, one-off audited exceptions, update notices and safer pipeline templates.

### Changed

- **Renamed from engineering-harness to Clerk of Works.** The package is `clerk-of-works`, the command is `clerk` (it no longer clashes with Harness.io's `harness` command), the Python module is `clerk_of_works`, the folder is `.clerk/`, environment variables start `CLERK_`, the secret marker is `clerk:allow-secret` and the trailer is `Clerk-Accepted`. To upgrade a project, see [Upgrading from engineering-harness](docs/getting-started.md#upgrading-from-engineering-harness).

### Security

- The GitHub workflow template no longer pastes `github.base_ref` and `github.event_name` into shell commands. They now reach the shell as environment variables, so a crafted branch name cannot inject commands. Found by running `clerk scan` on the clerk's own CI. Teams can regenerate their workflow with `clerk init --ci`.
- The GitHub workflow template's checkout no longer saves the job's token in git config, where later steps could read it, and a new push cancels the older run. Found with [zizmor](https://docs.zizmor.sh), which now checks the clerk's own workflows in CI.

### Added

- Update notice, like pip's: when a newer release is tagged on the repository the clerk was installed from, commands say so with the command to update. Checked at most daily in the background; off in CI, hooks and pipes, or with `CLERK_NO_UPDATE_CHECK=1`. `clerk doctor` shows it too.
- `clerk accept <id> --reason`: a person can let the next commit past one wrong finding. It is recorded as a `Clerk-Accepted` trailer, and CI honours it (#30).
- Runtime guards in the agent hooks: package installs checked against the registry before they run, a once-per-session notice for untrusted web and MCP content, a names-only notice for credentials in the environment, a test retry budget (`retry-budget`), and a scope fence for writes outside the project or outside a task's `--scope` (`scope-fence`).
- `clerk task start --scope` and `clerk task scope` (people only).
- `[checks] fail_on` and `clerk check --strict`: warnings can fail commits, CI and the agent's stop guard, not just blocking findings.
- `clerk scan`: security analysis of changed code with Semgrep's OWASP rules (telemetry off), reported like any other check. High-severity findings block. A scan that cannot run is a visible warning. The pipeline templates run it.
- Code shape checks (warn): `complexity` (Python, scored exactly as ruff's C901), `duplication` (6+ added lines repeating existing code, any language) and `unused-code` (new Python functions and classes nothing refers to, on whole branches only).
- `--format junit` for Jenkins and other CI systems that display JUnit results.
- Packs can declare red lines. The `uk-public-sector` pack makes missing alt text and missing page language red lines that projects using it cannot switch off, as the research design intended for accessibility.

### Fixed

- Secrets: key names are matched by how they end, so `tokenUrl` and `clientSecretEnv` are no longer flagged and prefixed keys such as `DB_PASSWORD` now are. `$(env:...)` substitutions, environment variable names and plain URLs are not treated as secrets (#30).
- `change-size`: `"warn"` now only warns, and whole deleted files are not counted (#30).
- `test-weakening` no longer flags conditional skips (`skipIf`, `skipUnless`, pytest's `skipif`), which skip for a stated reason such as a missing tool. Unconditional skips are still flagged. Found when the clerk flagged one of its own tests.

## [0.3.0] - 2026-12-15

New checks for common AI slop, evals that prove the clerk catches it, and safer config.

### Security

- A project's own `paths.protected` or `paths.forbidden` list used to replace the built-in one, so setting it could drop protection from files such as `.clerk/config.toml` or `.env`. These lists now only grow.

### Added

- Evals for the clerk itself (`python -m evals`, also run by the test suite): realistic slop it must catch, clean changes it must stay quiet on, and known gaps.
- `swallowed-error` check (warn): a handler that catches every error and does nothing. Narrow handlers, and handlers with a comment saying why, are left alone. Closes a known gap from the evals.
- `invented-import` check (warn): imports of project modules that do not exist, in Python and in JavaScript and TypeScript, resolved against the repository. Third-party packages are left to `clerk deps`. Closes a known gap from the evals.

### Changed

- Path lists in config add to the defaults instead of replacing them; `!pattern` removes a default (not allowed for red-line lists). Previously, adding one entry to `debug_allow` silently dropped the built-in ones.
- `test-weakening` now flags assertions removed and not replaced even when no source code changed in the same commit, because agents often delete a failing assertion on its own. It counts across all test files in the change, so moving assertions between files is not flagged. Found by the first eval run.

## [0.2.0] - 2026-12-15

Phase 2: teams, quality gates, supply chain, platforms and standards packs.

### Security

- Protected and forbidden file checks now ignore case. Windows and macOS disks usually ignore case, so an agent writing `.Clerk/Config.toml` or `AGENTS.MD` changed the protected file without the red line catching it.

### Added

- **Team mode:** `task start --worktree` gives each task its own branch, folder and slot (ports, database suffix, temp folder); `task finish`; `clerk overlap`, which also runs before each push; shared-core files that need a person's `clerk approve`; agents blocked from hand-editing lockfiles; `clerk merge-check`; a once-per-session warning when team rules change on main; an active-agent limit; and an append-only decisions log (`clerk decide`) that merges without conflicts.
- **Accountability:** commits made soon after agent activity get `AI-Assisted-By` and `Accountable-Human` trailers. Bot identities are recorded as `unknown` rather than named as accountable.
- **Quality gates:** `clerk coverage` (diff coverage from Cobertura, JaCoCo or LCOV reports) and `clerk mutate` (mutation testing on changed lines in a throwaway worktree).
- **Supply chain:** offline checks for unpinned, git or URL sourced dependencies and lockfile drift; `clerk deps` blocks invented package names and warns on brand-new packages, with configurable registry mirrors.
- **Platforms:** `--format sarif` and `--format codequality`; `init --ci gitlab` and `init --ci azure`, which never edit an existing pipeline.
- **Standards packs:** `packs = [...]` in config and `init --pack`. The first pack, `uk-public-sector`, adds a guidance skill and accessibility, consent and transport security checks.
- `SECURITY.md`, `CONTRIBUTING.md` and this changelog.
- A guide for testers, and issue forms for wrong findings, missed problems and bugs. The check output links to the wrong-finding form.
- `clerk doctor` checks for Git Bash on Windows, which Claude Code needs to run hooks.
- Install over SSH, using your GitHub key, so the private repository needs no token: `pip install "clerk-of-works @ git+ssh://git@github.com/RyxnThompson/clerk-of-works.git"`.
- Pipelines from `init --ci` install over SSH when a `CLERK_SSH_KEY` secret (a read-only deploy key) is set, trusting only GitHub's published host keys.

### Changed

- Agent hooks fail open if the clerk itself errors, so a clerk bug cannot stop an agent; git hooks and CI still apply. Previously an unexpected error made Copilot deny every tool call.
- The CLI reports every user-fixable error as one line with exit code 2.

### Fixed

- Kiro hooks now work on Windows, where Kiro runs hook commands with cmd.exe, which has no `sh`.
- `clerk merge-check` no longer fails on Windows when it cannot create a symlink for `node_modules`.

## [0.1.0] - 2026-12-15

Phase 1: the core.

### Added

- Deterministic checks: secrets, forbidden and protected files, change size, test weakening, markers without tickets, debug statements, `AGENTS.md` size.
- Runtime guardrails for agents: context budget warnings, loop detection, a stop guard, and high-risk path advice.
- Task state for handing work between sessions (`clerk task`).
- Adapters for Claude Code, Kiro and GitHub Copilot; git pre-commit hook; GitHub Actions template.
- `clerk init`, `doctor`, `explain` and `uninstall`, for new and existing projects.

[Unreleased]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/RyxnThompson/clerk-of-works/releases/tag/v0.4.0
[0.3.0]: https://github.com/RyxnThompson/clerk-of-works/commit/4f827eb
[0.2.0]: https://github.com/RyxnThompson/clerk-of-works/commit/2d3d20e
[0.1.0]: https://github.com/RyxnThompson/clerk-of-works/commit/705f86a
