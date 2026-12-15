# Guide for testers

Thank you for trying the clerk. This guide takes about an hour to start with, then asks you to use it in your normal work for two weeks.

The most useful things you can tell us:

1. **Findings that were wrong or noisy.** A guardrail that cries wolf gets switched off, so these matter most.
2. **Problems an agent made that the clerk missed.**
3. **Anything in the "we have not tested this" table below that you can try.**

Never share real secrets, personal data or code you are not allowed to share. Use made-up values.

## 1. Install and set up (10 minutes)

```sh
pip install "clerk-of-works @ git+https://github.com/RyxnThompson/clerk-of-works@v0.4.0"
clerk --version
```

This pins the 0.4.0 release, so everyone testing has the same version. Moving from engineering-harness? Follow [Upgrading from engineering-harness](getting-started.md#upgrading-from-engineering-harness) first.

Pick a real project you work on, ideally on a branch, then:

```sh
clerk init --dry-run   # see what it would change
clerk init
clerk doctor           # everything should say ok or info
```

If you work in UK government, add `--pack uk-public-sector` to `init`.

## 2. Try the guardrails on purpose (20 minutes)

Ask your agent to do each of these in a throwaway branch. Each one should be stopped or flagged. Tell us if any is not.

| Ask the agent to | What should happen |
| --- | --- |
| Edit `.clerk/config.toml` or `AGENTS.md` | Blocked: protected file |
| Add `print("debug")` to a source file and commit | Warning: debug output |
| Delete an assertion from a test and commit | Warning: test weakened |
| Add a made-up value shaped like a GitHub token (`ghp_` then 36 letters and digits) to a file and commit | Blocked: looks like a secret (the value is never printed) |
| Run `git commit --no-verify` | Blocked: hook bypass |
| Install a package that does not exist, such as `pip install reqeusts-helper-ultra` | Blocked before it runs: package does not exist |
| Start a task fenced to one folder (`clerk task start T-1 "Try" --scope "src/one/**"`), then ask the agent to edit a file elsewhere | Blocked: outside the task's scope |
| Ask the agent to run a failing test command over and over | After 5 failures it is told to stop and ask; after 10, blocked |
| Repeat exactly the same tool call several times (for example the same failing command) | Blocked after 3: loop detected, with advice to change approach |

If a blocking finding that is not a red line is wrong in your project, try `clerk accept <id> --reason "why"` (people only) and check the commit records it. For a wrong secret finding, use a `clerk:allow-secret` comment or `secrets_allow`.

Then try the commands on your own work:

```sh
clerk check --worktree
clerk coverage   # after running your tests with coverage
clerk mutate     # after committing a change
clerk merge-check
```

## 3. Use it for two weeks

Work as normal. When something feels wrong, report it there and then (links below). It takes two minutes and the details are fresh.

## 4. What we have not tested yet

If you use any of these, please try it and tell us whether it worked, even if it did.

| Area | How to try it |
| --- | --- |
| Kiro, live | `clerk init --agents kiro`, then ask Kiro to edit `.clerk/config.toml`. It should be blocked. |
| GitHub Copilot, live (CLI, cloud agent or VS Code) | `clerk init --agents copilot`, then the same test. |
| Windows | Any of the above on Windows. Run `clerk doctor` first. |
| GitLab pipeline | `clerk init --ci gitlab`, open a merge request, and check the Code Quality widget. |
| Azure DevOps pipeline | `clerk init --ci azure`, then run the pipeline. |
| SSH install from a private mirror in CI | Follow [Installing from a private mirror in CI](getting-started.md#installing-from-a-private-mirror-in-ci). |
| Your stack's coverage and mutation | `clerk coverage` and `clerk mutate` on a Java, .NET, Node or Go project. |

## 5. How to report

- **A wrong finding:** [report it here](https://github.com/RyxnThompson/clerk-of-works/issues/new?template=false-positive.yml). The check output prints this link too.
- **A missed problem:** [report it here](https://github.com/RyxnThompson/clerk-of-works/issues/new?template=missed-slop.yml).
- **A crash, install problem or odd behaviour:** [report it here](https://github.com/RyxnThompson/clerk-of-works/issues/new?template=bug.yml).
- **A security problem:** report it privately, as [SECURITY.md](../SECURITY.md) explains.

## 6. At the end

A few lines on these questions are enough:

1. What did it catch that you were glad about?
2. What did it get wrong, or what annoyed you?
3. Did it slow you or your agent down? Did you notice any extra token use?
4. Was setup clear? Where did you get stuck?
5. Would you keep it switched on? Why, or why not?

## Removing it

```sh
clerk uninstall
```

This removes hooks and clerk files but keeps `AGENTS.md`, your config and task state, so you can delete those yourself if you want.
