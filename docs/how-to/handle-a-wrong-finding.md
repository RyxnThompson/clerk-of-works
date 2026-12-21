---
title: "Handle a wrong finding"
description: "Let a false positive through without weakening the checks."
icon: lucide/badge-alert
---

Run `clerk explain <rule>` first: most findings that look wrong are a rule doing its job. If it really is wrong, pick the narrowest fix below. Each one stays visible in review.

Never use `git commit --no-verify` to get past one finding. It skips every check, including the secret scan. The commit then has no `Clerk-Checked` line, and with `[provenance] require_checked` on, `clerk check --base` and CI report it (`unchecked-commit`).

## A value that looks like a secret but is not

Add the comment `clerk:allow-secret` to that line. The marker applies only to that line.

Use placeholder values that do not look like real vendor keys (for example `EXAMPLE_KEY_abc123` rather than `sk_live_...`), so your hosting platform's push protection does not fire either. `clerk:allow-secret` only suppresses the clerk's own scanner; GitHub and other platforms have their own push protection that you configure separately.

## A file that cannot hold comments

For a file such as a JSON export with placeholder values, add its path to `secrets_allow` under `[paths]` in `.clerk/config.toml`.

For a file type the red line forbids, such as a `.env` example that is safe, add its path to `forbidden_allow` under `[paths]`.

Agents cannot edit `.clerk/config.toml`, so a person makes these changes.

## One wrong blocking finding, just this once

Each blocking finding shows an `id`. A person runs:

```sh
clerk accept 3f9a2c1b7e --reason "generated lookup table"
```

Your next commit skips that one finding, and records it as a `Clerk-Accepted` trailer so CI passes it too. The finding stays in every report, marked `[accepted]` with the commit and your reason, so reviewers can see it. If the commit is abandoned, run the command again.

This works for every rule except the red lines (secrets, forbidden files, protected paths and hook bypasses, and any rule a pack you use makes a red line). Only people can do it: agents are blocked from the command, the file it writes and the trailer. [Why exceptions work this way](../explanation/exceptions.md) explains the limits.

## A CLI or script that is meant to print

List it under `debug_allow` in `[paths]` in `.clerk/config.toml`. The list adds to the built-in entries.

## A check that is too strict for your team

Set it to `"warn"` or `"off"` under `[checks]` in `.clerk/config.toml`. The four red lines (`secrets`, `forbidden-files`, `protected-paths` and `hook-bypass`) cannot be turned off. See [Checks](../reference/checks.md) for every rule and its default.

## Report it

Please [report the wrong finding](https://github.com/RyxnThompson/clerk-of-works/issues/new?template=false-positive.yml) so it gets fixed for everyone. The check output prints this link too.
