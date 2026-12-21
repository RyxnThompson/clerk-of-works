---
title: "Install the clerk"
description: "Install the clerk with pipx, pip, uv or mise, on any platform, and keep it up to date."
icon: lucide/download
---

You need Python 3.11 or newer and git. Git 2.38 or newer gives conflict detection between branches; older git falls back to a file-level check.

## Choose an install method

| If you                                                      | Run                                                                                                                                                                                                |
| ----------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Want it isolated from your project's packages               | `pipx install clerk-of-works`                                                                                                                                                                      |
| Want it in the current environment                          | `pip install clerk-of-works`                                                                                                                                                                       |
| Use uv                                                      | `uv tool install clerk-of-works`                                                                                                                                                                   |
| Use mise                                                    | `mise use -g pipx:clerk-of-works`                                                                                                                                                                  |
| Are on Ubuntu 22.04 or WSL, where the system Python is 3.10 | `uv tool install clerk-of-works`, `pipx install --python python3.11 clerk-of-works` or `mise use -g pipx:clerk-of-works`                                                                           |
| Want the latest unreleased code                             | `pip install "clerk-of-works @ git+https://github.com/clerk-of-works-org/clerk-of-works"` (or `git+ssh://git@github.com/...` over SSH)                                                                   |
| Work inside a department mirror, such as Artifactory        | `pip install clerk-of-works` through the mirror as usual, and set `CLERK_PACKAGE` in your pipeline if it installs differently. See [Work on a restricted network](work-on-a-restricted-network.md) |

Check it worked:

```sh
clerk doctor
```

If your agent is started from a desktop app (VS Code, Kiro IDE or WSL remote), run `clerk doctor` from inside the agent's terminal too. Desktop apps may not pass on your shell's PATH, so the hook launcher cannot find `clerk` and the guardrails silently switch off. See [#49](https://github.com/clerk-of-works-org/clerk-of-works/issues/49).

## Install on Windows

The clerk runs on Windows. Agent hooks differ by tool:

- **Claude Code** runs hooks with Git Bash, so install [Git for Windows](https://git-scm.com/downloads/win). Without it, Claude Code falls back to cmd.exe and the clerk's agent hooks will not run (commit checks still do).
- **Kiro** runs hooks with cmd.exe on Windows, so its hooks call `clerk` directly. Make sure the folder pip installs scripts into is on your `PATH`.
- **GitHub Copilot** uses the PowerShell commands in `.github/hooks/clerk.json`.
- **Git hooks** run under the shell that comes with Git for Windows.

`clerk doctor` tells you if anything is missing.

## Update to a newer release

Add `--upgrade` to the command you installed with, for example `pip install --upgrade clerk-of-works`.

Like pip, the clerk tells you when a newer release is out, with the exact command to update:

```text
clerk: a new release is available: 0.7.1 -> 0.7.2. To update, run: pip install --upgrade clerk-of-works
```

It looks at the release tags on the project's repository, or on the repository you installed from if you installed from git, using the access you already have. It checks at most once a day, in the background, so commands never wait for it. It stays quiet when you are offline, in CI, inside agent hooks and the git hooks `clerk init` installs (their launcher sets `CLERK_NO_UPDATE_CHECK=1`), and when output is not going to a terminal. `clerk doctor` checks straight away. To turn it off, set `CLERK_NO_UPDATE_CHECK=1`.

## Next

[Set up a project](set-up-a-project.md).
