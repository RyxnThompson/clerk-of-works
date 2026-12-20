# Changelog

All notable changes. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/). Until 1.0, minor versions may change interfaces.

## [Unreleased]

### Fixed

- `AI-Assisted-By` no longer names the wrong model when `CLERK_MODEL` is set for a whole environment. The model now comes from the most specific source: one the agent's hook payload reports for its session, then one the commit message names in Claude Code's `Co-Authored-By: Claude <model> <noreply@anthropic.com>` line, and only then `CLERK_MODEL`. When `CLERK_MODEL` disagrees with the message, the commit hook prints a one-line note and records the message's model. With no model anywhere the trailer names the tool alone. A model name that is not one short line of plain characters is ignored, so it cannot add a trailer of its own (#240).

## [0.8.0] - 2026-12-20

### Added

- Secret detection now covers Anthropic, OpenAI, npm, SendGrid and Twilio key formats (#129).
- The clerk records each block and warning raised by the agent hooks before a tool runs, the commit hook and pre-push check in `.clerk/local/caught.jsonl`. It never records the secret or the line itself, and withholds a file name that looks like a secret. Commits get a `Clerk-Caught: <n> (<rules>)` line for the blocks raised by agent tool calls and the commit hook since the last commit that carried one, including commits written in the editor. `clerk init` now also installs a `commit-msg` git hook for this; run it again to get the hook. A failed commit does not use up the count, `git commit --amend` adds to the existing line, a rebase, cherry-pick or merge adds none, and a commit with an empty message is still aborted (#211).
- The commit hook now adds `Clerk-Checked: <version>` to every commit it sees, and `clerk check --base` can list the commits in a branch made without it (rule `unchecked-commit`). Off by default; turn it on with `[provenance] require_checked = "warn"` or `"block"` (#214).

### Changed

- `clerk mutate` appends a fail-fast flag (`-x`, `--failfast`, etc.) to auto-detected test commands so each mutant run stops at the first failure instead of running the full suite (#109).
- `clerk coverage` now fails, instead of warning, when a changed code file is missing from a coverage report that measures files of the same type in that exact folder, for example a file omitted in `.coveragerc`. It also warns when a change adds an `omit` or `exclude` entry to coverage settings (`.coveragerc`, coverage sections of `setup.cfg`, `tox.ini` or `pyproject.toml`, `.nycrc`, `.c8rc`, jest's `coveragePathIgnorePatterns`), and on a coverage exclusion marker (such as a no-cover pragma, `istanbul ignore` or `[ExcludeFromCodeCoverage]`) added on a changed line. A report older than the change can trigger the missing-file failure, so regenerate it first. With `diff-coverage = "off"` it reports nothing (#125).
- Commands that install or remove the clerk are no longer blocked before they run; that guard caused false blocks and is replaced by a required mode and `clerk doctor` checks (#199).
- Development tooling moved to uv and mise, and the documentation restructured as a published site (#201).
- The stop hook now tracks all local commits from the reflog (merge, cherry-pick, revert) instead of only `git commit` commands run through hooks (#73).

### Fixed

- `clerk init` and `clerk mutate` now detect `python3` correctly on systems where `python` is not on PATH (#108).
- `clerk doctor` reports `fix  hook launcher` when `.clerk/bin/hook` is not the one this clerk writes, instead of `ok` whenever it exists, and `clerk init` leaves alone a `.gitignore` whose own rules already ignore `.clerk/local/`, `.env` files and keys at the root and in folders (#137).
- `clerk task summary` counts AI-assisted commits after a squash merge, which moves the `AI-Assisted-By` line to where git no longer reads it as a trailer (#185).

### Security

- A branch is judged by its base branch's config in `clerk check --base`, `clerk scan --base` and `clerk coverage --base`, so a pull request cannot relax the rules CI judges it by. Git attributes (`binary`, `-diff`) that a change brings itself, and diff drivers, no longer hide its changed lines from `clerk check`; attributes already committed (on the base, or at `HEAD` for a commit) still apply. The new `policy-change` rule reports a branch that changes `.clerk/config.toml` or adds attributes that hide lines (#130).
- Secrets in files git cannot show as text are now caught. A file with a NUL byte or in UTF-16 was reported as "0 added lines" and passed at commit and in CI, and `clerk check --worktree` and `--all` skipped any file with a character that is not UTF-8. Such files are now read leniently: content that reads as text gets the full secret scan, and real binary data is scanned for the known key formats. A binary file longer than 5 MB gets a warning that only its start was scanned. `secrets_allow` is the exception for a binary file that is safe (#143).
- More files are protected from agents by default: `.claude/settings.local.json` (Claude Code merges it over the project settings, so it could switch the hooks off without appearing in a diff), `CLAUDE.md`, `.kiro/steering/**`, `.github/copilot-instructions.md`, `.mcp.json` and `.github/dependabot.yml`. Agents can still read them. If your agents maintain `CLAUDE.md` themselves, they will now be told to ask a person (#144).
- A branch can no longer clear its own findings by committing `.clerk/local/accepted.json`. `clerk check --base`, and any `clerk check` in CI, ignores a copy of that file that git tracks, and `policy-change` reports a branch that commits it. An untracked local file works as before (#207).

## [0.7.2] - 2026-12-17

### Added

- A guide to building the clerk into a solo or team workflow, with how this repository builds itself as a worked example: `docs/workflow.md` (#100).

### Fixed

- GitLab Code Quality fingerprints distinguish duplicate findings in the same file without using the line number, so they stay stable when code above shifts and duplicates are no longer collapsed (#85).
- Session state is saved atomically, so overlapping hook calls or a hook killed mid-write can no longer corrupt it, and a save that fails (for example on Windows when two hooks overlap) no longer turns a block into an allow (#88).

## [0.7.1] - 2026-12-16

### Fixed

- Pre-push and the session brief no longer report a conflict on a file the current branch did not change, such as another branch's stale `CHANGELOG.md`; `clerk team status` still shows it (#71).

## [0.7.0] - 2026-12-16

### Added

- `clerk check --verbose` lists which checks ran and which were skipped, with the reason for each. With `--format json`, the `ran` and `skipped` keys appear in the same JSON document.
- `clerk check` reports how much it examined, for example "20 checks passed (3 files, 42 added lines)". JSON output always includes `files_checked` and `lines_checked` (#38).
- When `clerk check --worktree` finds nothing uncommitted but the branch has commits ahead of the base, it says so and suggests `clerk check --base`, instead of reporting a pass on nothing. With `--format json`, the document includes `commits_ahead` and `hint` (#38).
- `clerk mutate` reports a breakdown of outcomes, for example "12 selected, 10 tested (6 killed, 3 survived, 1 timed out), 2 on untested lines". When a coverage report is present, mutants on lines the report marks as not run are skipped and listed by location; lines missing from the report are still tested (#43).
- Repositories that use pre-commit or prek: stack detection suggests `pre-commit run --all-files` as the lint command when no language-specific linter is found (#41). `clerk init` and `clerk doctor` print the exact `repo: local` block to add, with the `default_install_hook_types` line needed for all three hooks, and `doctor` reports when the clerk's hooks are in the config but not installed (#37).
- `clerk doctor` checks whether hooks can find the clerk, by running the hook launcher itself with a minimal environment, as a hook started without your shell's PATH would (#49).
- `clerk doctor` reports when `fetch.prune` is not set, since merged branches stay visible to team checks until pruned (#34).
- `clerk task status` hints when a task has progress notes but no features tracked (#44).
- The stop hook also checks work committed during the session, not only uncommitted changes. Only commits the agent made with `git commit` in that session are checked (including amends and a repository's first commit), so work pulled or merged from teammates is ignored (#63).
- In repositories that use tasks, the session brief shows the active task's next failing feature, and the stop hook gives one-off reminders to start a task and to log progress. The log reminder returns after new commits unless progress has been logged since (#63).

### Changed

- The hook launcher also looks for the clerk in mise's shims folder and in `~/.local/bin` (pipx and uv tool, including `clerk.exe` on Windows), so hooks work when the clerk isn't on a non-interactive PATH (#49). Kiro calls the clerk directly, so this doesn't apply there (#48).
- `clerk team status --fetch` prunes deleted remote branches, so squash-merged branches no longer show as active (#34).
- Scope overlap also compares the fixed folder part of scope patterns when one task's scope matches no files yet, so two tasks both declaring `src/payments/**` before either creates files are warned (#27).
- `clerk task finish` works for tasks started without `--worktree`, checks that the task exists, and only mentions the scope fence when one was cleared (#24).
- `clerk team merge-gate` names every merged branch in a failure, suggests `--pair` to narrow it down, and, when all branches merge but no test command is set, says the combined code was not tested (#28).
- Protected-paths blocks give more useful advice: commands the clerk can't classify (such as `python fix.py AGENTS.md`) suggest reading the file with the Read tool, `cat`, `grep` or `git show`; loops that mention protected files say how to read them instead; real writes still say to ask a human (#39).
- The engineering-workflow skill covers fresh repositories and review-only sessions (#44).
- Documentation:
  - install notes for Python 3.11 or newer, with routes for Ubuntu 22.04 and WSL, where the system Python is 3.10 (#36);
  - the AGENTS.md template says to commit `.clerk/state/` on the task branch, and that `.clerk/local/` stays per-machine (#40);
  - the README describes the layers honestly: agent hooks give early feedback and fail open, CI is the enforcement layer, and Kiro Crew fails closed (#45);
  - the configuration reference documents the scope fence (#42);
  - clearer notes on AI-trailer counting, git versions and `allow-secret` placeholders (#25).

### Fixed

- `clerk mutate` and `clerk team merge-gate` stop the whole test process tree when a run times out or you press Ctrl+C, instead of leaving child processes running (#57).
- Scope overlap read an old merged task's scope instead of the branch's own when both were present on the same branch (#29).
- Task summary line counts were wrong under non-English git locales; `git diff --numstat` replaces `--shortstat` (#27).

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
- [Try it in 10 minutes](docs/tutorials/try-it-in-10-minutes.md): install, see a bad commit stopped, deal with a wrong finding, use an agent and add the pipeline.
- The GitHub workflow from `clerk init --ci github` runs [zizmor](https://docs.zizmor.sh) on the workflow files a change touches, catching injection, leaked credentials and unpinned actions. Existing workflows are not checked, so they never block a team. Semgrep is now pinned there too.

### Changed

- The code reader handles quotes nested in string templates (`"${join(", ", x)}"`, `"#{h["k"]}"`) in Terraform, JavaScript, Ruby and other languages, so a brace after such a string is no longer misread.
- Default test paths cover every common language and build layout: nested `tests/` and `test/` folders (including Maven and Gradle's `src/test`), `spec/`, and test file names for Java, Kotlin, Scala, C#, PHP, Ruby, Dart and Swift. Rules that skip or judge tests now see them.
- `debug-statements` ignores text in strings, docstrings and comments, in every language.
- Rule explanations (`clerk explain`) for `swallowed-error`, `invented-import`, `unused-code` and `debug-statements` describe every language they cover, and say why Rust and Scala are not checked for swallowed errors.
- `swallowed-error` in brace languages only flags catches that take every error, as it always did in Python. An empty `catch (IOException e) {}` is a choice, common in tests; an empty `catch (Exception e) {}` is still flagged. Over the okio project this cut 84 findings to the one real one.
- The GitLab and Azure DevOps pipeline templates pin Semgrep, as the GitHub one does.
- Docs brought up to date after a full review: the runtime-guard rules and `clerk accept` in the configuration guide, new guardrails for testers to try, and current eval numbers.

### Security

- **Red lines can no longer be accepted with `clerk accept` or a `Clerk-Accepted` trailer.** An independent review showed an agent could get git to write the trailer itself (`git -c trailer.<x>.key=Clerk-Accepted`) and pass a secret through CI, which cannot tell who wrote a trailer. Exceptions to red lines now always show in the change: a `clerk:allow-secret` comment, or the new `[paths] secrets_allow` and existing `forbidden_allow` lists in the protected config. An acceptance for any other rule now counts only for the rule it names. This changes behaviour: a secret accepted the old way now blocks.
- Agents can no longer get round the guardrails with shell commands. Protected files and the scope fence now apply to redirects, `tee`, `cp`, `mv`, `rm`, `sed -i`, `git rm` and `find -delete`, including after `cd`, inside `sh -c`, behind `sudo` or `env`, and without spaces (`echo x >file`). Removing a folder counts as touching the protected files in it. Any command that is not read-only and names a protected file is blocked, by word, quoted fragment or wildcard, and text fed to a shell (`| sh`, `eval`, `<<<`, heredocs) is checked as code. Patches given to `apply_patch` or `git apply` are read for the files they change.
- When an agent's shell was in a subfolder, the hooks loaded no config: protected files and the scope fence were silently off. The project root is now the top of the git repository, from any folder, including inside `.git`, and a nested `.clerk/config.toml` cannot replace the project's.
- A secret in a file whose name git quotes (accents, quote marks) was not scanned at commit or in CI, and its lines could be reported against another file. Quoted names are now read correctly.
- Agents cannot redirect git hooks with `core.hooksPath`, skip hooks with any abbreviation of `--no-verify` or a `-n` cluster, force-push a protected branch (including the current one with no refspec), run `clerk accept`, `clerk uninstall` or `clerk task scope` by any spelling, set or reset a task's scope, or write a `Clerk-Accepted` trailer through any tool.
- The install check covers `uv pip`, `pdm`, `pipenv`, `bun`, `cargo install`, and tools that download and run a package (`npx`, `uvx`, `pipx`, `pnpm dlx`, `yarn dlx`, `bunx`), sees through `sudo` and `sh -c`, checks scoped npm packages, which it used to skip, and reads packages after options such as `--platform`, `--with` and `--from`. Local wheels and archives are not looked up.
- Notebook edits are guarded like other writes.
- File names are passed after `--` to Semgrep and git, so a file named like an option stays a file.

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

- **Renamed from engineering-harness to Clerk of Works.** The package is `clerk-of-works`, the command is `clerk` (it no longer clashes with Harness.io's `harness` command), the Python module is `clerk_of_works`, the folder is `.clerk/`, environment variables start `CLERK_`, the secret marker is `clerk:allow-secret` and the trailer is `Clerk-Accepted`. To upgrade a project, see [Upgrading from engineering-harness](docs/how-to/upgrade-from-engineering-harness.md).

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

[Unreleased]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.7.2...v0.8.0
[0.7.2]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/RyxnThompson/clerk-of-works/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/RyxnThompson/clerk-of-works/releases/tag/v0.4.0
[0.3.0]: https://github.com/RyxnThompson/clerk-of-works/commit/4f827eb
[0.2.0]: https://github.com/RyxnThompson/clerk-of-works/commit/2d3d20e
[0.1.0]: https://github.com/RyxnThompson/clerk-of-works/commit/705f86a
