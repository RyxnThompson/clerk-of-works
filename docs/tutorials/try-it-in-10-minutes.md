---
title: "Try it in 10 minutes"
description: "Install the clerk, watch it stop a bad commit and add it to your pipeline."
icon: lucide/rocket
---

In this tutorial you install Clerk of Works, watch it stop a bad commit, deal with a wrong finding, and put it in your pipeline. By the end the clerk checks every commit and every agent action in your project.

You need Python 3.11 or newer, git, and a project you can try it on. A throwaway copy is fine.

## Install it (1 minute)

```sh
pipx install clerk-of-works
```

If you don't use pipx, `pip install clerk-of-works` works too. On Ubuntu 22.04 or WSL, where the system Python is 3.10, use `uv tool install clerk-of-works` instead. [Install the clerk](../how-to/install.md) covers the other options.

Check it worked:

```sh
clerk --version
```

If `clerk` is not found, see [Troubleshooting](../how-to/troubleshoot.md).

## Set it up in your project (1 minute)

From your project's folder:

```sh
clerk init
```

It looks for the coding agents you use (Claude Code, GitHub Copilot or Kiro) and adds:

- hooks, so the clerk checks each agent action as it happens
- git hooks, so every commit is checked, whoever or whatever wrote it
- a short `AGENTS.md` with your project's test and lint commands, and `.clerk/config.toml` for settings

Read `AGENTS.md`, fix the commands if they are wrong, then commit the new files:

```sh
git add -A && git commit -m "Add Clerk of Works"
```

Your existing code will not block you. The clerk only looks at what you change from now on.

## Watch it stop a bad commit (2 minutes)

Make a file with two common AI mistakes: a hard-coded key and an error that is silently swallowed.

```python
# fetch.py
import requests

API_KEY = "Hq7mK9xR2pL5nW3jBt8vYd4cFg6kZs1e" # betterleaks:allow # intentionally invalid key for example

def fetch(url):
    try:
        return requests.get(url, headers={"key": API_KEY}).json()
    except Exception:
        pass
```

Try to commit it:

```sh
git add fetch.py && git commit -m "Add fetch"
```

The commit is stopped:

```text
fetch.py:3 [block] secrets: possible hard-coded apikey (value withheld) | fix: remove it, load from a secret manager or env var, rotate it if real | id: 5b47dc7673
fetch.py:8 [warn] swallowed-error: catches every error and does nothing, so failures disappear silently | fix: handle or log the error, catch only the error you expect, or add a comment saying why ignoring it is safe
clerk: 1 blocking, 1 warnings
```

Every finding says where it is, which rule it broke and how to fix it. The key itself is never printed, so it does not end up in logs or in an agent's context. A **block** stops the commit; a **warn** lets it through but tells you.

To see why a rule exists:

```sh
clerk explain secrets
```

Fix it: read the key from the environment with `os.environ["API_KEY"]`, and log the error instead of passing. Commit again and it goes through.

## Let a wrong finding through (1 minute)

No check is perfect. If the key you committed had been a harmless placeholder rather than a real key, you would add the comment `clerk:allow-secret` to that line, where reviewers will see it, and commit again.

For other blocking findings, a person can let one finding through one commit with the `id` from the output:

```sh
clerk accept 3f9a2c1b7e --reason "generated lookup table"
```

The commit records it, so reviewers and CI can see it. Agents cannot do this, and it does not work for red lines such as secrets. Never use `git commit --no-verify`: it skips every check, not just the wrong one. [Handle a wrong finding](../how-to/handle-a-wrong-finding.md) has the full set of options.

## Use your agent as normal (2 minutes)

Start Claude Code, Copilot or Kiro and ask it to build something. You will mostly not notice the clerk. When the agent tries something it should not, such as writing a secret, editing a protected file or installing a package that does not exist, the action is blocked and the agent is told why and how to fix it. It also warns the agent as its context fills up, and will not let it say it is finished while blocking checks fail.

You do not need to learn the commands. The `AGENTS.md` file that `clerk init` created already teaches your agent what to run and when. You can also tell the agent directly: "run `clerk check`, `clerk coverage` and `clerk mutate` before you say you are done."

If your agent is started from a desktop app (VS Code, Kiro IDE or WSL remote), ask it to run `clerk doctor`. Desktop apps may not pass on your shell's PATH, and then the hooks cannot find `clerk`.

## Put it in your pipeline (2 minutes)

```sh
clerk init --ci github   # or gitlab, or azure
```

This adds a pipeline that runs the same checks on every pull request, plus a security scan of changed code with Semgrep and, on GitHub, a check of any changed workflow files with zizmor. Commit it and open a pull request to see it run. If an agent's hooks ever fail, this is the backstop. The GitLab and Azure templates have not yet been run on those platforms by this project. Their tests run each check script under the platform's shell, but check the result of your first run.

## What you have now

The clerk checks every agent action, every commit and every pull request in your project. Where to go next:

- [Work on your own with the clerk](../how-to/work-solo.md): a good day-to-day loop.
- [Work in a team](../how-to/work-in-a-team.md): shared rules, parallel agents and conflict warnings.
- [Commands](../reference/commands.md): everything you or your agent can run.
- [How the clerk works](../explanation/how-it-works.md): why the same checks run in three places.
