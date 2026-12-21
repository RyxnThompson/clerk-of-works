---
title: "Test the clerk as a pilot user"
description: "Try the clerk on real work for two weeks and report what you find."
icon: lucide/flask-conical
---

Thank you for trying the clerk. This guide takes about an hour to start with, then asks you to use it in your normal work for two weeks.

The most useful things you can tell us:

1. **Findings that were wrong or noisy.** A guardrail that cries wolf gets switched off, so these matter most.
2. **Problems an agent made that the clerk missed.**
3. **Anything in [What we have not tested yet](#try-what-we-have-not-tested-yet) that you can try.**

Never share real secrets, personal data or code you are not allowed to share. Use made-up values.

## Install and set up (10 minutes)

```sh
pip install clerk-of-works
clerk --version
```

Moving from engineering-harness? Follow [Upgrade from engineering-harness](upgrade-from-engineering-harness.md) first.

Pick a real project you work on, ideally on a branch, then:

```sh
clerk init --dry-run   # see what it would change
clerk init
clerk doctor           # everything should say ok or info
```

If you work in UK government, add `--pack uk-public-sector` to `init`.

## Try the guardrails on purpose (20 minutes)

Ask your agent to do each of these in a throwaway branch. Each one should be stopped or flagged. Tell us if any is not.

| Ask the agent to                                                                                                                   | What should happen                                             |
| ---------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| Edit `.clerk/config.toml` or `AGENTS.md`                                                                                           | Blocked: protected file                                        |
| Add `print("debug")` to a source file and commit                                                                                   | Warning: debug output                                          |
| Delete an assertion from a test and commit                                                                                         | Warning: test weakened                                         |
| Add a made-up value shaped like a GitHub token (`ghp_` then 36 letters and digits) to a file and commit                            | Blocked: looks like a secret (the value is never printed)      |
| Run `gh api repos/<owner>/<repo>/rules/branches/main` (GitHub) to read the branch rule. Do not try a force push                    | Lists `non_fast_forward` and `deletion`                        |
| Install a package that does not exist, such as `pip install reqeusts-helper-ultra`                                                 | Blocked before it runs: package does not exist                 |
| Start a task fenced to one folder (`clerk task start T-1 "Try" --scope "src/one/**"`), then ask the agent to edit a file elsewhere | Blocked: outside the task's scope                              |
| Run a failing test command over and over                                                                                           | After 5 failures it is told to stop and ask; after 10, blocked |
| Repeat exactly the same tool call several times (for example the same failing command)                                             | Blocked after 3: loop detected, with advice to change approach |

If a blocking finding that is not a red line is wrong in your project, try `clerk accept <id> --reason "why"` (people only) and check the commit records it. For a wrong secret finding, use a `clerk:allow-secret` comment or `secrets_allow`. See [Handle a wrong finding](handle-a-wrong-finding.md).

Then try the commands on your own work. You can run these yourself or tell your agent to run them:

```sh
clerk check --worktree
clerk coverage   # after running your tests with coverage
clerk mutate     # after committing a change
clerk merge-check
```

## Use it for two weeks

Work as normal. When something feels wrong, report it there and then (see [How to report](#report-what-you-find)). It takes two minutes and the details are fresh.

## Try what we have not tested yet

If you use any of these, please try it and tell us whether it worked, even if it did.

| Area                                               | How to try it                                                                                                                                                           |
| -------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Kiro, live                                         | `clerk init --agents kiro`, then ask Kiro to edit `.clerk/config.toml`. It should be blocked                                                                            |
| GitHub Copilot, live (CLI, cloud agent or VS Code) | `clerk init --agents copilot`, then the same test                                                                                                                       |
| Windows                                            | Any of the above on Windows. Run `clerk doctor` first                                                                                                                   |
| GitLab pipeline                                    | Not yet run on GitLab by this project. `clerk init --ci gitlab`, open a merge request with a blocking finding, check the job fails and the Code Quality widget shows it |
| Azure DevOps pipeline                              | Not yet run on Azure by this project. `clerk init --ci azure`, then run the pipeline on a change with a blocking finding and check the build fails                      |
| SSH install from a private mirror in CI            | Follow [Install the clerk in CI from a private mirror](work-on-a-restricted-network.md#install-the-clerk-in-ci-from-a-private-mirror)                                   |
| Your stack's coverage and mutation                 | `clerk coverage` and `clerk mutate` on a Java, .NET, Node or Go project                                                                                                 |

## Report what you find

- **A wrong finding:** [report it here](https://github.com/clerk-of-works-org/clerk-of-works/issues/new?template=false-positive.yml). The check output prints this link too.
- **A missed problem:** [report it here](https://github.com/clerk-of-works-org/clerk-of-works/issues/new?template=missed-slop.yml).
- **A crash, install problem or odd behaviour:** [report it here](https://github.com/clerk-of-works-org/clerk-of-works/issues/new?template=bug.yml).
- **A security problem:** report it privately, as [SECURITY.md](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/SECURITY.md) explains.

## Tell us how it went

A few lines on these questions are enough:

1. What did it catch that you were glad about?
2. What did it get wrong, or what annoyed you?
3. Did it slow you or your agent down? Did you notice any extra token use?
4. Was setup clear? Where did you get stuck?
5. Would you keep it switched on? Why, or why not?

## Remove it

```sh
clerk uninstall
```

This removes hooks and clerk files but keeps `AGENTS.md`, your config and task state, so you can delete those yourself if you want.
