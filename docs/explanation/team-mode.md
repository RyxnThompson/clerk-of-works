---
title: "Team mode"
description: "How tasks, worktrees, conflict detection and merge gates work."
icon: lucide/git-merge
---

How the clerk keeps several people and agents from stepping on each other without a server, a daemon or file locking. [Work in a team](../how-to/work-in-a-team.md) shows how to use it.

## Tasks and worktrees

One task, one branch, one worktree, one slot. `clerk task start --worktree` creates branch `task/<id>` in a sibling folder and allocates the lowest free slot. The slot registry lives in the git common directory, so every worktree sees it without committing anything. Slot files go in `.clerk/local/`, which ignores itself.

`task start --worktree` refuses a fourth active agent (`[team] max_agents`), because review quality, not agent throughput, is the bottleneck. Idle worktrees do not count. After creating the worktree, the clerk makes an initial commit of the task state files (scope, feature list, progress header), so teammates see the scope as soon as the branch is pushed.

Task scope is stored in two places. The local copy in `.clerk/local/active-task.json` gates the scope fence while the agent works. The committed copy in `.clerk/state/<id>/scope.json` lets other branches read it, so scope overlap can be checked at task start and from the dashboard on another machine. Setting or widening the scope is for people: `clerk` refuses it in an agent's shell.

## Active branches

An active branch is any branch unmerged into the configured base, with a commit within `[team] stale_days` (default 14), from the remote returned by `upstream_remote()` (the current branch's upstream remote, falling back to `origin`). Branches matching `[team] ignore_branches` (default `["dependabot/**", "renovate/**"]`) are excluded.

Squash merges leave branches that git does not count as merged, so two more kinds are excluded: a local branch whose upstream has been deleted (`[gone]`, as after GitHub deletes a merged branch), and a branch whose content the base already has (merging it with `git merge-tree` would produce the base's own tree). Without this, old local branches show as false conflicts on every push.

Branches that also carry `.clerk/state/` are detected, but the dashboard currently shows the same columns for all branches: name, author, file count and age.

## Conflict detection

`pairwise_conflicts()` uses `git merge-tree --write-tree --name-only --no-messages -z` (Git 2.38+, June 2022) to merge pairs of branches in memory. Exit 0 means a clean merge. Exit 1 with a tree OID on the first line means conflicts, and the conflicting files are listed NUL-separated. Exit 1 without a tree OID, or any other exit code, is a `conflict-unchecked` finding (default warn), not a conflict.

Orphan branches (no common ancestor with the base, such as `gh-pages`) are excluded from `active_branches()` via `git merge-base`, so they never reach the pairwise check. `--write-tree` writes tree objects to the object store, which is harmless: `git gc` removes them. On older Git, the clerk falls back to file-level overlap (changed-file set intersection). Feature detection runs once per process.

In pre-push hooks and the session brief, only pairs involving the current branch are checked. `clerk team status` checks all pairs, up to `[team] max_conflict_branches` (default 20).

## Shared-core warnings

Files matching `[paths] shared_core` (migrations, schemas, API contracts) are watched across all active branches. In the dashboard and session brief, every other active branch is warned.

Names read from other people's branches (branch, remote and file names, authors, declared scopes) are untrusted: anyone who can push a branch chooses them. Every team message and the session brief show them quoted and cut at 120 characters, with quotes, backslashes, control, bidirectional and other hidden characters shown as escapes such as `\u0022`, and say that quoted names are as written in the branches and were not checked by the clerk. So a file named like an instruction reaches the agent as a name, not as the clerk's words. `clerk team status --json` gives the names unquoted, as JSON strings, and `clerk team merge-gate` still repeats git's and the test commands' own output as they print it.

In the pre-push hook, warnings are gated: they show only when the current branch also touches shared-core files, or when the other branch's change is newer than the current branch's last push. Before the first push there is no upstream, so it always warns. No new setting is needed: the existing `shared_core` list already describes "files many branches depend on".

## Pre-push and the session brief

`clerk init` installs four git hooks: pre-commit (checks), pre-push (`[team] pre_push`: conflicts and shared-core by default, which warn but never block, and `ci` for new projects, which refuses a push CI's clerk job would fail), prepare-commit-msg and commit-msg (commit labels). `overlap` is still available as a pre-push option.

The session brief runs on the first post-tool hook, not on session start. This works for every adapter without changes, but it means the brief arrives after the first action rather than before it. It uses cached refs only and checks only the current branch's pairs. When the brief shows an active task, it reports the first failing feature from the structured feature data.

## The stop hook and session commits

The stop hook checks both uncommitted changes and committed changes made during the session. Committed changes are found by reading `git reflog HEAD`. At session start the hook records the newest reflog entry (its time, SHA and action together); at stop, every entry written after that one belongs to the session.

Of those commits, only the ones still part of the branch (ancestors of `HEAD`) are judged. One undone with `git reset`, replaced by `--amend` or a rebase, or left on another branch is not. The copy a rebase, `git pull --rebase` or `git am` makes of a session's commit is judged in its place: it is found by its author and the time it was written, which a copy keeps. Each is compared with its first parent and read as CI reads a branch, trusting the git attributes (`-diff`, `binary`) committed where the session started, so a commit cannot hide its own lines. A file changed again in the working folder is judged by that newer version.

If git cannot list the session's commits, or read the index, a commit or a file, the stop hook reports `not-checked` for that part and still checks the rest. A folder that is not a git repository is left alone.

The anchor is the entry's position, not its date, because git stamps a reflog entry with the committer date, and `GIT_COMMITTER_DATE` or `--committer-date-is-author-date` can set that to the past. A later checkout of the starting commit does not match the anchor, since its time and action differ. When there is no anchor to find (the session began before this field existed, or `git gc --auto` expired the entry mid-session), the hook falls back to the session's start time from the wall clock and keeps entries newer than it; in that fallback only, a backdated commit is missed. If HEAD had no reflog at session start, every entry is the session's.

Each reflog entry names its action (`commit:`, `commit (amend):`, `commit (merge):`, `cherry-pick:`, `revert:`, `rebase (pick)`, `rebase (reword)` and so on). The stop hook reads only those local actions and skips fast-forward entries, rebase bookkeeping (`rebase (start)`, `rebase (finish)`) and other non-local actions, so a `git pull` that brings in other sessions' work is ignored. This is deterministic, needs no per-command parsing or snapshots, and covers any commit-creating command, including merge conflict resolution, cherry-pick and revert.

The stop hook warns once per session when there are unpushed commits, tracked by HEAD SHA so a new commit re-triggers the warning. The log reminder keys on HEAD: it fires when commits exist since the session started and re-triggers after new commits, unless the agent has already logged progress, at which point it stays quiet until more commits appear.

## Merge gates

`clerk merge-check` merges the branch onto the base in a throwaway detached worktree and runs the gate commands there, so it catches clean merges that break a shared contract. It reuses installed dependencies (`node_modules` is linked, `PYTHONPATH` points at the merged copy) rather than reinstalling, and always removes the worktree. Run from a git hook, it leaves out the variables git sets there (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and the like), so git commands in the project's tests act on the folder they run in, not on the repository being pushed. On GitHub, pull request CI already tests a merge commit; the gate is for local use, merge queues and platforms that do not.

A gate command that fails on the merged result is a block. The message shows the command, its exit code and the last eight lines of its output. The clerk does not work out the cause, because a failure can be a clash with the base or a set-up problem on your machine, such as a wrong tool version on `PATH`. The fix text names both: fix the environment, or rebase and run the command locally. `clerk explain merge-gate` says the same.

`clerk team merge-gate` goes further: it merges all active branches sequentially onto base (oldest first, with the current branch last) and runs the gate commands. This catches semantic conflicts where pairwise textual merges succeed but tests fail once combined. It is opt-in because it runs other people's code.

## Team findings warn, never block

The `conflict` and `shared-core-change` rules default to `"warn"`. They are advisory. A team finding that blocks would stop a push over someone else's branch, which the pusher cannot fix.

## Labels, decisions and approvals

Agent hooks record which agent was last active in the worktree. A commit within `ai_window_minutes` gets `AI-Assisted-By` and `Accountable-Human` trailers through `git interpret-trailers`, never duplicated on amend and skipped for merges. Labelling never fails a commit.

Reports read the two lines anywhere in a commit message (`trailers.provenance`), because a squash merge leaves them outside the last paragraph, where git's own trailer parsing does not look. Accepted findings are still read as strict trailers.

Team decisions go in `.clerk/decisions.md` through `clerk decide`. `.gitattributes` gives it git's union merge so parallel additions never conflict, and the `decision-log` check blocks any change that edits or removes lines.

Approvals for shared-core files are per worktree, kept in `.clerk/local/approvals.json`, and that file is protected from agents.

## Trade-offs

- The session brief uses the first post-tool hook rather than session start, because it works for every adapter without changes. The cost is that the agent acts once before seeing the brief.
- Everything uses cached refs and never fetches, except `clerk team status --fetch`. Fetching is a network call with unpredictable latency, and hooks have a time budget.
- Scope comparison expands globs against `git ls-files` and intersects the results, rather than comparing strings. `src/auth/**` and `src/**/session.py` overlap, and string comparison would miss that. The limitation is that only files that already exist are matched: two tasks both creating `src/payments/` will not be flagged as overlapping.
