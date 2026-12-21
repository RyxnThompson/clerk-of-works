---
title: "Work on your own with the clerk"
description: "Set up the clerk for one person and follow a day-to-day loop."
icon: lucide/user
---

This guide sets up the clerk for one person and gives a day-to-day loop. You rarely type these commands yourself: `AGENTS.md` teaches your agent to run them, and you can ask it in plain language ("run the checks before you say you are done"). See [Talk to your agent, not the terminal](../explanation/how-it-works.md#talk-to-your-agent-not-the-terminal).

## Set up once

```sh
pipx install clerk-of-works     # or pip, uv tool or mise; see Install the clerk
cd your-project
clerk init --ci github          # or gitlab, azure (not yet run on those platforms); adds the pipeline as well as the hooks
clerk doctor                    # check everything is connected
git add -A && git commit -m "Add clerk-of-works"
```

Then run `clerk doctor` from inside your agent (ask it to run the command). Agents started from a desktop app often have a different PATH from your terminal, and `doctor` tells you if the hooks cannot find the clerk.

## Follow the loop

1. **Start a task** so the next session can pick up where this one stopped:

    ```sh
    clerk task start PAY-12 "Refund flow"
    clerk task feature PAY-12 add "refund API returns 201"
    ```

    The feature list says what "done" means.

2. **Let the agent work.** When the agent tries something risky (an invented package, a secret, an edit outside the task's scope, deleting assertions) the hook tells it what to fix. When it says it is done, the stop hook checks its uncommitted and committed work and sends it back if anything blocks.

3. **Before you commit**, run `clerk check --worktree` to see the same findings the commit hook will.

4. **Before you open a pull request**, check the whole branch, not just what is uncommitted:

    ```sh
    clerk check --base origin/main
    ```

    For changes that matter, also run `clerk coverage` (after your tests write a coverage report) and `clerk mutate`.

5. **Log progress** at the end of a session, and mark features done as their tests pass:

    ```sh
    clerk task log PAY-12 "API done, UI next"
    clerk task feature PAY-12 done 1
    ```

A good agent does most of this without being asked. The stop hook also reminds it to start a task and log progress in repositories that use tasks.

## Run the deeper checks

| You want to                        | Run (or tell your agent to run)                                                                                                                                        |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Check your new code is tested      | Run your tests with coverage (for example `coverage run -m pytest && coverage xml`, or `jest --coverage`), then `clerk coverage`. It only judges the lines you changed |
| Check your tests would catch a bug | `clerk mutate`. It runs your test suite once per mutant, so use it before review rather than on every commit                                                           |
| Check new code for security flaws  | `pip install semgrep`, then `clerk scan`                                                                                                                               |
| Check new packages are real        | `clerk deps`                                                                                                                                                           |

[Commands](../reference/commands.md) lists every command and what it does.

## When a finding is wrong

See [Handle a wrong finding](handle-a-wrong-finding.md).
