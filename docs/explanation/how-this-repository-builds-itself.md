---
title: "How this repository builds itself"
description: "How this repository uses the clerk to build itself."
icon: lucide/hammer
---

The clerk is built with the clerk, mostly by AI agents, directed by a person who is accountable for what merges. These are the parts of the workflow worth copying, and why each one is there.

**Rules in the repository, not in people's heads.** [`AGENTS.md`](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/AGENTS.md) holds only the rules an agent would not guess: red lines, architecture constraints (the core package uses only the standard library) and the exact commands to run. Everything else lives in skills that load when needed.

**Strict on new code only.** [`.clerk/config.toml`](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/.clerk/config.toml) sets `ci_fail_on = "warn"`. A pull request can't add a warning, but nobody is forced to fix old code to get a change in.

**CI's verdict, heard early.** Ten quality checks block locally too, at commit and at the end of an agent's turn, not only in CI: `test-weakening`, `debug-statements`, `swallowed-error`, `commented-out-code`, `todo-without-ticket`, `invented-import`, `complexity`, `long-function`, `deep-nesting` and `many-parameters`. Three stay warnings locally, because one commit is not the whole change: `change-size` (the branch total is what matters), `untested-change` (the test can land in the next commit) and `duplication` (it can span commits). CI still fails on all three. `agents-md-size` is a warning too. Before each push, the pre-push hook runs the team checks (`conflicts`, `shared-core`), then `deps` (new dependencies looked up online), `scan` (the security scan on the changed lines) and `merge-check` (the tests and lint run on the branch merged onto main, which takes as long as a test run).

**Prove it, don't claim it.** Before opening a pull request, an agent follows the [self-review skill](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/.agents/skills/self-review/SKILL.md): read the whole issue thread first, run the change the way a user would (through the real hook launcher, with a minimal PATH, on a real git repository), try to break it (Windows, parallel tool calls, other people's commits, Ctrl+C), then run `clerk check --base origin/main` and the evals. The commands and their output go in the pull request's **Evidence** section. A reviewer reruns the risky ones rather than taking them on trust.

**One issue per pull request, one fresh session per issue.** Small pull requests are easier to review, and a fresh session stops one task's assumptions leaking into the next.

**Plain-language direction.** The maintainer rarely types a clerk command. Work is driven by short prompts such as "pick up issue 88", "review the latest PR", "rereview" or "is it ready to merge?", and the agents run the commands, as described in [Talk to your agent, not the terminal](how-it-works.md#talk-to-your-agent-not-the-terminal).

**Review in layers.** Review can come from three places, and you choose how many a change needs: the author's own self-review, a second agent session that reviews without the author's context, and a person. Here every change gets the self-review and a second agent's review, with line-by-line comments, probes that reproduce each problem, and approval only when the probes pass. The maintainer, who is accountable for the code, reviews and merges. The second reviewer has caught things the author's own tests missed: processes left running after a timeout, a block lost on Windows when two hooks overlapped, and an eval that passed without the fix it was meant to guard.

**Tests that fail without the fix.** Every bug fix comes with a test, and the evidence shows that test failing on the old code. The evals in [`evals/`](https://github.com/clerk-of-works-org/clerk-of-works/tree/main/evals) cover the rules end to end, both cases that must be caught and clean changes that must stay quiet.

**A record of what each change took.** Issues are raised with the [work item form](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/.github/ISSUE_TEMPLATE/work-item.yml), which fixes the type, risk and complexity before work starts and recommends a model tier. Each pull request has a Delivery record naming the model and what was used, as described in [Record what the work took](../how-to/record-what-the-work-took.md). We are testing whether this history can forecast the time and cost of the next change.

**Changelog fragments.** Each pull request adds one line in `changelog.d/<issue>.<type>.md` instead of editing `CHANGELOG.md`, so pull requests don't conflict. `python scripts/changelog.py <version> --apply` assembles them at release time.

**Dogfooding finds real issues.** The clerk's own pre-push check, Stop hook and self-check have each found bugs in the clerk while we built it. When something about the workflow is awkward for us, it becomes an issue.

## Adopting it in stages

You don't need all of this on day one. A sensible order is:

1. CI with `clerk init --ci`.
2. Agent hooks and `AGENTS.md`.
3. `ci_fail_on = "warn"`.
4. An Evidence section in your pull request template.
5. A second review (another agent session without the author's context, a person, or both) for anything that matters.
