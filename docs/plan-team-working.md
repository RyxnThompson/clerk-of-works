# Plan: Team-based working features (v3, approved)

## Context

The clerk is used by individuals today, but most real-world usage will be teams: multiple engineers (each with their own AI agent, possibly different tools) working on one repository simultaneously. The existing code provides strong team foundations (worktrees, slots, overlap, merge gate, decisions log, shared-core protection, scope fencing), but they are **reactive, local to one machine, and invisible** unless you know the right command.

**Research basis:** Four parallel research strands (Kiro Crew deep dive, competitor landscape, real team scenario analysis, git-native coordination primitives), two rounds of review by an independent agent session.

**Key findings:**

1. The clerk's real differentiators are: (a) deterministic red lines and quality gates on every agent action, agent-agnostic, offline, aimed at the public sector; (b) the merge gate runs tests on the merged result, catching semantic conflicts that file-level and merge-tree checks miss.

2. Other tools do overlap/conflict detection (Clash, Grove, git-parsec, Mergelock use `git merge-tree`; Kiro Crew has shared memory/governance). The clerk's unique position is deterministic guardrails, not just overlap.

3. The clerk's promise is "works in the background". Adding commands people must remember works against that. Information should appear where people and agents already are: agent session start, pre-push, stop hook, CI summary.

4. The dashboard must read from remote refs, not just local worktrees, to see the whole team across machines.

## Design decisions

### Remote-aware, not local-only

Active work is branches on the remote, unmerged into base, with a recent commit. Local worktrees and slots add detail for the current machine only.

**Two categories of branches (not one):**

- **Branches that can collide:** any unmerged branch with a commit within `[team] stale_days` (default 14), minus a configurable ignore list for bots (`[team] ignore_branches`, default `["dependabot/**", "renovate/**"]`). These are checked for overlap and conflicts. This preserves today's behaviour where `overlap()` checks every unmerged branch, including `feature/x` and `alice/y`, not just `task/` branches.
- **Branches with task state:** any active branch that carries `.clerk/state/`, detected via `git ls-tree -d --name-only <ref> .clerk/state/` through `git.run(..., check=False)` (one cheap call per branch, no shell redirection). These get the richer dashboard output (features, scope, decisions). Tasks started without `--worktree` write state in the current checkout on whatever branch that is.

**Remote name:** use the current branch's upstream remote (`git rev-parse --abbrev-ref @{upstream}` to get the remote name), falling back to `origin`. Forks and department mirrors often use `upstream`.

Fetching is a network call: `clerk team status --fetch` fetches first; without it, uses whatever refs are locally cached. Never fetch from hooks.

### Task state must be committed and pushed

`.clerk/state/<id>/` holds `progress.md`, `feature-list.json`, and `open-questions.md`. For cross-machine handoff and remote dashboard, this must be committed and pushed on the task branch.

**Issue:** PR #19 added `.clerk/state/` to `.gitignore` in this repository. That is correct for this repo itself (the clerk's own dev state should not be committed), but the template and docs for user projects must keep `.clerk/state/` committed. The `.gitignore` template from `clerk init` should not ignore it.

**First push:** `clerk task start --worktree` should make an initial commit containing the task state (scope, feature list, progress header), so teammates see the scope as soon as the branch is pushed. The docs should say "push early so others see your scope".

### Declared scope must be committed

Today `clerk task scope` writes `.clerk/local/active-task.json`, which is never committed. For scope comparison at task start and remote dashboard, store the declared scope in `.clerk/state/<id>/scope.json` (committed) alongside the existing local copy.

**Scope comparison is not string comparison.** `src/auth/**` and `src/**/session.py` overlap. Expand both sets of globs against `git ls-files` (plus a fixed folder-prefix heuristic for files that do not exist yet) and intersect the results.

### Reuse `[paths] shared_core` for contract awareness

`[paths] shared_core` already lists `**/*.proto`, OpenAPI files, migrations, `schema.graphql`, `schema.prisma`, and means "files many branches depend on". A shared-core change on any active branch should warn everyone. No new `[team] contracts` setting needed.

**Noise gating:** show shared-core changes in the session brief and dashboard always. In the pre-push hook, only warn when the current branch also touches shared-core files, or when the shared-core change is new since this branch last pushed. "New since last push" needs no stored state: compare the commit time of the other branch's shared-core change with the commit time of the current branch's upstream ref; before the first push there is no upstream, so warn. This prevents a long-running proto branch from training people to ignore every warning.

### Drop CODEOWNERS parsing

The gitignore-style pattern format with last-match-wins precedence is not trivially parseable with `fnmatch`. The value is modest (enriched overlap messages) and the risk of incorrect matching is real. Drop it; can revisit later if demand appears.

### Use `git merge-tree` for cheap conflict detection

`git merge-tree --write-tree --name-only -z A B` (Git 2.38+, June 2022) merges in memory, exits 1 on conflict and lists the conflicting files NUL-separated. No worktree created or cleaned up.

- Exit 0: clean merge. Exit 1: conflicts (list files). Any other exit: "could not check" (unrelated histories, missing objects), never reported as a conflict.
- `--write-tree` writes tree objects to the object store. Harmless (`git gc` removes them); worth a code comment.
- Use `-z` for NUL-separated paths (consistent with the existing quoted-filename handling).
- Older git (< 2.38): fall back to today's file-level overlap (`_changed()` set intersection). Feature-detect once per process: `git merge-tree --write-tree HEAD HEAD` succeeds on 2.38+.

### Pairwise cap

Don't cap with `max_agents` (default 3), which is about review quality on one machine, not team size. A team of eight would have five people hidden. Use a separate `[team] max_conflict_branches` (default 20).

In the pre-push hook and session brief, check only the N-1 pairs involving the current branch, not all pairs. `clerk team status` checks all pairs (up to the cap).

### Stop hook: warn, don't write

Claude Code's `Stop` fires every turn, not per session. `SessionEnd` has a shared 1.5-second budget. Writing to `progress.md` on every turn would be noisy and leave the worktree permanently dirty.

Instead: **store nothing that git already knows.** Branch, head, changed files and feature progress can all be read from the pushed branch when someone looks (which the dashboard does). The one handoff fact git cannot show is unpushed work. So:

- In the existing stop hook, when there are no blocking findings but the task has uncommitted changes or unpushed commits, add one advisory line, at most once per session: "task login-flow has 3 unpushed commits; the next session or a teammate will not see them." The session state already tracks per-session counts.
- The agent still writes the "why and what next" note through the workflow skill.

### Session brief: fast, cached, current-branch-only

The session brief runs before the first prompt via `SessionStart` (Claude Code), `sessionStart`/`agentSpawn` (Kiro), or `sessionStart` (Copilot, verify that output reaches the model; AGENTS.md is the fallback).

Time budget: well under 1 second. Use cached refs only (no fetch). Check only the current branch's pairs against other active branches, not all pairs. If the budget runs out, print what is known. When refs are stale (more than a day old), show the age: "(refs fetched 3 days ago)" using the modified time of `FETCH_HEAD`.

### Surface information where people already are

| Need | Where it appears |
|---|---|
| Who is doing what, collisions forming | **Agent session start**: a short team brief injected once |
| Collisions before they land | **Pre-push hook**: already runs overlap; add shared-core and real conflicts (current branch pairs only) |
| Unpushed work warning | **Stop hook**: once per session, advisory |
| Review context | **CI**: write summary to `$GITHUB_STEP_SUMMARY` / Azure `##vso[task.uploadsummary]` / GitLab collapsible section in job log |
| On-demand overview | **`clerk team status`**: the one human-facing command |

## Proposed changes (phased)

### Phase 0: Foundations (one PR)

Before any features, settle the prerequisites:

1. **Define "active branch"**: any unmerged branch with a commit within `[team] stale_days` (default 14), minus `[team] ignore_branches` (default `["dependabot/**", "renovate/**"]`). New function `team.active_branches(root, config) -> list[BranchInfo]` returning branch name, HEAD ref, last commit time, author. Separately, detect which branches carry `.clerk/state/` for richer output.

2. **Committed scope**: when `clerk task start --scope` or `clerk task scope` runs, write scope to `.clerk/state/<id>/scope.json` (committed) alongside the existing `.clerk/local/active-task.json` (local). New function `tasks.read_scope(root, task_id) -> list[str]`.

3. **Initial commit on `task start --worktree`**: after creating the worktree, make an initial commit containing the task state files (scope, feature list, progress header). Log this in the CLI output: "first commit ready to push". If there is no git identity or nothing to commit (e.g. a repository that ignores `.clerk/state/`), skip the commit with a one-line note; never fail the task start over this.

4. **Template fix**: ensure `clerk init` does not add `.clerk/state/` to `.gitignore` in user projects. Check the setup templates.

5. **Config additions**: `[team] stale_days = 14`, `[team] ignore_branches = ["dependabot/**", "renovate/**"]`, `[team] max_conflict_branches = 20`.

6. **Remote detection**: new helper `team.upstream_remote(root) -> str` using the current branch's upstream, falling back to `origin`.

7. **Multi-branch eval kind**: build the eval scaffolding for multi-branch scenarios (two branches, overlapping changes, conflicts) in Phase 0 so the conflict engine in Phase 1 can be built test-first against evals that already exist.

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `active_branches()`, `upstream_remote()`, update `_other_branches()` to use them
- [tasks.py](src/clerk_of_works/tasks.py): `read_scope()`, extend `start()` to write scope.json
- [guards.py](src/clerk_of_works/guards.py): extend `set_scope()` to also write committed scope
- [config.py](src/clerk_of_works/config.py): add `stale_days`, `ignore_branches`, `max_conflict_branches` to team defaults
- [cli.py](src/clerk_of_works/cli.py): extend `_start()` to make initial commit in worktree mode
- [setup.py](src/clerk_of_works/setup.py) or templates: check `.gitignore` handling

### Phase 1: Conflict engine + `clerk team status` (one PR)

**1a. `git merge-tree` pairwise conflict detection**

New function `team.pairwise_conflicts(root, config, current_only=False) -> list[Finding]`. When `current_only=True` (pre-push, session brief), check only pairs involving the current branch. When `False` (`clerk team status`), check all pairs up to `max_conflict_branches`.

Feature-detect `merge-tree` support once per process. Fall back to file-level overlap on older git.

Skip branches with no changed files vs base.

**1b. Shared-core changes in overlap**

Extend `overlap()`: when any active branch changes a file matching `[paths] shared_core`, warn every other active branch (not just branches that also change that file). In pre-push, only when the current branch also touches shared-core files, or the change is new since this branch last pushed. In dashboard and session brief, always.

**1c. `clerk team status` command**

Reads from: `active_branches()` (remote refs + local worktrees), slot registry (local only), pairwise conflicts, shared-core changes, recent decisions. Branches with `.clerk/state/` get richer output (features, scope). Branches without task state still appear (with branch name, author, files, last commit).

```
clerk: 5 active branches, 2 with task state, 1 local worktree

  task/login-flow    alice    3 commits, 12 files  2 min ago   3/7 features  (local: slot 1)
  task/pay-refactor  bob      1 commit, 4 files    18 min ago  1/3 features
  feature/api-v2     charlie  5 commits, 23 files  1 hour ago
  fix/typo           dave     1 commit, 1 file     3 hours ago
  alice/experiment   alice    2 commits, 6 files   1 day ago

  conflict: task/login-flow and feature/api-v2 conflict on src/auth/types.py
  shared-core: feature/api-v2 changes shared/types/user.proto (affects all branches)
  decisions: 2 today (run clerk team status --decisions)
```

Options:
- `clerk team status --fetch`: fetch from remote first
- `clerk team status --decisions`: show recent decisions
- `clerk team status --files`: show per-branch changed file lists
- `clerk team status --json`: machine-readable output

**1d. Scope comparison at task start**

When `clerk task start --scope` runs, read committed `scope.json` from other active task branches (via `git show <remote>/task/x:.clerk/state/x/scope.json`). Expand both scope glob sets against `git ls-files`, intersect. Warn if scopes overlap: "task api-v2 also declared src/auth/**".

**1e. Pre-push hook enrichment**

Add pairwise conflicts (current branch only) and shared-core warnings (gated: only when the current branch also touches shared-core, or the change is new) to the existing pre-push hook.

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `pairwise_conflicts()`, `active_branches()`, `dashboard()`, shared-core overlap, scope comparison
- [cli.py](src/clerk_of_works/cli.py): `team status` subcommand with flags
- [config.py](src/clerk_of_works/config.py): any new defaults
- [rules.py](src/clerk_of_works/rules.py): explanation for `conflict` and `shared-core-change` rules

**Evals to add (new multi-branch eval kind):**
- Two branches that each merge cleanly alone but the pair conflicts (merge-tree test)
- Shared-core change on one branch warns all other active branches
- Stale branch (> stale_days) excluded from dashboard and conflicts
- Bot branch (matching ignore_branches) excluded
- Scope overlap detected at task start (glob expansion, not string match)

### Phase 2: Session brief + stop warning (one PR)

**2a. Agent session start brief**

On `SessionStart` (Claude Code), inject a one-time team brief into the agent's context:

```
Team: 5 active branches. task/login-flow (alice, 12 files) conflicts with feature/api-v2 on src/auth/types.py.
feature/api-v2 changes shared/types/user.proto. Run `clerk team status` for details.
```

For Kiro: use `sessionStart` (CLI V3) or `agentSpawn` (2.x). For Copilot: use `sessionStart` if output reaches the model; otherwise, the AGENTS.md template tells agents to check task status at session start (extend that instruction to include `clerk team status`).

Time budget: under 1 second. Cached refs only. Current branch pairs only.

**2b. Stop hook: unpushed work warning**

When the stop hook fires and the task has uncommitted changes or unpushed commits, add one advisory line, at most once per session: "task login-flow has 3 unpushed commits; the next session or a teammate will not see them."

No writes to `progress.md`. No `handoff.json`. Git already knows the branch state; the dashboard reads it from the remote.

**Files to modify:**
- [hooks.py](src/clerk_of_works/hooks.py): add team brief to session start handler, add unpushed warning to stop handler
- [session.py](src/clerk_of_works/session.py): track "unpushed warning sent" flag
- [team.py](src/clerk_of_works/team.py): `brief(root, config) -> str` for the session start message
- [adapters.py](src/clerk_of_works/adapters.py): ensure session-start hooks exist in adapter configs
- Templates: update AGENTS.md template to mention `clerk team status`

### Phase 3: Review summary in CI (one PR)

Write a task summary to the CI pipeline's job summary so reviewers see it on the PR without running anything.

**Platform handling:**
- GitHub: `$GITHUB_STEP_SUMMARY`
- Azure: `##vso[task.uploadsummary]`
- GitLab: collapsible section in the job log (no job-summary API equivalent)

**Output:**

```markdown
## Clerk: task login-flow

- 5/7 features passing
- 15 commits (12 AI-assisted by alice, 3 human)
- 23 files changed, +340 -120 lines
- Accepted: unused-code src/auth/old_session.py ("old module kept for rollback")
- Decisions: use JWT not sessions; keep old session module until v2 migration
```

Work out the task id from the branch name and its committed state. A branch with no task state gets the plain summary (checks, accepted findings, attribution) without the task-specific sections (features, scope, decisions).

Data sources (all existing):
- `tasks.list_features()`: feature status
- `git log --format=...`: trailers for `AI-Assisted-By` and `Accountable-Human`
- `accept.from_history()`: accepted findings
- `decisions.md`: task-specific decisions

New function `tasks.summary(root, task_id, base) -> str`. Called from the CI pipeline template.

**Files to modify:**
- [tasks.py](src/clerk_of_works/tasks.py): `summary()` function
- [cli.py](src/clerk_of_works/cli.py): `clerk task summary` subcommand (for local use too)
- Pipeline templates: add summary step

### Phase 4: Full merge gate across all branches (one PR, opt-in)

The expensive check: merge all active task branches sequentially onto base in a throwaway worktree and run the gate commands. This catches semantic conflicts where textual merges succeed but tests fail.

`clerk team merge-gate`. Opt-in because it runs other people's code. Say so in the help text.

Sequential merge order: oldest branch first (most likely to merge next). A test failure is attributed to the last branch merged. The command says so, and offers `--pair A B` to confirm a specific pair.

This reuses the existing `gate.py` infrastructure.

**Eval:** two branches that merge cleanly but tests fail once combined (semantic conflict).

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `full_merge_gate()` function
- [gate.py](src/clerk_of_works/gate.py): extract merge-attempt logic into reusable function
- [cli.py](src/clerk_of_works/cli.py): `clerk team merge-gate` subcommand with `--pair` option

## What I am deliberately NOT proposing

| Idea | Why not |
|---|---|
| Per-tool-call overlap warnings in agent hooks | Pre-push and task-start are sufficient. Session-caching adds complexity for marginal benefit |
| Writing to progress.md from the stop hook | Stop fires every turn. Would be noisy and leave worktree dirty |
| Cross-session messaging | Claude Code handles this. The clerk is guardrails, not communication |
| A hosted/shared workspace or server | The clerk is offline-first, git-native |
| Model-based coordination | Violates deterministic-checks principle |
| Pessimistic file locking | Git is optimistic concurrency. Overlap + merge gate catches conflicts |
| Automatic conflict resolution | The clerk reports problems. People resolve them |
| Agent-specific team features | Team commands go through the CLI, work with every agent |
| CODEOWNERS parsing | Pattern format is tricky (gitignore-style, last-match-wins). Low value for its risk. Revisit later |
| Shared identities or budgets | Needs a server |
| Narrowing overlap to `task/` branches only | Regression: loses `feature/x`, `alice/y`, etc. |

## Kiro Crew ideas adapted to clerk form

| Kiro concept | Clerk equivalent |
|---|---|
| Corrections become shared skills | When the same non-red-line rule is accepted repeatedly, suggest a config change. Deterministic |
| Governance as code (KGL) | `.clerk/config.toml` + red lines. Position this explicitly in docs |
| Attribution of who approved what | `Accountable-Human` and `AI-Assisted-By` trailers. Surface in dashboard and summary |
| Picking up work in progress | Committed task state on pushed branches; dashboard reads it from the remote |

## Naming

`clerk team status` (not `clerk team`): avoids confusion with `clerk task`, and leaves room for `clerk team merge-gate`.

## Implementation order and sizing

| Phase | PR | Estimated diff | Depends on | Value |
|---|---|---|---|---|
| 0: Foundations + eval kind | 1 | ~150-200 lines + tests | Nothing | Prerequisite |
| 1: Conflict engine + dashboard | 2 | ~300-400 lines + tests (includes new eval kind) | Phase 0 | High |
| 2: Session brief + stop warning | 3 | ~150-200 lines + tests | Phase 0 | Medium-high |
| 3: Review summary in CI | 4 | ~100-150 lines + tests | Phase 0 | Medium |
| 4: Full merge gate | 5 | ~100-150 lines + tests | Phase 1 | Medium |

Each PR is independently shippable, <400 lines diff.

## Verification

Each phase:
1. Unit tests for new functions (table-driven with `unittest`)
2. `ruff check src tests && ruff format --check src tests` clean
3. `python -m unittest discover -s tests -t .` all pass
4. `clerk check --worktree` clean
5. At least one error-path test per new function that can fail
