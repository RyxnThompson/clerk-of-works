---
title: "Handle a wrong finding"
description: "Let a false positive through without weakening the checks."
icon: lucide/badge-alert
---

Run `clerk explain <rule>` first: most findings that look wrong are a rule doing its job. If it really is wrong, pick the narrowest fix below. Each one stays visible in review.

Never use `git commit --no-verify` to get past one finding. It skips every check, including the secret scan. The commit then has no `Clerk-Checked` line, and with `[provenance] require_checked` on, `clerk check --base` and CI report it (`unchecked-commit`).

## A value that looks like a secret but is not

The way out depends on the file:

| File                                                                         | What to do                                                                     | What it lets through                                |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------- |
| YAML, shell scripts and code                                                 | Add the comment `clerk:allow-secret` to the line                               | That line only                                      |
| `.env`, `.properties`, `.ini` and other settings files, Dockerfiles and JSON | Reword a sample first (`change-me`), or move the value out of the file         | Nothing                                             |
| The same, when neither is possible                                           | A person adds the file to [`secrets_allow`](#a-file-that-cannot-hold-comments) | Every secret in that file, real cloud keys included |

In `.env`, `.properties`, `.ini` and Dockerfiles a comment at the end of a line can become part of the value, and JSON has no comments.

Only a person adds the marker. An agent that writes it through a file tool is refused and told to ask you. That refusal is an early guard, not the control: an agent can still get the text into a file another way, so every marker a change adds is listed at the end of `clerk check`, at commit and in CI:

```text
clerk: 1 secret-allow marker added, unapproved: app/x.py:3 (AWS access key pattern)
```

The line names the file, the line and the kind of secret the marker excuses, or `no pattern detected`, and never the value. It is information for the reviewer, not a finding: it does not change the exit code, and no trailer, local list or allow list removes it. "Unapproved" means what it says. Clerk has no way to record that a person approved a marker, so read each one in review. A marker that is moved, kept or removed is not listed. One whose line changed is, because it now excuses a different value. The same list is in the JSON output (`allow_markers`), in SARIF (as tool notifications), in JUnit (`system-out`) and in the GitLab report (an `info` entry).

Use placeholder values that do not look like real vendor keys (for example `EXAMPLE_KEY_abc123` rather than `sk_live_...`), so your hosting platform's push protection does not fire either. `clerk:allow-secret` only suppresses the clerk's own scanner; GitHub and other platforms have their own push protection that you configure separately.

## A file that cannot hold comments

For a file such as a JSON export with placeholder values, add its path to `secrets_allow` under `[paths]` in `.clerk/config.toml`. This turns the whole secret check off for that file, real key formats too, so reword the value or move it out if you can.

For a file the red line forbids by name, such as a `.netrc` with no real login in it, add its path to `forbidden_allow` under `[paths]`. Its lines are still read for secrets.

Agents cannot edit `.clerk/config.toml`, so a person makes these changes.

## One wrong blocking finding, just this once

Each blocking finding shows an `id`. A person runs:

```sh
clerk accept 3f9a2c1b7e --reason "generated lookup table"
```

Your next commit skips that one finding, and records it as a `Clerk-Accepted` trailer so CI passes it too. The finding stays in every report, marked `[accepted]` with the commit and your reason, so reviewers can see it. If the commit is abandoned, run the command again.

This works for every rule except the red lines (secrets, forbidden files, protected paths and hook bypasses, and any rule a pack you use makes a red line) and the three below. It is for people: `clerk` refuses it in an agent's shell, so run it from your own terminal. An agent can still get the trailer into a commit through a file, so check the accepted findings listed in the pull request before you approve it. [Why exceptions work this way](../explanation/exceptions.md) explains the limits.

## A file the security scan cannot read

`clerk scan` warns of a changed file that Semgrep could not read. Where warnings fail, the line ends in an `id`. Follow its fix first: rename the file, save it as UTF-8 or rewrite the lines. If that is not possible, for example with Python newer than Semgrep can parse, read the file for flaws yourself, then accept that version of it with Semgrep installed:

```sh
clerk accept 3f9a2c1b7e --reason "valid Python 3.13, read by hand"
```

The next commit records it, and `clerk scan --base` then shows the finding as `[accepted]`. It ends when the file is edited. A finding that names no file ends with the next change to any file. This never works for a flaw (`security-issue`) or for a scan that did not run. For a false alarm, use Semgrep's `# nosemgrep` comment with a reason.

## A change to the config, CI or agent rules

`protected-change` and `policy-change` fail nothing, so there is nothing to accept: a person reviews the change and merges it. `unchecked-commit` can fail a check. Install the hooks (`clerk init`) and make the commit again. An acceptance of any of the three is [only shown as a claim](../explanation/exceptions.md#a-claim-changes-nothing).

## A CLI or script that is meant to print

List it under `debug_allow` in `[paths]` in `.clerk/config.toml`. The list adds to the built-in entries.

## A check that is too strict for your team

Set it to `"warn"` or `"off"` under `[checks]` in `.clerk/config.toml`. The four red lines (`secrets`, `forbidden-files`, `protected-paths` and `hook-bypass`) cannot be turned off, nor can the reports `protected-change` and `policy-change`. See [Checks](../reference/checks.md) for every rule and its default.

## Report it

Please [report the wrong finding](https://github.com/clerk-of-works-org/clerk-of-works/issues/new?template=false-positive.yml) so it gets fixed for everyone. The check output prints this link too.
