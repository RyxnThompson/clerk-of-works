# Building the clerk into how you work

[Getting started](getting-started.md) lists the commands. This guide is about the workflow around them: how the pieces fit together, what a good day looks like for one person and for a team, and how this repository uses the clerk to build itself. If you learn best by example, skip to [the worked example](#worked-example-how-this-repository-builds-itself).

## How it works

The same checks run in three places. Each catches what the one before it missed.

| Layer | When it runs | What it is for | If it is missing |
| --- | --- | --- | --- |
| **Agent hooks** | Before and after each agent action, and when the agent says it is done | Early feedback, so the agent fixes problems while it still has the context | The agent works without guardrails; commits and CI still check everything |
| **Git hooks** | On each commit, push and commit message | A person's last check before work is shared | CI still checks everything |
| **CI** | On every pull request | Enforcement: nothing merges without passing | Nothing enforces the rules |

Agent hooks and git hooks **fail open**: if the clerk is not installed, or has a bug, they say so and let you carry on. CI is the layer that must not be skipped. Set it up first if you can only do one thing.

A few rules never bend, in any layer: secrets, forbidden files (such as `.env`), protected paths (the clerk's own config and your CI files) and skipping hooks with `--no-verify`. Everything else can be tuned in `.clerk/config.toml`, and a person can accept a wrong finding once, on record, with `clerk accept <id>`. Agents cannot accept findings.

The clerk only looks at what changes. Existing code never blocks you, so you can add it to a large old codebase on day one.

## Talk to your agent, not the terminal

You don't have to learn the commands. The clerk is built so that people work in plain language and agents run the commands. `AGENTS.md` and the skills teach the agent which commands to run and when, and the hooks enforce the rules whether or not anyone remembers them.

In practice you give short instructions and the agent does the rest:

| You say | The agent does |
| --- | --- |
| "Pick up issue 88" | Reads the issue and its comments, starts a task, writes a failing test, fixes it, runs `clerk check --base origin/main` and the evals, follows the self-review skill, and opens a pull request with the evidence |
| "Review PR 99" | Checks out the branch, reruns the evidence, probes the risky cases, and leaves line-by-line comments. Best done by a second agent session that didn't write the code |
| "Rereview" | Checks what changed since its last review, resolves fixed comments, and raises anything new |
| "Is PR 99 ready to merge?" | Checks CI is green, the branch merges cleanly, and reports whether it is ready for a human to merge |
| "Why was that blocked?" | Runs `clerk explain <rule>` and tells you |
| "Release 0.7.2" | Assembles the changelog, bumps the version and opens the release pull request |

You are accountable for the code, so you decide how much to hand over. A person merges: the accountable human reviews an exact revision and decides it goes in. Agents prepare the evidence, confirm CI is green and the branch merges cleanly, and report when a pull request is ready, but they do not merge. This is enforced by the platform (branch protection rules and who holds merge rights), not by the clerk. A few other decisions also stay with a person: accepting a wrong finding and approving shared-core changes. The clerk enforces those: agents can't run `clerk accept` or `clerk approve`, or edit the clerk's config or CI files.

The commands in the rest of this guide are what the agent runs on your behalf. They are listed so you know what is happening, and so you can run one yourself when you want to.

## Working on your own

### Set up once

```sh
pip install clerk-of-works      # or pipx, uv tool or mise; see getting started
cd your-project
clerk init --ci github          # or gitlab, azure; adds the pipeline as well as the hooks
clerk doctor                    # check everything is connected
git add -A && git commit -m "Add clerk-of-works"
```

Then run `clerk doctor` **from inside your agent** (ask it to run the command). Agents started from a desktop app often have a different PATH from your terminal, and `doctor` tells you if the hooks cannot find the clerk.

### A good loop

1. **Start a task** so the next session can pick up where this one stopped:
   `clerk task start PAY-12 "Refund flow"`. List what "done" means:
   `clerk task feature PAY-12 add "refund API returns 201"`.
2. **Let the agent work.** You mostly won't run clerk commands. When the agent tries something risky (an invented package, a secret, an edit outside the task's scope, deleting assertions) the hook tells it what to fix. When it says it is done, the stop hook checks its uncommitted and committed work and sends it back if anything blocks.
3. **Before you commit**, `clerk check --worktree` shows the same findings the commit hook will.
4. **Before you open a pull request**, check the whole branch, not just what is uncommitted:
   `clerk check --base origin/main`. For changes that matter, also run
   `clerk coverage` (after your tests write a coverage report) and `clerk mutate`.
5. **Log progress** at the end of a session:
   `clerk task log PAY-12 "API done, UI next"`, and mark features done as their tests pass.

`AGENTS.md` already teaches agents this loop, so a good agent does most of it without being asked. The stop hook also reminds it to start a task and log progress in repositories that use tasks.

### When a finding is wrong

Run `clerk explain <rule>` first: most findings that look wrong are a rule doing its job. If it really is wrong, accept it with `clerk accept <id>` (the id is shown next to the finding) and a reason. The next commit records who accepted it and why. If a rule is wrong for your whole project, change its severity in `.clerk/config.toml`, and [report the false positive](https://github.com/RyxnThompson/clerk-of-works/issues/new?template=false-positive.yml).

## Working in a team

Everything in the solo loop still applies. A team adds three things: shared rules, awareness of each other's work, and a record of who did what.

### Share the rules

Commit everything `clerk init` creates: `AGENTS.md`, `.clerk/config.toml`, `.clerk/bin/hook`, the agent hook settings, the skills and the pipeline. Each person runs `clerk init` once after cloning to install their own git hooks. Someone who hasn't installed the clerk is not locked out: their hooks say it is missing, and CI still checks their pull requests.

Decide together:

- **Which packs** apply, for example `packs = ["uk-public-sector"]` for accessibility and government standards.
- **Whether warnings fail CI.** `ci_fail_on = "warn"` under `[checks]` makes warnings fail in CI, but only on lines a pull request adds. Existing code never fails the build, and new code has to be clean. New projects get this from `clerk init`, and this repository uses it. Set it back to `"block"` (the default) if you only want blocking findings to fail CI.
- **What is shared core.** List migrations, schemas and API contracts under `[paths] shared_core`. Agents need a person's `clerk approve <path>` before they change them, and teammates are warned when a branch touches them.
- **Who is accountable.** Commits made with agent help get `AI-Assisted-By` and `Accountable-Human` trailers. If your git identity is shared or a bot, each person sets `CLERK_ACCOUNTABLE` to their own name. When you squash-merge, keep the commit messages in the squash commit's description: a squash that keeps only the title drops these lines from your main branch for good. Reports such as `clerk task summary` read the lines wherever a squash merge leaves them in the message.

### See each other's work

- **Before each push**, the clerk checks your branch against every active branch for real merge conflicts and shared-core changes. It only reports conflicts in files your branch changes, so you are not blamed for other people's.
- **`clerk team status --fetch`** shows active branches, conflicts and task progress. Set `git config fetch.prune true` so merged branches drop out.
- **At the start of each agent session**, a short brief tells the agent who else is working nearby and on what.
- **Several agents at once:** `clerk task start PAY-12 "Refund flow" --worktree` gives each task its own branch, folder, ports and database suffix, so agents don't collide. Add `--scope 'src/payments/**'` to fence the agent into the files the task needs.
- **Before merging something risky:** `clerk merge-check` tests your branch merged with the latest `main`, and `clerk team merge-gate` tests all active branches merged together.

### Keep a record

- `clerk decide "Use Postgres for sessions because..." --task PAY-12` adds to a shared decisions log that only grows.
- `clerk task summary` writes task progress, AI-assisted share and accepted findings as Markdown. The pipelines from `clerk init --ci` add it to each run's summary, which gives reviewers and assurance teams the evidence without extra work.
- `clerk task finish PAY-12` tidies up a worktree task after it merges.

### Record what the work took

If each piece of work records what kind it was and what produced it, you can forecast the next one from your own history instead of estimating by gut: "normal-risk bug fixes are usually merged within a day". Your hosting platform already records when an issue was raised and when a pull request was opened, reviewed and merged. Three things are missing unless you add them.

- **What kind of work it was, judged before it started.** Give every issue a type (feature, bug, hardening, docs, chore), a risk (red-line, high, normal, low) and a complexity (small, medium, large), from fixed lists so that code can read them later. Free text cannot be grouped.
- **Which model did it.** Set `CLERK_MODEL` to the exact model id in each agent session, and the commit label names it: `AI-Assisted-By: Claude Code (model-id)`. The tool's name alone will not tell you later whether a cheaper model was good enough.
- **What it used.** How many agent sessions, and the tokens or cost where the tool reports them. Put these in the pull request.

A starting point for which model to use. Tiers are named by role, not by vendor, because model names change faster than this guide:

| The issue is | Implement with | Review with |
| --- | --- | --- |
| Small, normal or low risk | The fast, cheap tier | The standard tier |
| Medium, normal or low risk | The standard tier | The strongest tier |
| Large | The strongest tier to plan, the standard tier to implement. Split it if you can | The strongest tier |
| High risk or red-line, any size | The strongest tier | The strongest tier, a different model from the author where you can, and a person's close read |

Writing code is high volume, so that is where a cheaper model saves money. Judging code is where a stronger model earns its cost. Treat the table as a recommendation to test: once you have a few dozen items of one kind, compare how many review rounds each tier needed.

Two limits. What an author types into a pull request is a claim, not evidence: take times from the platform and treat the rest as a report. And numbers from one project do not transfer to another; each project needs its own history.

## Worked example: how this repository builds itself

The clerk is built with the clerk, mostly by AI agents, directed by a person who is accountable for what merges. These are the parts of our workflow worth copying.

**Rules in the repository, not in people's heads.** [`AGENTS.md`](../AGENTS.md) holds only the rules an agent would not guess: red lines, architecture constraints (the core package uses only the standard library) and the exact commands to run. Everything else lives in skills that load when needed.

**Strict on new code only.** [`.clerk/config.toml`](../.clerk/config.toml) sets `ci_fail_on = "warn"`. A pull request can't add a warning, but nobody is forced to fix old code to get a change in.

**Prove it, don't claim it.** Before opening a pull request, an agent follows the [self-review skill](../.agents/skills/self-review/SKILL.md): read the whole issue thread first, run the change the way a user would (through the real hook launcher, with a minimal PATH, on a real git repository), try to break it (Windows, parallel tool calls, other people's commits, Ctrl+C), then run `clerk check --base origin/main` and the evals. The commands and their output go in the pull request's **Evidence** section. A reviewer reruns the risky ones rather than taking them on trust.

**One issue per pull request, one fresh session per issue.** Small pull requests are easier to review, and a fresh session stops one task's assumptions leaking into the next.

**Plain-language direction.** The maintainer rarely types a clerk command. Work is driven by short prompts such as "pick up issue 88", "review the latest PR", "rereview" or "is it ready to merge?", and the agents run the commands, as described in [Talk to your agent, not the terminal](#talk-to-your-agent-not-the-terminal).

**Review in layers.** Review can come from three places, and you choose how many a change needs: the author's own self-review (above), a second agent session that reviews without the author's context, and a person. Here every change gets the self-review and a second agent's review, with line-by-line comments, probes that reproduce each problem, and approval only when the probes pass. The maintainer, who is accountable for the code, reviews and merges. The second reviewer has caught things the author's own tests missed: processes left running after a timeout, a block lost on Windows when two hooks overlapped, and an eval that passed without the fix it was meant to guard.

**Tests that fail without the fix.** Every bug fix comes with a test, and the evidence shows that test failing on the old code. The evals in [`evals/`](../evals) cover the rules end to end, both cases that must be caught and clean changes that must stay quiet.

**A record of what each change took.** Issues are raised with the [work item form](../.github/ISSUE_TEMPLATE/work-item.yml), which fixes the type, risk and complexity before work starts and recommends a model tier. Each pull request has a Delivery record naming the model and what was used, as described in [Record what the work took](#record-what-the-work-took). We are testing whether this history can forecast the time and cost of the next change.

**Changelog fragments.** Each pull request adds one line in `changelog.d/<issue>.<type>.md` instead of editing `CHANGELOG.md`, so pull requests don't conflict. `python scripts/changelog.py <version> --apply` assembles them at release time.

**Dogfooding finds real issues.** The clerk's own pre-push check, Stop hook and self-check have each found bugs in the clerk while we built it. When something about the workflow is awkward for us, it becomes an issue.

You don't need all of this on day one. A sensible order is: CI with `clerk init --ci`, then agent hooks and `AGENTS.md`, then `ci_fail_on = "warn"`, then an Evidence section in your pull request template, then a second review (another agent session without the author's context, a person, or both) for anything that matters.
