# Try it in 10 minutes

This walks you through installing Clerk of Works, watching it stop a bad commit, and putting it in your pipeline. You need Python 3.11 or newer, git, and a project you can try it on. A throwaway copy is fine.

By the end you will have the clerk checking every commit and every agent action in your project.

## 1. Install it (1 minute)

You need Python 3.11 or newer. On Ubuntu 22.04 or WSL, the system Python is 3.10; see the note below. Pick whichever way suits your setup:

```sh
pip install clerk-of-works        # into the current environment
# or
pipx install clerk-of-works       # system-wide, no venv needed
# or, on Ubuntu 22.04 / WSL where the system Python is 3.10:
uv tool install clerk-of-works
pipx install --python python3.11 clerk-of-works
mise use -g pipx:clerk-of-works
```

If your agent is started from a desktop app (VS Code, Kiro IDE or WSL remote), it may not inherit your shell's PATH, so the hook launcher cannot find `clerk` and the guardrails silently switch off. Check `clerk doctor` from inside the agent's terminal; see [#49](https://github.com/RyxnThompson/clerk-of-works/issues/49).

Then check it worked:

```sh
clerk --version
```

If `clerk` is not found after `pip install`, you may need to activate the virtual environment it was installed into, or open a new terminal. `pipx` avoids this by putting `clerk` on your PATH automatically. On Windows, check the folder pip installs scripts into is on your `PATH`.

## 2. Set it up in your project (1 minute)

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

## 3. Watch it stop a bad commit (2 minutes)

Make a file with two common AI mistakes: a hard-coded key and an error that is silently swallowed.

```python
# fetch.py
import requests

API_KEY = "Hq7mK9xR2pL5nW3jBt8vYd4cFg6kZs1e"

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

## 4. If a finding is wrong (1 minute)

No check is perfect. What to do depends on the finding:

- **A value that looks like a secret but is not:** add the comment `clerk:allow-secret` to that line, where reviewers will see it. For a file that cannot hold comments, such as JSON, add its path to `secrets_allow` under `[paths]` in `.clerk/config.toml`. Note: `clerk:allow-secret` only suppresses the clerk's own scanner. Your hosting platform, such as GitHub, may have its own push protection that you need to configure separately.
- **Any other wrong blocking finding,** such as a change that must be large: a person can let that one finding through one commit, using the `id` from the output:

  ```sh
  clerk accept 3f9a2c1b7e --reason "generated lookup table"
  ```

  The commit records it, so reviewers and CI can see it. Agents cannot do this.

Red lines such as secrets cannot be accepted that way, because CI cannot tell who wrote a commit message; their exceptions always show up in the change itself. Never use `git commit --no-verify`: it skips every check, not just the wrong one. Please [report wrong findings](https://github.com/RyxnThompson/clerk-of-works/issues/new?template=false-positive.yml) so they get fixed for everyone.

## 5. Use your agent as normal (2 minutes)

Start Claude Code, Copilot or Kiro and ask it to build something. You will mostly not notice the clerk. When the agent tries something it should not, such as writing a secret, editing a protected file, skipping hooks or installing a package that does not exist, the action is blocked and the agent is told why and how to fix it. It also warns the agent as its context fills up, and will not let it say it is finished while blocking checks fail.

**You do not need to learn the commands.** The `AGENTS.md` file that `clerk init` created already teaches your agent what to run and when. You can also tell the agent directly: "run `clerk check`, `clerk coverage` and `clerk mutate` before you say you are done." The clerk's output gives you confidence the work is tested and clean, without checking every line yourself.

## 6. Put it in your pipeline (2 minutes)

```sh
clerk init --ci github   # or gitlab, or azure
```

This adds a pipeline that runs the same checks on every pull request, plus a security scan of changed code with Semgrep and, on GitHub, a check of any changed workflow files with zizmor. Commit it and open a pull request to see it run. If an agent's hooks ever fail, this is the backstop.

## 7. Where next

- `clerk doctor` shows what is set up and what is missing.
- `clerk check --all` gives a one-off health check of the whole codebase, grouped so it is not a wall of text.
- `clerk init --pack uk-public-sector` adds accessibility and public sector standards.
- When your team is used to it, `clerk check --strict` (or `fail_on = "warn"` in config) makes warnings fail too.
- [Getting started](getting-started.md) covers teams, worktrees, coverage, mutation testing and more.

## Troubleshooting

**`pip install` says "from versions: none":** your Python is older than 3.11. Ubuntu 22.04 and most WSL defaults ship Python 3.10. Use `uv tool install clerk-of-works`, `pipx install --python python3.11 clerk-of-works`, or `mise use -g pipx:clerk-of-works`.

**Git hook says "clerk-of-works is not installed":** re-run `clerk init` to get the latest hook, which finds `clerk` in a `.venv/` folder automatically. If you installed it somewhere else, use `pipx install clerk-of-works` to make it available everywhere, or add your virtual environment's `bin` folder to your shell profile.

**The clerk does not catch formatting or lint issues:** by design. The clerk checks code quality rules that linters miss (secrets, test weakening, scope violations). Run your project's linter and formatter as usual: the clerk complements them.

**`clerk check` passes but I want stricter enforcement:** add `fail_on = "warn"` to `.clerk/config.toml`, or run `clerk check --strict`. This makes warnings block too.
