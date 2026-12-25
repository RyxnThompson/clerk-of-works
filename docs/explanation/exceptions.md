---
title: "Why exceptions work this way"
description: "Why wrong findings are accepted one at a time, and why red lines never are."
icon: lucide/scale
---

People need a narrow way past a wrong finding, or they learn to use `--no-verify`, which skips everything. [Handle a wrong finding](../how-to/handle-a-wrong-finding.md) gives the steps; this page explains the design.

## One finding, one commit, on record

`clerk accept <id> --reason` covers one finding for one commit, for any rule except the red lines and [three that only take a claim](#a-claim-changes-nothing). The acceptance sits in `.clerk/local/accepted.json` (protected from agents) until the `prepare-commit-msg` hook turns it into a `Clerk-Accepted` trailer. `clerk check --base` reads those trailers from the branch's commits, so CI agrees with the commit hook and the exception is visible in review and in history.

An acceptance counts only for the rule it names, so a trailer cannot borrow another finding's id. The id hashes the rule, file and line text, not the line number, so it survives lines moving but not the line changing.

`clerk scan --base` takes an acceptance for one thing: a file that the scanner could not read, or an error of the scanner that names no file. The id hashes git's object id of the file, or of every changed file, so any edit ends it. A flaw that the scan found, and a scan that did not run, cannot be accepted.

A finding with no file or line, such as `change-size`, is about the change as a whole, so its id names that change. For `change-size` the id hashes the rule, its severity, the files counted and the size in steps of the warn limit (with the defaults: up to 800 lines, up to 1,200, and so on). Test files are not among the files counted unless `change_count` is `"all"`, so by default adding tests does not end an acceptance. An acceptance therefore survives a small edit to a file already in the change, a rebase and an amend, and ends when the change touches another counted file or grows by a step. `clerk check` then reports the finding again with a new id. A branch that still holds the commit with the trailer is cleared only if it counts the same set of files at the same severity and step. The id does not read the lines themselves: a change can be rewritten entirely within the same files and size step and keep its id, so an acceptance still covers it.

A step has an edge. A change accepted at exactly 1,200 lines that a one-line edit takes to 1,201 is in the next step: the acceptance no longer applies, `clerk check` reports the finding with a new id, and a person accepts again. That includes the commit that carries the trailer, if its own edit crosses the edge.

Because the id names the whole change, the id that accepts a branch in CI is the one `clerk check --base` prints. An id from the commit hook matches it only when the branch is that one commit, so `clerk accept` also takes the id of a finding on the whole branch against its base, and the next commit carries the trailer. A person can also type the trailer into the message of a commit on the branch, for example in the web editor of the code host, as `Clerk-Accepted: <id> change-size (why the size is acceptable)`.

An agent is refused the command, edits to the file, and a trailer typed in a `git commit` command. That stops one accepting a finding in passing. It does not stop a trailer the agent writes to a file that git reads, or an agent that hides what it is. The control is a person's approval of the pull request on the platform, where the report lists every acceptance. See [People-only commands](runtime-guards.md#people-only-commands).

The file is local and never meant to be committed. Where a branch is judged (`clerk check --base`, or any check in CI), a copy that git tracks is ignored, so a branch cannot accept its own findings by committing one, and `policy-change` reports a branch that commits it.

## An accepted finding stays in the report

The clerk cannot tell who wrote a trailer or the local list. A branch can write a trailer for its own finding, because the id is a hash of text the branch made. So no output says that a person accepted anything.

An accepted finding no longer fails the check. It stays in the output of every `clerk check` (text, JSON, SARIF, JUnit and code quality) and in `clerk task summary`, with the severity `accepted`. Its message says what accepted it and the reason given there: `accepted by commit trailer in <commit> (reason given: "...")` or `accepted by the local list .clerk/local/accepted.json (reason given: "...")`, followed by `and the clerk cannot tell who wrote it`. The reason is text a branch can write, so it is shown in quotes, cut at 120 characters, with control characters, quotes and brackets that could hide text or make a link replaced. The decision stays with the reviewer, who sees each exception where they read the results. A person's route is unchanged: run `clerk accept <id> --reason "why"`, commit, and CI passes with the finding still listed.

A squash merge keeps the trailers only if the squashed message keeps the commit bodies, which is GitHub's default.

## A claim changes nothing

`protected-change`, `policy-change` and `unchecked-commit` say what a branch did to its own checks, so the branch's word cannot settle them. `clerk accept` refuses all three. A trailer or a local list that names one is shown before the finding's message, as `claimed as accepted by commit trailer in <commit>` or `claimed as accepted by the local list`, with the reason given. The level and the result stay as they were.

- The first two are notices, which fail nothing. A person reviews the change, and the merge is the acceptance.
- `unchecked-commit` still fails where its level does. Install the hooks and make the commit again.

Clerk only reports here. The control is your platform's code-owner review, if it is turned on. Two things get past the report: a branch that edits the job that runs Clerk can hide it, accepted findings included, and a typed `Clerk-Checked` line is believed.

## Why red lines cannot be accepted

CI cannot tell whether a person or an agent wrote a trailer, and git can be made to write one without naming it (`-c trailer.<x>.key=...`). So a trailer must never be able to let a secret through.

Red-line exceptions are always visible in the change itself instead: a `clerk:allow-secret` comment, or `secrets_allow` and `forbidden_allow` in the protected config. A reviewer sees them in the diff, and an agent cannot add the config entries.

An agent's file tools are refused the marker comment as well, and `clerk check` lists every marker a change adds as unapproved, so the reviewer does not have to find it by reading every line (see [Handle a wrong finding](../how-to/handle-a-wrong-finding.md)).

## Why other rules can be switched off

A project can set any other rule to `"warn"` or `"off"` because teams differ, and a rule that is wrong for a project teaches people to ignore the clerk. The red lines (secrets, forbidden files, protected paths and hook bypasses) are different: a leaked credential cannot be un-leaked, only rotated, and the other three would let the checks themselves be switched off. So no setting, prompt or commit message switches them off.
