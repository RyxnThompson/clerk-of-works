# Design

This page records the decisions the code implements. [architecture.md](architecture.md) shows how the parts fit together, and [evidence.md](evidence.md) the research behind the defaults.

## Principles

1. **The agent proposes, the clerk verifies.** No gate depends on a model judging its own work.
2. **Portable core, thin adapters.** Rules and checks are written once. Adapters only route agent events to `clerk hook`.
3. **Degrade gracefully.** Where an agent cannot block, the same checks run at commit (git hook) and merge (CI).
4. **Bring your own pipeline.** Plain exit codes and JSON output fit any CI.
5. **Explain every block.** Each finding names the rule, the location and the fix.
6. **Red lines do not move.** `secrets`, `forbidden-files`, `protected-paths` and `hook-bypass` always block.
7. **Language agnostic.** Quality checks work in every common language: C, C++, C#, Dart, Go, Java, JavaScript, Kotlin, PHP, Python, Ruby, Rust, Scala, Swift and TypeScript, and Terraform for infrastructure. A check that cannot cover a language says so in its description, and a new check is not finished until it covers them or explains why it cannot.

## Layers

Core checks and guardrails, thin adapters per agent, and three enforcement points: agent hooks, git hooks and CI. See [architecture.md](architecture.md) for the diagram and module map.

## Runtime guardrails

| Event | Guardrail | Behaviour |
| --- | --- | --- |
| Before a tool runs | Protected paths, forbidden files, secrets in written content | Block (exit 2, reason on stderr) |
| Before a tool runs | Hook bypass (`--no-verify`, force push to main), shell writes to protected files | Block |
| Before a tool runs | Shared-core file without a person's approval, hand-edited lockfile, agent running `clerk approve` | Block |
| Before a tool runs | Same tool call repeated 3 times in the last 20 | Block once, then reset |
| After a tool runs | Context budget at 50%, 70%, 85% of the window | One message per level |
| After a tool runs | Write to a configured high-risk path | One note per file per session |
| After a tool runs | `AGENTS.md`, clerk config or ADRs changed on main since the session began (checked every 20 calls) | One note per session: reload and rebase |
| Agent tries to stop | Blocking checks on uncommitted work | Refuse to stop, up to 3 times, then report what is outstanding |

Context usage comes from the agent's transcript when it reports token usage (Claude Code does); otherwise it is estimated from tool traffic at about four characters per token plus a fixed baseline.

## Setup behaviour

- `init` builds a plan of file actions first, so `--dry-run` shows every change.
- Files the user wrote are never overwritten: `AGENTS.md` and `CLAUDE.md` get a marked section appended, Claude Code settings are merged, and existing git, husky or pre-commit hooks are extended or left with a one-line instruction.
- Agent hooks and the git hook call `.clerk/bin/hook`, a small launcher. If the clerk is not installed it says so and lets work continue, so a teammate is never locked out; CI still enforces the checks.
- Re-running `init` is safe: it skips what is current and upgrades older clerk files.
- `uninstall` removes hooks and generated files but keeps `AGENTS.md`, config and task state.

## Adapter notes

- **Claude Code:** blocking uses exit code 2; advice after a tool call is returned as `additionalContext`. `CLAUDE.md` imports `AGENTS.md`.
- **Kiro:** reads `AGENTS.md` natively. Hooks use the documented `version`/`hooks`/`trigger`/`action` schema. Kiro's current docs say exit code 2 from a pre-tool command blocks the tool (the clerk blocks with 2), and that stdout from a successful command is added to the agent's context. Kiro runs hook commands with `/bin/sh` on macOS and Linux but cmd.exe on Windows, so the hook calls `clerk hook ... --agent kiro` directly rather than the `sh` launcher. If the clerk is not installed, that fails with a code other than 2, which does not block. Older Kiro builds blocked on any non-zero exit; on those, a missing install would block every tool. Kiro does not document its stdin payload fields, so `hooks.normalise` accepts several common field names. **To verify in a live Kiro session before pilots.**
- **GitHub Copilot:** uses camelCase repository hooks (`preToolUse`, `postToolUse`, `agentStop`). Decisions go back as JSON on stdout: `permissionDecision: "deny"` with a reason, `additionalContext`, and `decision: "block"` for stop. Copilot also runs hooks from `.claude/settings.json`, so the Claude hook command falls back to the current directory when `CLAUDE_PROJECT_DIR` is not set, and the hook handler recognises the same tool call arriving through both configs and counts it once. The launcher prints `{}` for Copilot when the clerk is missing, so a missing install never blocks every tool. PowerShell commands are provided for Windows but are untested.
- **Agents without hooks:** covered by the git pre-commit hook and CI.

## Token efficiency

| Lever | Implementation |
| --- | --- |
| Checks in code, not the model | Every check is a script; a pass prints one line |
| Stable context prefix | Adapters write static files only; nothing changing is injected at the start of context |
| Load detail on demand | Workflow lives in an Agent Skill; `AGENTS.md` stays short and `agents-md-size` warns above 100 lines |
| Do not over-compress | Findings drop noise but always keep file, line, rule and fix, so agents do not need to rerun commands |
| Quiet by default | Hooks print nothing when all is well; context warnings fire once per level |

## Hosting platforms

Everything above runs on plain git, so it behaves the same on GitHub, GitLab, Azure DevOps, Bitbucket or a self-hosted server. Platform-specific code is limited to output formats (SARIF; GitLab Code Quality, a subset of the CodeClimate format, with fingerprints that ignore line shifts) and pipeline templates. `init --ci` never edits an existing pipeline: it writes a separate file and says how to include it.

## Quality gates

`clerk coverage` reads the report the project's own test tool writes (Cobertura, JaCoCo or LCOV, parsed with the standard library) and measures diff coverage: the share of executable lines the change adds that the tests run. Old code never blocks a change, and a healthy overall number cannot hide an untested new feature. Report paths are matched on their endings, so absolute, package and source-root paths all work. Code files missing from the report are flagged separately, because a file no test loads is usually not listed at all.

`clerk mutate` mutates only the lines a branch adds, one operator flip per line first for breadth, spread across files, capped at `max_mutants`. Comparisons need spaces either side, so generics and arrows are left alone, and strings, docstrings and comments are blanked first (Python through `tokenize`, other languages by line and block-comment masking). Mutants live in a throwaway detached worktree, so the developer's files are never touched; each run gets a timeout of three times the clean test run, and a hang counts as caught. Survivors are warnings by default, as at Google. Running it on its own code found two real gaps in this repository's tests.

Dependency checks read manifests in the diff (package.json, requirements files, pyproject.toml, Cargo.toml, go.mod). Offline checks run on every commit: unpinned versions, git, URL or path sources, and a lockfile that did not change with its manifest. `clerk deps` is the one online command: it looks each new registry dependency up with the standard library's HTTP client, blocks names that do not exist (the main defence against invented package names) and warns on packages first published within `min_age_days`, since a squatted name is usually new. Registry URLs are configurable for mirrors. A network failure warns rather than blocks.

## Standards packs

A pack is a folder in `src/clerk_of_works/packs/` with a `pack.toml` of settings and a `SKILL.md` of guidance. Settings merge between the defaults and the project's config, so a project can always loosen or tighten a pack (red lines excepted). Pack checks ship switched off and read only added lines, so existing pages never block a change; they are narrow patterns that are right when they fire, not a substitute for axe or manual accessibility testing. Guidance lives in a skill rather than `AGENTS.md`, so it costs tokens only when a task needs it, and it says which duties apply to whom instead of treating everything as mandatory everywhere.

## Terraform

Terraform is configuration, not a programming language, so the function rules do not apply: it has no functions. Everything else does, through a small reader (`terraform.py`) that finds modules, provider requirements, variables and locals by brace depth on the masked file. Strings, heredocs and `${...}` templates are masked first, including quotes nested inside templates. Dependency rules cover registry modules and providers without a version, git modules without `?ref=`, and providers added without updating `.terraform.lock.hcl`. `clerk deps` asks the Terraform Registry whether modules and providers exist, using the registry protocols' version lists, which any registry serves; addresses on other hosts, such as a private registry, are left alone. A local module `source` must be a folder of Terraform files, and a variable or local must be used as `var.name` or `local.name` in its own module folder. State files and `.terraform/` folders are red-line forbidden files, because state holds secrets in plain text. Infrastructure code is exempt from `untested-change` by default, because most teams do not test it yet; `!**/*.tf` under `[paths] tests_optional` turns that off.

This was checked against terraform-aws-modules' VPC and EKS modules: no false made-up modules, unpinned dependencies or unused variables, and the commented-out code it found was real.

## Code shape

Six checks look at the shape of what a change adds, in every common language, with the standard library only. A small reader (`code.py`) finds functions the way cross-language tools such as lizard do: it blanks strings and comments, then reads brace languages by their `{` blocks, telling functions (a parameter list, a function keyword or an arrow) from control blocks (`if`, `for`, `catch` ...) by keyword, reads Ruby from `def` to its matching `end`, and uses Python's own parser for Python. It was checked against Java, Go, Ruby, Rust, PHP, C#, Kotlin and JavaScript projects (spring-petclinic, gorilla/mux, sinatra, walkdir, Slim, eShopOnWeb, okio, morgan) until every function span it reported was right.

From that, four checks judge each new or changed function outside tests: complexity (1 plus each `if`, loop, `case`, `catch`, `&&` and `||`; for Python, exactly ruff's C901), length in lines of code, depth of nested control blocks, and number of parameters. Nested functions and lambdas count towards the function holding them, as ruff and lizard count them. Duplication hashes every run of six meaningful lines (ignoring blanks, comments, imports, brackets and runs of near-identical lines) and compares added code with every tracked code file outside tests. Unused code looks for new definitions that nothing names, using `git grep`: module-level Python functions and classes, and in other languages only definitions no other project could call (unexported Go names, non-exported JavaScript, `private` members, non-`pub` Rust items, `static` C functions and Ruby methods under `private`), skipping any with an annotation or attribute, because frameworks call those by name. It runs only on a whole branch, because "small and often" means a function is often added one commit before its caller.

## Security analysis

`clerk scan` runs Semgrep (OWASP rules by default, telemetry off) rather than a scanner of our own, and turns its results into findings on the lines a change adds, so existing issues never block new work and `--all` audits everything. High-severity results block. A scan that cannot run is a visible warning, never a silent pass. It is a separate command, not part of `clerk check`, because it needs an external tool and takes seconds rather than milliseconds; the pipeline templates run both.

## Team mode

### Tasks and worktrees

One task, one branch, one worktree, one slot. `clerk task start --worktree` creates branch `task/<id>` in a sibling folder and allocates the lowest free slot. The slot registry lives in the git common directory, so every worktree sees it without committing anything. Slot files go in `.clerk/local/`, which ignores itself. `task start --worktree` refuses a fourth active agent (`[team] max_agents`), because review quality, not agent throughput, is the bottleneck; idle worktrees do not count. After creating the worktree, the clerk makes an initial commit of the task state files (scope, feature list, progress header), so teammates see the scope as soon as the branch is pushed.

Task scope is stored in two places. The local copy in `.clerk/local/active-task.json` gates the scope fence while the agent works. The committed copy in `.clerk/state/<id>/scope.json` lets other branches read it, so scope overlap can be checked at task start and from the dashboard on another machine. Only people can set or widen the scope.

### Active branches

An active branch is any branch unmerged into the configured base, with a commit within `[team] stale_days` (default 14), from the remote returned by `upstream_remote()` (the current branch's upstream remote, falling back to `origin`). Branches matching `[team] ignore_branches` (default `["dependabot/**", "renovate/**"]`) are excluded. Squash merges leave branches that git does not count as merged, so two more kinds are excluded: a local branch whose upstream has been deleted (`[gone]`, as after GitHub deletes a merged branch), and a branch whose content the base already has (merging it with `git merge-tree` would produce the base's own tree). Without this, old local branches show as false conflicts on every push. Branches that also carry `.clerk/state/` are detected, but the dashboard currently shows the same columns for all branches: name, author, file count and age.

### Conflict detection

`pairwise_conflicts()` uses `git merge-tree --write-tree --name-only --no-messages -z` (Git 2.38+, June 2022) to merge pairs of branches in memory. Exit 0 means a clean merge. Exit 1 with a tree OID on the first line means conflicts, and the conflicting files are listed NUL-separated. Exit 1 without a tree OID, or any other exit code, is a `conflict-unchecked` finding (default warn), not a conflict. Orphan branches (no common ancestor with the base, such as `gh-pages`) are excluded from `active_branches()` via `git merge-base`, so they never reach the pairwise check. `--write-tree` writes tree objects to the object store, which is harmless: `git gc` removes them. On older Git, the clerk falls back to file-level overlap (changed-file set intersection). Feature detection runs once per process.

In pre-push hooks and the session brief, only pairs involving the current branch are checked. `clerk team status` checks all pairs, up to `[team] max_conflict_branches` (default 20).

### Shared-core warnings

Files matching `[paths] shared_core` (migrations, schemas, API contracts) are watched across all active branches. In the dashboard and session brief, every other active branch is warned. In the pre-push hook, warnings are gated: only shown when the current branch also touches shared-core files, or when the other branch's change is newer than the current branch's last push (before the first push there is no upstream, so it always warns). No new setting is needed: the existing `shared_core` list already describes "files many branches depend on".

### Pre-push and session brief

`clerk init` installs three git hooks: pre-commit (checks), pre-push (`[team] pre_push`, conflicts and shared-core by default, which warn but never block) and prepare-commit-msg. `overlap` is still available as a pre-push option.

The session brief runs on the first post-tool hook, not on session start. This works for every adapter without changes, but it means the brief arrives after the first action rather than before it. It uses cached refs only and checks only the current branch's pairs.

The stop hook checks both uncommitted changes and committed changes made during the session. Committed changes are found by reading `git reflog HEAD`. At session start the hook records the newest reflog entry (its time, SHA and action together); at stop, every entry written after that one belongs to the session. The anchor is the entry's position, not its date, because git stamps a reflog entry with the committer date, and `GIT_COMMITTER_DATE` or `--committer-date-is-author-date` can set that to the past. A later checkout of the starting commit does not match the anchor, since its time and action differ. When there is no anchor to find (the session began before this field existed, or `git gc --auto` expired the entry mid-session), the hook falls back to the session's start time from the wall clock and keeps entries newer than it; in that fallback only, a backdated commit is missed. If HEAD had no reflog at session start, every entry is the session's. Each reflog entry names its action (`commit:`, `commit (amend):`, `commit (merge):`, `cherry-pick:`, `revert:`, `rebase (pick)`, `rebase (reword)`, etc.); the stop hook diffs only those local actions and skips fast-forward entries, rebase bookkeeping (`rebase (start)`, `rebase (finish)`) and other non-local actions. This is deterministic, needs no per-command parsing or snapshots, and covers any commit-creating command including merge conflict resolution, cherry-pick and revert. When the session brief shows an active task, it reports the first failing feature from the structured feature data.

The stop hook warns once per session when there are unpushed commits, tracked by HEAD SHA so a new commit re-triggers the warning. The log reminder keys on HEAD: it fires when commits exist since the session started and re-triggers after new commits, unless the agent has already logged progress (at which point it suppresses until more commits appear).

### Merge gates

`clerk merge-check` merges the branch onto the base in a throwaway detached worktree and runs the gate commands there, so it catches clean merges that break a shared contract. It reuses installed dependencies (`node_modules` is linked, `PYTHONPATH` points at the merged copy) rather than reinstalling, and always removes the worktree. On GitHub, pull request CI already tests a merge commit; the gate is for local use, merge queues and platforms that do not.

`clerk team merge-gate` goes further: it merges all active branches sequentially onto base (oldest first, with the current branch last) and runs the gate commands. This catches semantic conflicts where pairwise textual merges succeed but tests fail once combined. It is opt-in because it runs other people's code.

### Team findings warn, never block

The `conflict` and `shared-core-change` rules default to `"warn"`. They are advisory. A team finding that blocks would stop a push over someone else's branch, which the pusher cannot fix.

### Other team features

Agent hooks record which agent was last active in the worktree; a commit within `ai_window_minutes` gets `AI-Assisted-By` and `Accountable-Human` trailers through `git interpret-trailers`, never duplicated on amend and skipped for merges. Labelling never fails a commit. Reports read the two lines anywhere in a commit message (`trailers.provenance`), because a squash merge leaves them outside the last paragraph, where git's own trailer parsing does not look; accepted findings are still read as strict trailers. Team decisions go in `.clerk/decisions.md` through `clerk decide`; `.gitattributes` gives it git's union merge so parallel additions never conflict, and the `decision-log` check blocks any change that edits or removes lines. Approvals for shared-core files are per worktree, kept in `.clerk/local/approvals.json`, and that file is protected from agents.

### Trade-offs

- The session brief uses the first post-tool hook rather than session start, because it works for every adapter without changes. The cost is that the agent acts once before seeing the brief.
- Everything uses cached refs and never fetches, except `clerk team status --fetch`. Fetching is a network call with unpredictable latency, and hooks have a time budget.
- Scope comparison expands globs against `git ls-files` and intersects the results, rather than comparing strings. `src/auth/**` and `src/**/session.py` overlap, and string comparison would miss that. The limitation is that only files that already exist are matched: two tasks both creating `src/payments/` will not be flagged as overlapping.

## When a finding is wrong

People need a narrow way past a wrong finding, or they learn to use `--no-verify`, which skips everything. `clerk accept <id> --reason` covers one finding for one commit, for any rule except the red lines. CI cannot tell whether a person or an agent wrote a trailer, and git can be made to write one without naming it, so a trailer must never be able to let a secret through. Red-line exceptions are always visible in the change: a `clerk:allow-secret` comment, or `secrets_allow` and `forbidden_allow` in the protected config. An acceptance also counts only for the rule it names, so a trailer cannot borrow another finding's id. The id hashes the rule, file and line text, not the line number, so it survives lines moving but not the line changing. The acceptance sits in `.clerk/local/accepted.json` (protected from agents) until `prepare-commit-msg` turns it into a `Clerk-Accepted` trailer. `clerk check --base` reads those trailers from the branch's commits, so CI agrees with the commit hook and the exception is visible in review and in history. Agents are blocked from the command, the file and writing the trailer. A squash merge keeps the trailers only if the squashed message keeps the commit bodies, which is GitHub's default.

## Runtime guards

These run in the agent hooks, while the agent works, not at commit time. **They are early feedback, not the security boundary.** The boundary is the commit hook and CI, which read what actually changed, so red lines hold there whatever happened while the agent worked. The runtime guards stop most mistakes and prompt-injected actions before they happen and tell the agent why, which saves a wasted commit. But a shell has endless spellings and the guards read commands, not running programs, so they are best effort: a gap is fixed when it is common or cheap to close, not chased spelling by spelling. There is also a gap between check and write. A hook judges a tool call before it runs, so anything that changes in between, such as a symlink swapped or a file written by another process, is not seen until commit.

Only tools that change files are guarded: reading is never blocked, wherever the file is. Every hook takes the project root to be the top of the git repository holding the agent's current folder, so a `cd` into a subfolder, into `.git`, or into a folder with its own `.clerk/config.toml` changes nothing.

Shell commands go through a small reader (`shell.py`), not a full shell. It splits a command line into simple commands, sees past `sudo`, `env`, `VAR=value` and `sh -c "..."`, follows `cd`, and finds what each command writes: redirects, `tee`, `cp`, `mv`, `rm`, `sed -i`, `git rm`, `find -delete` and others. The scope fence applies to those targets as it does to edit tools. Protected files are stricter, because a reader can never know every program: any command that is not on a short read-only list (`cat`, `grep`, `git diff` and the like) and names a protected file is blocked, whether the name is a word, part of a quoted word or matched by a wildcard. Removing, moving or copying over a folder counts as touching every protected file inside it. Text fed to a shell, through `| sh`, `eval`, `<<<` or a heredoc, is treated as code, so every word in it is checked. Patches passed to `apply_patch` or `git apply` are read for the files they change.

- **Install check.** Before `pip`, `uv`, `poetry`, `pdm`, `pipenv`, `npm`, `yarn`, `pnpm`, `bun` or `cargo` installs a package, or `npx`, `uvx`, `pipx run`, `pnpm dlx` and similar download one to run it, the clerk asks the public registry whether it exists and how old it is, using the same rules as `clerk deps`. An invented or days-old package name is blocked before anything runs (Spracklen et al. 2025 found 5.2% of packages suggested by commercial models, and 21.7% by open models, did not exist). Offline, it allows the install after a short wait. A tool already in `node_modules/.bin` is not looked up.
- **Untrusted content notice.** The first time a session fetches a web page, searches or calls an MCP tool, the agent is reminded that the content is data, not instructions (OWASP LLM01, prompt injection).
- **Secrets in the environment.** Once per session, the agent is told which environment variables look like credentials, by name only, and asked not to print or send them.
- **Retry budget.** Each failed run of the same test command counts. At `[loops] retry_budget` (5) the agent is told to stop and summarise; at twice the budget, re-running it is blocked (`retry-budget`). A pass resets the count.
- **Scope fence.** Writes outside the project are blocked, except the system temp folder. `clerk task start <id> "<title>" --scope "src/pay/**"` fences a task to the paths a person chose. Git-ignored paths such as `dist/` are not changes, so they are allowed. Only people can change the fence: agents are blocked from `clerk task scope`, from setting `--scope` or starting another task while one is fenced, and from the file that stores it (`scope-fence`).
- **People-only commands.** Agents cannot run `clerk accept` (with an id), `clerk approve` (with a path), `clerk uninstall` or `clerk task scope`, however they are spelled, including `python -m clerk_of_works`. They cannot write a `Clerk-Accepted` trailer through any tool, ask git to write one (`-c trailer.*.key`, `interpret-trailers`), skip hooks with any abbreviation of `--no-verify` or `-n`, force-push a protected branch, or point git at another hooks folder with `core.hooksPath`.

**What the runtime guards cannot see.** A program's own file writes, such as a script, a patch read from a file or a build step, do not appear in the command line. Naming a protected file is enough to block, so `python -c "open('AGENTS.md', 'w')"` is caught, but a path built at run time is not. Shell variables the hook cannot see, `cd -` and unusual quoting are treated as unknown and allowed. Those changes still show up in `git diff`, so the commit hook and CI check them like any other change; protected files changed this way are visible in review.

## Not yet built

Coaching (autonomy levels, a maturity report), an independent AI reviewer, time and token budgets, legacy mode, ArcKit handoff, evals of agent behaviour, live verification of the Kiro adapter, and more adapters (Codex, Gemini).
