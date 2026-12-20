---
title: "Why exceptions work this way"
description: "Why wrong findings are accepted one at a time, and why red lines never are."
icon: lucide/scale
---

People need a narrow way past a wrong finding, or they learn to use `--no-verify`, which skips everything. [Handle a wrong finding](../how-to/handle-a-wrong-finding.md) gives the steps; this page explains the design.

## One finding, one commit, on record

`clerk accept <id> --reason` covers one finding for one commit, for any rule except the red lines. The acceptance sits in `.clerk/local/accepted.json` (protected from agents) until the `prepare-commit-msg` hook turns it into a `Clerk-Accepted` trailer. `clerk check --base` reads those trailers from the branch's commits, so CI agrees with the commit hook and the exception is visible in review and in history.

An acceptance counts only for the rule it names, so a trailer cannot borrow another finding's id. The id hashes the rule, file and line text, not the line number, so it survives lines moving but not the line changing.

Agents are blocked from the command, the file and writing the trailer.

The file is local and never meant to be committed. Where a branch is judged (`clerk check --base`, or any check in CI), a copy that git tracks is ignored, so a branch cannot accept its own findings by committing one, and `policy-change` reports a branch that commits it.

A branch can also write a trailer for its own `policy-change` finding, because the id is a hash of a diff the branch made. So in CI (`clerk check --base` with CI detected) an accepted `policy-change` no longer fails the job, but it stays in the output in every format and in `clerk task summary`, with the severity `accepted` and what accepted it: `accepted by commit trailer in <commit>` or `accepted by the local list .clerk/local/accepted.json`. CI cannot tell who wrote either, so it says so and leaves the decision with the reviewer. A person's route is unchanged: run `clerk accept <id> --reason "why"`, commit, and CI passes with the change still listed. Other accepted findings are dropped from the output as before.

A squash merge keeps the trailers only if the squashed message keeps the commit bodies, which is GitHub's default.

## Why red lines cannot be accepted

CI cannot tell whether a person or an agent wrote a trailer, and git can be made to write one without naming it (`-c trailer.<x>.key=...`). So a trailer must never be able to let a secret through.

Red-line exceptions are always visible in the change itself instead: a `clerk:allow-secret` comment, or `secrets_allow` and `forbidden_allow` in the protected config. A reviewer sees them in the diff, and an agent cannot add the config entries.

## Why other rules can be switched off

A project can set any other rule to `"warn"` or `"off"` because teams differ, and a rule that is wrong for a project teaches people to ignore the clerk. The red lines (secrets, forbidden files, protected paths and hook bypasses) are different: a leaked credential cannot be un-leaked, only rotated, and the other three would let the checks themselves be switched off. So no setting, prompt or commit message switches them off.
