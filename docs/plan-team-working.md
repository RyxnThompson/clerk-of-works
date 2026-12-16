# Plan: Team-based working features

## Context

The clerk is used by individuals today, but most real-world usage will be teams: multiple engineers (each with their own AI agent, possibly different tools) working on one repository simultaneously. The existing code already provides strong team foundations, but they are **reactive and invisible**. Each agent works in isolation; nobody can see the full picture of active work, overlapping changes, or pending decisions without running commands manually.

**Research findings (4 parallel investigations):**

1. **No competitor does team-level guardrail coordination.** Kiro Crew's Dev Fleet manages worktrees and preview pods but has no overlap detection, no merge gate, no deterministic checks. Claude Code's experimental agent teams have mailbox messaging but no overlap or quality gates. GitHub Copilot isolates each issue in a cloud sandbox with no cross-agent awareness. Devin uses VM isolation. Aider/SWE-agent/OpenHands are single-agent only. The clerk's overlap detection, merge gate, scope fencing, shared-core protection, and decisions log are **already unique in the field**.

2. **The gap is visibility and proactivity.** The primitives exist but are hidden behind on-demand commands. A team of 3 engineers working on branches has no way to see what everyone is doing, where collisions are forming, or what decisions have been made without running `clerk overlap`, `clerk task status`, and reading `decisions.md` separately.

3. **Contract change awareness is genuinely novel.** No tool detects that changing `api.proto` in service A should alert people working on service B. This is deterministic, git-native, and fits the clerk's philosophy.

4. **Git-native primitives are sufficient.** All data needed for a dashboard is available from `git worktree list --porcelain`, `git diff --name-only`, `git log -1`, and `git -C <path> status` without entering worktrees. Committed files + git common dir is the right two-tier state model (already in use). Git notes and custom refs are too fragile/non-portable.

5. **Proactive per-tool-call overlap warnings are low value.** Real-world scenario analysis shows the merge gate at pre-push catches the actual problems. Per-tool-call overlap adds session-caching complexity and noise for marginal benefit. The cost exceeds the value.

## What exists today

| Capability | Where | Unique vs competitors? |
|---|---|---|
| One task, one branch, one worktree, one slot | team.py | Worktrees: shared with Claude Code. Slots: unique |
| Slot registry (ports, DB suffixes, temp dirs) | team.py, git common dir | Unique (Kiro's Dev Fleet has pods, but not slot-based) |
| Overlap detection (changed files vs unmerged branches) | team.py `overlap()` | **Unique: nobody else does this** |
| Merge gate (throwaway worktree, run tests on merged result) | gate.py | **Unique: local offline merge queue simulation** |
| Decisions log (append-only, union merge) | team.py | **Unique** |
| Shared-core protection (approval for migrations, proto, etc.) | config.py, hooks.py | **Unique** (GitHub has CODEOWNERS, but that is review-time only) |
| Scope fencing (agent restricted to declared paths) | guards.py | **Unique** |
| Task state (progress notes, feature list) | tasks.py | Partial: Claude Code has session resume; Kiro has bot memory |
| Context fingerprint (detect stale config mid-session) | team.py | **Unique** |
| `max_agents` limit (3 by default) | team.py, config.py | Shared with Claude Code (similar concept) |

The clerk's competitive position is strong on **coordination and guardrails**, weak on **visibility and handoff**.

## Proposed changes

### Phase 1: Team dashboard and enriched overlap (one PR)

**1a. `clerk team` command**

A single read-only command showing the full picture. All data from git, no side effects.

```
clerk: 3 active tasks, 1 of 20 slots free

  login-flow    slot 1  task/login-flow     alice    3 commits, 12 files  2 min ago
  pay-refactor  slot 3  task/pay-refactor   bob      1 commit, 4 files    18 min ago
  api-v2        slot 4  task/api-v2         charlie  5 commits, 23 files  1 hour ago

  overlap: login-flow and pay-refactor both change src/auth/session.py
  contract: api-v2 changes shared/types/user.proto (affects all active branches)
  decisions: 2 today (run clerk team --decisions)
```

Data sources (all git, all stdlib, all offline):
- `git worktree list --porcelain`: active worktrees, branches, HEAD refs
- `_load_slots()`: slot owners (existing function in team.py)
- `git diff --name-only -z <base>...<ref>`: changed files per branch (existing `_changed()`)
- `git log -1 --format=%an|%cr <ref>`: last author and relative time
- `git -C <path> status --porcelain`: uncommitted work per worktree
- `_other_branches()` + `_changed()`: cross-branch overlap (existing)
- `tasks.status()`: feature list progress (existing)

New function: `team.dashboard(root, config) -> list[str]`

Subcommand options:
- `clerk team` (default): summary above
- `clerk team --decisions`: append recent decisions from `.clerk/decisions.md`
- `clerk team --files`: show per-branch changed file lists
- `clerk team --json`: machine-readable output for scripting

**1b. Contract change awareness in overlap**

Extend `overlap()` to treat configured contract files specially. When branch A changes a contract file, warn **every** other active branch, not just branches that also change that file. A contract change is relevant to anyone actively working.

Config (opt-in, empty by default):
```toml
[team]
contracts = []
# Example: ["**/*.proto", "**/openapi.yaml", "**/openapi.json", "shared/types/**"]
```

The overlap output changes from:
> branch task/pay-refactor also changes src/auth/session.py

To also include:
> branch task/api-v2 changes shared/types/user.proto (contract file, may affect your work)

Implementation: in `overlap()`, after computing `mine` and iterating `_other_branches`, add a second pass: for each other branch, if any of its changed files match a contracts glob, emit a finding against every active branch (not just file-overlap branches). The finding is advisory (severity from config, default `warn`).

**1c. CODEOWNERS enrichment (optional, low effort)**

If a `CODEOWNERS` file exists (check `.github/CODEOWNERS`, `CODEOWNERS`, `.gitlab/CODEOWNERS`), parse it with `fnmatch` and enrich overlap findings with ownership: "branch task/pay-refactor also changes src/auth/session.py (owned by @auth-team)". Degrade silently if no CODEOWNERS file exists.

New function: `team.load_codeowners(root) -> dict | None` (path-to-owners mapping, parsed once per command invocation).

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `dashboard()`, contract-aware `overlap()`, `load_codeowners()`
- [config.py](src/clerk_of_works/config.py): add `contracts` and `codeowners` to team defaults
- [cli.py](src/clerk_of_works/cli.py): add `team` subcommand with `--decisions`, `--files`, `--json` flags
- [rules.py](src/clerk_of_works/rules.py): explanation for the `contract-change` rule

### Phase 2: Structured handoff (one PR)

When an engineer finishes for the day (or a session ends), produce a machine-readable summary the next session can consume.

**`clerk task handoff <task_id>`**

Writes `.clerk/state/<task_id>/handoff.json`:

```json
{
  "task_id": "login-flow",
  "branch": "task/login-flow",
  "head": "abc1234",
  "timestamp": "2026-12-16T17:30:00Z",
  "changed_files": ["src/auth/login.py", "tests/test_login.py"],
  "features": {"total": 7, "passing": 3},
  "check_result": {"exit_code": 0, "findings": 0, "ran": 20},
  "decisions": ["2026-12-16 alice (login-flow): use JWT not sessions"],
  "uncommitted": false
}
```

Data sources (all from existing functions):
- `git rev-parse HEAD`, `git diff --name-only <base>...HEAD`: branch state
- `tasks.list_features()`: feature progress
- Run `checks.run_all()` and capture the count: check results
- Grep `decisions.md` for the task id: relevant decisions
- `git status --porcelain`: uncommitted state

**`clerk task status <task_id>` extended output**

When `handoff.json` exists, `clerk task status` shows:

```
login-flow: JWT auth login (3/7 features passing)
  branch task/login-flow at abc1234 (12 files changed)
  last handoff: 2026-12-16 17:30 UTC, checks clean
  decisions: use JWT not sessions
```

**AGENTS.md template update (critical)**

The handoff is worthless if agents do not read it. Update the AGENTS.md template (in `src/clerk_of_works/templates/`) to include:

> When resuming a task, run `clerk task status <id>` first to see where the previous session left off.

Without this, the feature is dead code.

**Files to modify:**
- [tasks.py](src/clerk_of_works/tasks.py): `handoff()`, `load_handoff()`, extend `status()` output
- [cli.py](src/clerk_of_works/cli.py): add `handoff` to task subcommands
- [templates/](src/clerk_of_works/templates/): update AGENTS.md template
- [rules.py](src/clerk_of_works/rules.py): explanation for handoff-related output

### Phase 3: Merge-all report (one PR)

A novel command: simulate merging every active branch onto base and report which pairs conflict or break tests. This is an offline, local merge queue simulation that no other tool offers.

**`clerk team merge-report`**

For each active task branch:
1. Create a throwaway worktree at base
2. Attempt `git merge --no-commit` of the branch
3. If conflicts, report them and move to next branch
4. If clean, optionally run gate commands (with `--test` flag, slow)
5. Report the full matrix

```
clerk: merge report against origin/main

  login-flow:    merges cleanly
  pay-refactor:  merges cleanly
  api-v2:        conflicts with login-flow on src/auth/types.py
  
  pairwise:
    login-flow + pay-refactor: clean
    login-flow + api-v2: conflict (src/auth/types.py)
    pay-refactor + api-v2: clean
```

This reuses the existing `git.temp_worktree()` and `gate.py` infrastructure. The pairwise check creates throwaway worktrees with sequential merges.

**Why this is valuable:** Two PRs can each merge cleanly onto main individually but conflict with each other. Neither `clerk overlap` (file-list comparison) nor `clerk merge-check` (single-branch) catches this. Only a pairwise merge test does. GitHub merge queues do this in CI, but only after both PRs are queued. This command does it locally, offline, before anyone pushes.

**Performance:** N branches means N*(N-1)/2 pairwise merge attempts. Each is a cheap git operation (no test run unless `--test`). With 3-5 active branches (typical), this takes seconds. Cap at `max_agents` branches to prevent runaway on repos with many stale branches.

**Files to modify:**
- [team.py](src/clerk_of_works/team.py): `merge_report(root, config)` function
- [gate.py](src/clerk_of_works/gate.py): extract merge-attempt logic into a reusable function
- [cli.py](src/clerk_of_works/cli.py): add `team merge-report` subcommand with `--test` flag

### Phase 4: Review summary (one PR)

For PR reviewers (especially seniors reviewing junior/AI work), collect everything a reviewer needs into one view.

**`clerk task summary <task_id>`**

Outputs a structured summary suitable for a PR description:

```
## Task: login-flow (JWT auth login)

### Status
- 5/7 features passing
- 15 commits (12 AI-assisted, 3 human)
- 23 files changed, +340 -120 lines

### Checks
- clerk check: 20 passed, 0 findings
- coverage: 85% on changed lines
- overlap: none

### Accepted findings
- unused-code src/auth/old_session.py (old module kept for rollback)

### Decisions
- 2026-12-16: use JWT not sessions (login-flow)
- 2026-12-16: keep old session module until v2 migration (login-flow)
```

Data sources (all existing):
- `tasks.list_features()`: feature status
- `git log --format=...`: commit trailers for AI-assisted/human attribution
- `checks.run_all()`: check results
- `accept.from_history()`: accepted findings on this branch
- Grep `decisions.md`: task-specific decisions

**Files to modify:**
- [tasks.py](src/clerk_of_works/tasks.py): `summary()` function
- [cli.py](src/clerk_of_works/cli.py): add `summary` to task subcommands

## What I am deliberately NOT proposing

| Idea | Why not |
|---|---|
| Proactive per-tool-call overlap warnings in agent hooks | Merge gate at pre-push is sufficient. Session-caching adds complexity and noise for marginal benefit. Scenario analysis confirms: the moment coordination is needed is at push, not at each file write |
| Cross-session messaging | Claude Code already has this (sockets/Remote Control). The clerk is a CLI tool that checks code, not a communication layer. Agents communicate through git |
| Model-based coordination | Violates deterministic-checks principle |
| Pessimistic file locking | Fragile, unnecessary with overlap + merge gate. Git is optimistic concurrency |
| Automatic conflict resolution | The clerk reports problems. People resolve them |
| Platform-specific features (GitHub API, etc.) | Must work offline on any platform with plain git |
| Real-time daemon/watcher | The clerk is invoked on demand (tool calls, commits, CLI). No background processes |
| Shared task list across agents | Claude Code's agent teams handle this. The clerk provides task state per branch, not task assignment |
| Agent-specific team features | Team commands go through the CLI, which every agent can call. The adapter layer handles agent differences for hooks; team features are core |

## How the clerk works WITH other tools

The clerk is a guardrails layer, not an agent orchestrator. It should complement, not compete with, agent-level team features:

- **Claude Code agent teams** handle task assignment, messaging, and session management. The clerk provides the quality gates and coordination checks those teams lack.
- **Kiro Crew/Dev Fleet** handles worktree management and preview pods. The clerk adds overlap detection, merge gates, and deterministic checks that Dev Fleet does not have.
- **GitHub Copilot** handles issue-to-PR automation. The clerk adds CI-level guardrails that Copilot's cloud sandbox does not enforce locally.

The clerk's hook adapters already support all three. Team features go through the CLI, so they work with any agent.

## Implementation order and sizing

| Phase | PR | Estimated diff | Risk | Value |
|---|---|---|---|---|
| 1: Dashboard + contracts + CODEOWNERS | 1 | ~200-300 lines (team.py, cli.py, config.py, rules.py) + tests | Low: read-only, all data from git | High: answers "who's doing what" for the first time |
| 2: Structured handoff | 2 | ~150-200 lines (tasks.py, cli.py, templates) + tests | Low: writes one JSON file | Medium: depends on agents reading it |
| 3: Merge-all report | 3 | ~150-200 lines (team.py, gate.py, cli.py) + tests | Medium: pairwise worktrees need cleanup discipline | High: genuinely novel capability |
| 4: Review summary | 4 | ~100-150 lines (tasks.py, cli.py) + tests | Low: read-only, collects existing data | Medium: review context |

Each phase is one PR, independently shippable, <400 lines diff (per CLAUDE.md guidelines).

## Verification

Each phase:
1. Unit tests for new functions (table-driven with `unittest` and helper fixtures)
2. `ruff check src tests && ruff format --check src tests` clean
3. `python -m unittest discover -s tests -t .` all pass
4. `clerk check --worktree` clean
5. At least one error-path test per new function that can fail

Phase 1 additionally: manual test with two worktrees, overlapping changes, verify `clerk team` output includes overlap and contract warnings.

Phase 3 additionally: manual test with two branches that individually merge cleanly but conflict with each other, verify the pairwise report catches it.
