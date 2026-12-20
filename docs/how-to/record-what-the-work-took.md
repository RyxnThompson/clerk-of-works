---
title: "Record what the work took"
description: "Record each change's type, risk, model and cost, so you can forecast the next one from your own history."
icon: lucide/chart-line
---

If each piece of work records what kind it was and what produced it, you can forecast the next one from your own history instead of estimating by gut: "normal-risk bug fixes are usually merged within a day". Your hosting platform already records when an issue was raised and when a pull request was opened, reviewed and merged. Three things are missing unless you add them.

## Record the kind of work before it starts

Give every issue a type (feature, bug, hardening, docs, chore), a risk (red-line, high, normal, low) and a complexity (small, medium, large), from fixed lists so that code can read them later. Free text cannot be grouped.

This repository does it with the [work item form](https://github.com/RyxnThompson/clerk-of-works/blob/main/.github/ISSUE_TEMPLATE/work-item.yml).

## Record which model did it

Set `CLERK_MODEL` to the exact model id in each agent session, and the commit label names it: `AI-Assisted-By: Claude Code (model-id)`. The tool's name alone will not tell you later whether a cheaper model was good enough.

## Record what it used

Put in the pull request how many agent sessions it took, and the tokens or cost where the tool reports them.

## Record what the clerk caught before CI

CI keeps its own record, but blocks and warnings raised earlier, while the agent works, at commit and at push, would otherwise be lost. The clerk appends one line for each to `.clerk/local/caught.jsonl`: the rule, severity, file and line, layer (`agent`, `commit` or `push`), time and active task. It never records the message or the text of the line, so a secret it blocked is not copied into the log. The log stays under 256 KB: when it grows past that it moves to `caught.jsonl.1`, replacing the older copy. Agents' edit tools, and shell commands that name the file, are blocked from changing it. The end-of-turn check is not logged, because it runs every turn and would log the same finding again and again.

The commit hook adds a line for the blocks caught since the last commit, so the count survives in history:

```text
Clerk-Caught: 2 (hook-bypass, secrets)
```

Only blocks from an agent's tool calls and from the commit hook are counted: each one stopped the change it was raised on. Warnings and pre-push findings are logged but not counted, because the clerk cannot tell whether they were fixed without checking again. A finding a person accepted with `clerk accept` is left out. The same rule, file and line counts once. A commit with nothing caught gets no line, and a missing or broken log never stops a commit. The clerk notes when it last counted (`.clerk/local/caught.counted`), so a rebase does not count the same blocks again.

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
