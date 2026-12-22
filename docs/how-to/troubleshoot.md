---
title: "Troubleshoot"
description: "Fixes for common install, hook and configuration problems."
icon: lucide/life-buoy
---

`clerk doctor` shows what is set up and what is missing. Start there.

## `pip install` says "from versions: none"

Your Python is older than 3.11. Ubuntu 22.04 and most WSL defaults ship Python 3.10. Use `uv tool install clerk-of-works`, `pipx install --python python3.11 clerk-of-works`, or `mise use -g pipx:clerk-of-works`.

## `clerk` is not found after `pip install`

Activate the virtual environment it was installed into, or open a new terminal. `pipx` avoids this by putting `clerk` on your PATH automatically. On Windows, check the folder pip installs scripts into is on your `PATH`.

## The agent's hooks do nothing

If your agent is started from a desktop app (VS Code, Kiro IDE or WSL remote), it may not inherit your shell's PATH, so the hook launcher cannot find `clerk` and the guardrails silently switch off. Ask the agent to run `clerk doctor`. See [#49](https://github.com/clerk-of-works-org/clerk-of-works/issues/49).

On Windows, Claude Code needs Git for Windows to run the agent hooks. See [Install on Windows](install.md#install-on-windows).

## The git hook says "clerk-of-works is not installed"

Re-run `clerk init` to get the latest hook, which finds `clerk` in a `.venv/` folder automatically. If you installed it somewhere else, use `pipx install clerk-of-works` to make it available everywhere, or add your virtual environment's `bin` folder to your shell profile.

## `clerk init` says git runs hooks from outside this repository

Usually `core.hooksPath` is set for the whole machine, so git ignores this repository's own hooks folder. Run the command `clerk init` prints to give this repository its own, then run `clerk init` again. Machine-wide hooks then stop running in this repository.

## The clerk does not catch formatting or lint issues

This is by design. The clerk checks what linters miss: secrets, test weakening, scope violations and AI-specific mistakes. Run your project's linter and formatter as usual. `clerk init --ci` writes your detected lint command into the pipeline, and `clerk doctor` warns if no pipeline runs a linter or type checker.

## `clerk check` passes but I want stricter enforcement

Add `fail_on = "warn"` under `[checks]` in `.clerk/config.toml`, or run `clerk check --strict`. Warnings then block too.

## A finding is wrong

See [Handle a wrong finding](handle-a-wrong-finding.md).
