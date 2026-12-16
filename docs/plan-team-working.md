# Plan: Team-based working features (v2)

## Context

The clerk is used by individuals today, but most real-world usage will be teams: multiple engineers (each with their own AI agent, possibly different tools) working on one repository simultaneously. The existing code provides strong team foundations (worktrees, slots, overlap, merge gate, decisions log, shared-core protection, scope fencing), but they are **reactive, local to one machine, and invisible** unless you know the right command.

**Research basis:** Four parallel research strands (Kiro Crew deep dive, competitor landscape, real team scenario analysis, git-native coordination primitives) plus a detailed review of the first draft plan.

**Key findings:**

1. The clerk's real differentiators are: (a) deterministic red lines and quality gates on every agent action, agent-agnostic, offline, aimed at the public sector; (b) the merge gate runs tests on the merged result, catching semantic conflicts that file-level and merge-tree checks miss.

2. Other tools do overlap/conflict detection (Clash, Grove, git-parsec, Mergelock use `git merge-tree`; Kiro Crew has shared memory/governance). The clerk's unique position is deterministic guardrails, not just overlap.

3. The clerk's promise is "works in the background". Adding commands people must remember works against that. Information should appear where people and agents already are: agent session start, pre-push, stop hook, CI summary.

4. The dashboard as originally designed only sees local worktrees. For a real team on separate machines, the shared medium is the remote: `refs/remotes/origin/task/*` branches.

## Design decisions

### Remote-aware, not local-only

Active work is task branches on the remote, unmerged into base, with a recent commit. Local worktrees and slots add detail for the current machine only.

Definition of "active": a `task/` branch prefix, unmerged into base, with a commit in the last N days (`[team] stale_days`, default 14). Used everywhere (dashboard, overlap, conflicts). This filters out Dependabot, abandoned experiments, and stale branches.

Fetching is a network call: `clerk team status --fetch` fetches first; without it, uses whatever refs are locally cached. Never fetch from hooks.

### Task state must be committed and pushed

`.clerk/state/<id>/` holds `progress.md`, `feature-list.json`, and `open-questions.md`. For cross-machine handoff and remote dashboard, this must be committed and pushed on the task branch.

**Issue:** PR #19 added `.clerk/state/` to `.gitignore` in this repository. That is correct for this repo itself (the clerk's own dev state should not be committed), but the template and docs for user projects must keep `.clerk/state/` committed. The `.gitignore` template from `clerk init` should not ignore it.

### Declared scope must be committed

Today `clerk task scope` writes `.clerk/local/active-task.json`, which is never committed. For scope comparison at task start and remote dashboard, store the declared scope in `.clerk/state/<id>/scope.json` (committed) alongside the existing local copy.

### Reuse `[paths] shared_core` for contract awareness

`[paths] shared_core` already lists `**/*.proto`, OpenAPI files, migrations, `schema.graphql`, `schema.prisma`, and means "files many branches depend on". A shared-core change on any active task branch should warn everyone. No new `[team] contracts` setting needed.

### Drop CODEOWNERS parsing

The gitignore-style pattern format with last-match-wins precedence is not trivially parseable with `fnmatch`. The value is modest (enriched overlap messages) and the risk of incorrect matching is real. Drop it; can revisit later if demand appears.

### Use `git merge-tree` for cheap conflict detection

`git merge-tree --write-tree --name-only A B` (Git 2.38+, June 2022) merges in memory, exits 1 on conflict and lists the conflicting files. No worktree created or cleaned up. This makes pairwise checks cheap enough for `clerk team status` and the pre-push hook.

Older git (< 2.38): fall back to today's file-level overlap (`_changed()` set intersection). Detect support once at startup: `git merge-tree --write-tree HEAD HEAD` succeeds on 2.38+.

### Surface information where people already are

| Need | Where it appears |
|---|---|
| Who is doing what, collisions forming | **Agent session start**: a short team brief injected once via `SessionStart` hook (Claude Code), or equivalent |
| Collisions before they land | **Pre-push hook**: already runs overlap; add shared-core warnings and real conflicts |
| Handoff | **Stop hook**: append deterministic facts to `progress.md` automatically |
| Review context | **CI**: write summary to `$GITHUB_STEP_SUMMARY` (and equivalents) |
| On-demand overview | **`clerk team status`**: the one human-facing command |

Keep `clerk team status` as the explicit command. It is the right thing for a lead to type, and `--json` is worth keeping for scripting.

### Scope comparison at task start

When `clerk task start --scope ...` runs, compare the declared scope with the committed scopes of other active task branches and warn: "task api-v2 also declared src/auth/**". Deterministic, cheap, happens before any code is written.

## Proposed changes (phased)

### Phase 0: Foundations (one PR)

Before any features, settle the prerequisites:

1. **Define "active task branch"**: `task/` prefix, unmerged into base, commit within `[team] stale_days` (default 14). New function `team.active_task_branches(root, config) -> list[BranchInfo]` returning branch name, HEAD ref, last commit time, author.

2. **Committed scope**: when `clerk task start --scope` or `clerk task scope` runs, write scope to `.clerk/state/<id>/scope.json` (committed) alongside the existing `.clerk/local/active-task.json` (local). New function `tasks.read_scope(root, task_id) -> list[str]`.

3. **Template fix**: ensure `clerk init` does not add `.clerk/state/` to `.gitignore` in user projects. Check the setup templates.

4. **Config addition**: `[team] stale_days = 14` in defaults.

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `active_task_branches()` function, update `_other_branches()` to use it
- [tasks.py](src/clerk_of_works/tasks.py): `read_scope()`, extend `start()` to write scope.json
- [guards.py](src/clerk_of_works/guards.py): extend `set_scope()` to also write committed scope
- [config.py](src/clerk_of_works/config.py): add `stale_days` to team defaults
- [setup.py](src/clerk_of_works/setup.py) or templates: check `.gitignore` handling

### Phase 1: Conflict engine + `clerk team status` (one PR)

**1a. `git merge-tree` pairwise conflict detection**

New function `team.pairwise_conflicts(root, config) -> list[Finding]`. For each pair of active task branches, run `git merge-tree --write-tree --name-only A B` (or fall back to file-level overlap on older git). Report real merge conflicts and shared-core overlaps.

Feature-detect `merge-tree` support: `git merge-tree --write-tree HEAD HEAD` succeeds on Git 2.38+. Cache the result per process.

Cap work: at most `max_agents * (max_agents - 1) / 2` pairs (default 3 branches = 3 pairs). Skip branches with no changed files vs base.

**1b. Shared-core changes in overlap**

Extend `overlap()`: when any active task branch changes a file matching `[paths] shared_core`, warn every other active task branch (not just branches that also change that file). Advisory, not blocking.

**1c. `clerk team status` command**

Reads from: `active_task_branches()` (remote refs + local worktrees), slot registry (local only), pairwise conflicts, shared-core changes, recent decisions.

```
clerk: 3 active tasks on origin, 1 local worktree

  login-flow    alice    3 commits, 12 files  2 min ago   (local: slot 1)
  pay-refactor  bob      1 commit, 4 files    18 min ago
  api-v2        charlie  5 commits, 23 files  1 hour ago

  conflict: login-flow and api-v2 conflict on src/auth/types.py
  shared-core: api-v2 changes shared/types/user.proto (affects all tasks)
  decisions: 2 today (run clerk team status --decisions)
```

Options:
- `clerk team status --fetch`: fetch from origin first
- `clerk team status --decisions`: show recent decisions
- `clerk team status --files`: show per-branch changed file lists
- `clerk team status --json`: machine-readable output

**1d. Scope comparison at task start**

When `clerk task start --scope` runs, read committed `scope.json` from other active task branches (via `git show origin/task/x:.clerk/state/x/scope.json`). Warn if scopes overlap.

**1e. Pre-push hook enrichment**

Add pairwise conflicts and shared-core warnings to the existing pre-push hook (which already runs `overlap`). This replaces today's file-level overlap with real conflict detection where git supports it.

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `pairwise_conflicts()`, `active_task_branches()`, `dashboard()`, shared-core overlap, scope comparison
- [cli.py](src/clerk_of_works/cli.py): `team status` subcommand with flags
- [config.py](src/clerk_of_works/config.py): any new defaults
- [rules.py](src/clerk_of_works/rules.py): explanation for `conflict` and `contract-change` rules

### Phase 2: Automatic handoff + session start brief (one PR)

**2a. Automatic handoff in stop hook**

When the agent stop hook fires (or `clerk task finish` runs), append deterministic facts to `progress.md`:

```
- 2026-12-16 17:30 UTC [auto]: branch task/login-flow at abc1234, 12 files changed,
  3/7 features passing, checks clean, no uncommitted work
```

The agent still writes the "why and what next" line through the workflow skill, as it already does. This adds the machine-readable facts automatically. No new `handoff.json` file; extend the existing `progress.md`.

**2b. Agent session start brief**

On `SessionStart` (Claude Code), inject a one-time team brief into the agent's context:

```
Team: 3 active tasks. login-flow (alice, 12 files) conflicts with api-v2 on src/auth/types.py.
api-v2 changes shared/types/user.proto. Run `clerk team status` for details.
```

For Copilot and Kiro: use equivalent session-start hooks if available. If not, the AGENTS.md template already tells agents to run `clerk task status` at session start; extend that instruction to include `clerk team status`.

This is once per session, not per tool call.

**Files to modify:**
- [hooks.py](src/clerk_of_works/hooks.py): add team brief to session start handler
- [tasks.py](src/clerk_of_works/tasks.py): extend `log()` or add `auto_handoff()` for stop hook
- [team.py](src/clerk_of_works/team.py): `brief(root, config) -> str` for the session start message
- [adapters.py](src/clerk_of_works/adapters.py): ensure session-start hooks exist in adapter configs
- Templates: update AGENTS.md template

### Phase 3: Review summary in CI (one PR)

Write a task summary to the CI pipeline's job summary so reviewers see it on the PR without running anything.

Output (to `$GITHUB_STEP_SUMMARY`, GitLab CI section, Azure DevOps summary):

```markdown
## Clerk: task login-flow

- 5/7 features passing
- 15 commits (12 AI-assisted by alice, 3 human)
- 23 files changed, +340 -120 lines
- Accepted: unused-code src/auth/old_session.py ("old module kept for rollback")
- Decisions: use JWT not sessions; keep old session module until v2 migration
```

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

`clerk team merge-gate` (or `clerk team merge-report --test`). Opt-in because it runs other people's code. Say so in the help text.

This reuses the existing `gate.py` infrastructure. Sequential merge order: oldest branch first (most likely to merge next).

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `full_merge_gate()` function
- [gate.py](src/clerk_of_works/gate.py): extract merge-attempt logic into reusable function
- [cli.py](src/clerk_of_works/cli.py): `clerk team merge-gate` subcommand

## What I am deliberately NOT proposing

| Idea | Why not |
|---|---|
| Per-tool-call overlap warnings in agent hooks | Pre-push and task-start are sufficient. Session-caching adds complexity for marginal benefit |
| Cross-session messaging | Claude Code handles this. The clerk is guardrails, not communication |
| A hosted/shared workspace or server | The clerk is offline-first, git-native |
| Model-based coordination | Violates deterministic-checks principle |
| Pessimistic file locking | Git is optimistic concurrency. Overlap + merge gate catches conflicts |
| Automatic conflict resolution | The clerk reports problems. People resolve them |
| Agent-specific team features | Team commands go through the CLI, work with every agent |
| CODEOWNERS parsing | Pattern format is tricky (gitignore-style, last-match-wins). Low value for its risk. Revisit later |
| Shared identities or budgets | Needs a server |

## Kiro Crew ideas adapted to clerk form

| Kiro concept | Clerk equivalent |
|---|---|
| Corrections become shared skills | When the same non-red-line rule is accepted repeatedly, suggest a config change. Deterministic |
| Governance as code (KGL) | `.clerk/config.toml` + red lines. Position this explicitly in docs |
| Attribution of who approved what | `Accountable-Human` and `AI-Assisted-By` trailers. Surface in dashboard and summary |
| Picking up work in progress | Committed task state on pushed branches + automatic handoff |

## Naming

`clerk team status` (not `clerk team`): avoids confusion with `clerk task`, and leaves room for `clerk team merge-gate`.

## Implementation order and sizing

| Phase | PR | Estimated diff | Depends on | Value |
|---|---|---|---|---|
| 0: Foundations | 1 | ~100-150 lines + tests | Nothing | Prerequisite |
| 1: Conflict engine + dashboard | 2 | ~250-350 lines + tests | Phase 0 | High: answers "who's doing what" and "what conflicts" |
| 2: Handoff + session brief | 3 | ~150-200 lines + tests | Phase 0 | Medium-high: makes the clerk proactive |
| 3: Review summary in CI | 4 | ~100-150 lines + tests | Phase 0 | Medium: review context |
| 4: Full merge gate | 5 | ~100-150 lines + tests | Phase 1 | Medium: expensive but novel |

Each PR is independently shippable, <400 lines diff.

## Verification

Each phase:
1. Unit tests for new functions (table-driven with `unittest`)
2. `ruff check src tests && ruff format --check src tests` clean
3. `python -m unittest discover -s tests -t .` all pass
4. `clerk check --worktree` clean
5. At least one error-path test per new function that can fail

Evals to add:
- Two-branch scenario where each merges cleanly alone but the pair conflicts (merge-tree test)
- Two-branch scenario where the pair merges cleanly but tests fail (semantic conflict, for Phase 4)
- Shared-core change on one branch warns all other active branches
- Stale branch (> stale_days) excluded from dashboard and conflicts
- Scope overlap detected at task start
