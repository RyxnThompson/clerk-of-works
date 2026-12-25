---
title: "Record what the work took"
description: "Record each change's type, risk, model and cost, so you can forecast the next one from your own history."
icon: lucide/chart-line
---

If each piece of work records what kind it was and what produced it, you can forecast the next one from your own history instead of estimating by gut: "normal-risk bug fixes are usually merged within a day". Your hosting platform already records when an issue was raised and when a pull request was opened, reviewed and merged. Three things are missing unless you add them.

## Record the kind of work before it starts

Give every issue a type (feature, bug, hardening, docs, chore), a risk (red-line, high, normal, low) and a complexity (small, medium, large), from fixed lists so that code can read them later. Free text cannot be grouped.

This repository does it with the [work item form](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/.github/ISSUE_TEMPLATE/work-item.yml).

## Record which model did it

The commit label names the model as well as the tool: `AI-Assisted-By: Claude Code (model-id)`. The tool's name alone will not tell you later whether a cheaper model was good enough. The clerk takes the model from the most specific source it has:

1. A model the agent's own hook payload reports for its session, where the agent sends one.
2. A model the commit message names, such as Claude Code's `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>` line.
3. `CLERK_MODEL`, only when neither of the above is there.

A model from the commit message is recorded as the message spells it, such as `Claude Code (Claude Fable 5.2)`, unless `CLERK_MODEL` names the same model, when its exact id is used. With none of these, the label names the tool alone rather than guess. When `CLERK_MODEL` names a different model from the commit message, the commit hook says so in one line and records the message's.

A `CLERK_MODEL` that is not one line of up to 100 letters, digits, spaces or `. _ : / @ + - ( ) [ ]`, starting with a letter or digit, is ignored, and the commit hook prints `clerk: CLERK_MODEL ignored: ...` to say so. Earlier versions used any value, and a line break in it could add a trailer to the commit.

Set `CLERK_MODEL` in the session itself, never once for a shared environment. A cloud environment or CI runner that sets it for everyone labels every session with that model, whatever model each one ran on.

## Record what it used

Put in the pull request how many agent sessions it took, and the tokens or cost where the tool reports them.

In this repository's own build loop, the agents don't type the tokens. Each session counts itself with `python3 -m tools.loop.tokens`, and one comment on the pull request shows a table with a row for each phase and model: plan, plan review, build and build review. Input, cache writes, cache reads and output stay apart, because most tokens are cache reads, which cost far less than the others. A phase that was not counted says `not recorded`, and a count with a gap says `part not recorded`. The numbers are each agent's own report, not a bill. Each session's own count is in a comment on the issue.

## Record what the clerk caught before CI

CI keeps its own record, but blocks and warnings raised earlier, while the agent works, at commit and at push, would otherwise be lost. The clerk appends one line for each to `.clerk/local/caught.jsonl`: the rule, severity, file and line, layer, time and active task. The layer says where the clerk raised it:

| Layer | Where | Counted in `Clerk-Caught` |
|---|---|---|
| `agent` | an agent's tool call, before it runs | blocks |
| `commit` | the commit hook | blocks |
| `push` | the pre-push check | no |
| `manual` | a `clerk check` that a person or an agent ran (not the commit hook, not CI) | no |
| `stop` | the end-of-turn check, when the agent finishes a turn | no |

`manual` and `stop` run again and again, so a finding is logged only the first time it is seen in a session, whichever of the two layers saw it first (a finding with no fingerprint is told apart by rule, file and line, so one that moves down a file is logged again) (the session of the agent's last hook event, else a shared `default`). Fixing it and breaking it again in the same session is not logged twice.

To count the log, run `clerk caught`, or `clerk caught --since origin/main` for what was logged since this branch left that ref (the commit time of `git merge-base REF HEAD`), so a newer commit on the base does not hide the branch's catches. After a rebase onto a newer base the cut moves forward with it. Neither `manual` nor `stop` logs in CI, which keeps its own record. It prints counts only, in markdown that pastes into a pull request:

```text
clerk caught since origin/main: 3 findings (1 block, 2 warn)
by layer: agent 1, manual 1, stop 1

| layer | rule | severity | count |
|---|---|---|---|
| agent | secrets | block | 1 |
| manual | change-size | warn | 1 |
| stop | change-size | warn | 1 |
```

This replaces reading `.clerk/local/caught.jsonl`, which agents are blocked from doing.

The agent layer includes warnings from a tool call that is allowed to run, which the agent is not shown. A finding with no file, such as a blocked command, also gets a short hash of the command, so different commands can be told apart without storing them.

The log never holds the message or the text of the line, so a secret the clerk blocked is not copied into it. A file name or task id that looks like a secret is written as `(withheld: <kind>)`. Each file is capped at about 256 KB: past that, the log moves to `caught.jsonl.1`, replacing the older copy, so the two together hold up to about 512 KB. Agents' edit tools, and shell commands that name the file, are blocked from changing it, but a path built while a command runs can get past that check.

The git hooks add a line for the blocks raised since the last commit, so the count survives in history. The `prepare-commit-msg` hook adds it, and the `commit-msg` hook checks it once the message is final, so a commit written in the editor gets its line too. Projects set up before this change get the `commit-msg` hook when they run `clerk init` again:

```text
Clerk-Caught: 2 (hook-bypass, secrets)
```

- **What counts:** only blocks raised by an agent's tool calls and by the commit hook. Each one stopped the change it was raised on. The clerk does not check that it was fixed, so a block followed by an unrelated commit still counts.
- **What doesn't:** warnings and pre-push findings are logged but not counted, because the clerk cannot tell whether they were fixed without checking again. The one finding a person accepted with `clerk accept` is left out too; other blocks of the same rule in the same file still count.
- **The number counts places, not mistakes:** one per rule and file, so a mistake that moves down a line counts once. A finding with no file counts once per command.
- **No line, no failure:** a commit with nothing caught gets no line, and a missing or broken log never stops a commit.
- **Empty messages still abort:** a message with nothing of its own (only comments, blank lines and labels such as `Signed-off-by`) gets no line, so git still aborts the commit. With `-m` or `-F`, git keeps lines starting with `#`, so a subject like `#42 fix the parser` counts as text.

The clerk notes the line it wrote, and when, in `.clerk/local/caught.counted`. Before counting again, it checks the HEAD reflog for a new commit since then that carries that line, built on the commit the count was taken at:

- If there is none, for example because a `commit-msg` hook failed, the same blocks are counted again, even after a pull or a branch switch. A retry that reuses the saved message (`git commit -F .git/COMMIT_EDITMSG`) has the old line taken out first, so nothing counts twice.
- `git commit --amend` adds new blocks to the line the commit already has. Any other message that arrives with a line, such as `git commit -C <older commit>` or a template, has it replaced. Git does not tell its hooks which is which, so the clerk takes a message identical to `HEAD`'s for an amend: `git commit -C HEAD` adds `HEAD`'s count to the new commit.
- A rebase, cherry-pick, merge or squash adds nothing and leaves the count for the next commit.
- If the reflog entry the clerk noted has expired (after 90 days by default, or `git reflog expire`), it takes the commit as landed. That can lose a count, but never adds one.
- Removing the line in the editor makes the clerk count those blocks again next time.

Anyone writing a commit message by hand can still type a `Clerk-Caught` line, so treat the line as a report.

To see the lines on a branch, run `git log origin/main..HEAD --format=%B | grep -i '^clerk-caught'`, and put them in the pull request's delivery record. Each line of the log is a JSON object, so any JSON tool can count it by rule or layer.

## Choose a model tier

A starting point for which model to use. Tiers are named by role, not by vendor, because model names change faster than this guide:

| The issue is                    | Implement with                                                                  | Review with                                                                                    |
| ------------------------------- | ------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Small, normal or low risk       | The fast, cheap tier                                                            | The standard tier                                                                              |
| Medium, normal or low risk      | The standard tier                                                               | The strongest tier                                                                             |
| Large                           | The strongest tier to plan, the standard tier to implement. Split it if you can | The strongest tier                                                                             |
| High risk or red-line, any size | The strongest tier                                                              | The strongest tier, a different model from the author where you can, and a person's close read |

Writing code is high volume, so that is where a cheaper model saves money. Judging code is where a stronger model earns its cost. Treat the table as a recommendation to test: once you have a few dozen items of one kind, compare how many review rounds each tier needed.

## Know the limits

What an author types into a pull request is a claim, not evidence: take times from the platform and treat the rest as a report. Numbers from one project do not transfer to another; each project needs its own history.
