---
title: "Configuration"
description: "Every setting in .clerk/config.toml and the environment variables the clerk reads."
icon: lucide/settings
---

You should not need to change anything to get started: the defaults work for most projects. This page lists the settings for when you want to tune a check or change a threshold.

`.clerk/config.toml` is merged over the built-in defaults. Only set what you want to change. Agents cannot edit it, because it is a protected file.

Settings apply in order: built-in defaults, then [standards packs](#packs), then this file. Rule severities are listed in [Checks](checks.md).

## What fails a check

| Setting               | Default                                                   | Effect                                                                                                                                                                                  |
| --------------------- | --------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[checks] fail_on`    | `"block"`                                                 | Only blocking findings fail a commit, CI or the stop guard; warnings are shown but let work through. `"warn"` makes warnings fail too. `clerk check --strict` does the same for one run |
| `[checks] ci_fail_on` | `"block"` (`clerk init` writes `"warn"` for new projects) | `"warn"` makes warnings fail only in CI on a branch, for the lines it adds, so commits stay gentle while pull requests stay clean                                                       |

The clerk recognises CI from `CI` (set by GitHub, GitLab, Bitbucket and CircleCI), `TF_BUILD` (Azure Pipelines), `JENKINS_URL` and `TEAMCITY_VERSION`.

## A setting the clerk cannot use

A config the clerk cannot use, whole or in part, never passes unnoticed and never switches a guard off. The default stands in for the part that cannot be used, and only for that part: in a list, the bad item is dropped and the rest is kept. `clerk check` then reports a [`not-checked`](checks.md) finding for `.clerk/config.toml`. No setting lowers it and no acceptance clears it: a person corrects the file.

| It blocks                                                                                                                 | It warns                               |
| ------------------------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| The file cannot be read, is not UTF-8, is not valid TOML, or is a link                                                    | Any other name the clerk does not know |
| A section that is not a table, or a value of the wrong type                                                               |                                        |
| A value outside a fixed list: a severity, `fail_on`, `ci_fail_on`, `change_count`, `require_checked` or a `pre_push` step |                                        |
| A `ticket_pattern` that is not a valid regular expression, or an unknown pack                                             |                                        |
| A known name in the wrong place, such as `packs` under `[checks]`                                                         |                                        |
| A name that looks like a misspelling of a known one, such as `fial_on`                                                    |                                        |

An unknown name only warns, because the installed clerk may be older than the setting. Like any warning, it still fails a check where `fail_on` or `ci_fail_on` is `"warn"`.

Counts must be whole numbers, though `20.0` is read as 20. Percentages, shares and lengths of time may be fractions. A byte order mark is fine. A wrong `change_count` or `require_checked` gets a stricter value than the default (`"all"` and `"warn"`), so a typo never relaxes it.

On a branch (`--base`, and the pre-push `ci` step), the config reported on is the one merging would leave: the branch's own copy if it changed the file, otherwise the one at the tip of the base. So the branch that repairs a broken config is not blocked by it.

`clerk doctor` lists every problem. `scan`, `coverage`, `deps`, `mutate`, `overlap`, `merge-check` and `pre-push` print them on stderr and keep their exit codes. Agent hooks keep working on the defaults, and tell the agent once per session to tell you.

## Which config a branch is judged by

`clerk check --base <ref>`, `clerk scan --base <ref>` and `clerk coverage --base <ref>` read `.clerk/config.toml` as committed at `<ref>`, not the copy on the branch, so a pull request cannot relax the rules CI judges it by. A change to the config is reported as [`protected-change` and `policy-change`](checks.md#changes-to-what-judges-a-change) instead, which fail nothing. The config comes from the tip of `<ref>` (the rules in force now), while the diff starts where the branch left it. If `<ref>` cannot be read, the clerk says so and uses the default rules.

Commit-time and worktree checks use the working copy, so you can try a config change locally.

A pull request that needs its own config change to pass, such as a new `debug_allow` path or a higher size limit, cannot pass CI in one step. Merge the config change first, in its own pull request.

Git attributes cannot hide a change's own lines either: a file git calls binary only because of `binary` or `-diff` that the change itself adds is read as text, and diff drivers (`textconv`) are ignored. Attributes already committed on the base (or at `HEAD`, for a commit) are the project's policy, like its config, so vendored or generated files it marks stay skipped. A NUL byte cannot hide them either: a file git calls binary for one, but that still reads as text, is read as text and reported as [`binary-text`](checks.md#code-quality). One that does not read as text, in no format the clerk knows, is reported as [`unknown-binary`](checks.md#code-quality).

To add files in a rare format, a person can accept the finding for one file, or mark the path on the main branch first, in its own pull request:

```gitattributes
data/*.rare binary
```

The secret scan still reads marked files. `[checks] unknown-binary` sets the severity for the whole project.

## Packs

`packs` is a top-level key, so it must come before any `[section]`:

```toml
packs = ["uk-public-sector"]
```

A pack can add red lines that projects using it cannot switch off or turn down. See [Checks](checks.md#red-lines).

## Path lists

Setting a list adds to the defaults. `debug_allow = ["tools/report.py"]` keeps every built-in entry and adds yours. To remove a default, list it with `!` in front, for example `debug_allow = ["!scripts/**"]`.

This applies to every list under `[paths]`, to `limits.change_exclude` and to `team.context_files`. Packs add to lists the same way.

`paths.reported` is empty by default. List files there that also change how a branch is judged, such as `pyproject.toml` or your task runner's settings: [`protected-change`](checks.md#changes-to-what-judges-a-change) then names a change to one, and agents may still edit it. A branch is judged by the list on its base, so add to it in a pull request of its own.

The red-line lists, `paths.protected` and `paths.forbidden`, can only grow: a `!` entry there is ignored with a warning. Other lists, such as `team.pre_push` and `team.gate_commands`, are choices, so yours replaces the default.

## Sections

| Section        | Keys                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `[checks]`     | One key per rule, set to `"block"`, `"warn"` or `"off"` (see [Checks](checks.md)), plus `fail_on` and `ci_fail_on`. `protected-change` and `policy-change` are always reported: another value has no effect, and each check says so. `security-scan` has no setting: see [local security rules](../how-to/work-on-a-restricted-network.md#scan-with-local-security-rules)                                                                                         |
| `[limits]`     | `change_warn_lines` (400), `change_block_lines` (800), `change_count` (`"source"`: test files do not count towards the two size limits; `"all"` counts them), `change_exclude` (lockfiles, snapshots, minified files), `complexity` (10), `function_lines` (60), `nesting` (4), `parameters` (5), `untested_lines` (20), `duplicate_lines` (6)                                                                                                                    |
| `[context]`    | `window_tokens` (200000), `advisory` (0.50), `warning` (0.70), `stop` (0.85), `agents_md_max_lines` (100)                                                                                                                                                                                                                                                                                                                                                         |
| `[loops]`      | `repeat_limit` (3), `window` (20), `stop_retries` (3), `retry_budget` (5 failed runs of the same test command before the agent is told to stop; blocked at twice this)                                                                                                                                                                                                                                                                                            |
| `[paths]`      | `protected`, `reported`, `tests` (test files in each common language and layout), `tests_optional`, `forbidden`, `forbidden_allow`, `secrets_allow`, `high_risk`, `debug_allow` (globs; `**` supported). `secrets_allow` skips the secret scan for files that cannot hold a `clerk:allow-secret` comment. `debug_allow` exempts files whose job is console output, such as CLIs, scripts, examples and docs. `shared_core` and `lockfiles` drive team-mode guards |
| `[coverage]`   | `report` ("" = look for coverage.xml, lcov.info, coverage/lcov.info, coverage/cobertura-coverage.xml and the usual JaCoCo paths), `warn_below` (75), `block_below` (60), `min_lines` (5: smaller changes are not judged), `command` ("": writes a fresh report for the pre-push `ci` step)                                                                                                                                                                        |
| `[mutation]`   | `test_command` ("" = detected test command), `max_mutants` (10)                                                                                                                                                                                                                                                                                                                                                                                                   |
| `[deps]`       | `pypi_url`, `npm_url`, `crates_url`, `go_proxy`, `terraform_registry` (public registries by default; point them at your mirror), `min_age_days` (30)                                                                                                                                                                                                                                                                                                              |
| `[security]`   | `semgrep_configs` (`["p/owasp-top-ten"]`; registry sets need semgrep.dev, or list rule files in the repo), `timeout` (600 seconds)                                                                                                                                                                                                                                                                                                                                |
| `[provenance]` | `require_checked` (`"off"`; `"warn"` or `"block"` reports commits in a branch with no `Clerk-Checked` line, see [`unchecked-commit`](checks.md)), `platform_committers` (`["noreply@github.com"]`; committer addresses a hosting platform gives commits made on its website, matched whole and ignoring case. Such a commit is named in a note, not reported. Your list replaces the default, and `[]` reports them)                                              |
| `[team]`       | See [Team settings](#team-settings)                                                                                                                                                                                                                                                                                                                                                                                                                               |

`change_count` decides what [`change-size`](checks.md) measures. With `"source"`, the default, files matching `[paths] tests` are not counted, so the limit is never cheapest to meet by writing fewer tests. The built-in patterns are broad: `spec/**` and `**/*.spec.*` also match API specifications such as `openapi.spec.yaml`. Remove a pattern with `!` if it catches files that are not tests. Add your own test folders or data to `[paths] tests`; that list also drives `test-weakening`, `untested-change` and other checks, which treat matching files as tests. The finding gives source and test lines in both modes. Files matching `change_exclude` are in neither number; when some of them are test files, the finding says how many it left out. Any other text [blocks](#a-setting-the-clerk-cannot-use) and `"all"` is used meanwhile.

`min_lines` does not apply to a changed file missing from the coverage report: [`diff-coverage`](checks.md) judges that whatever its size.

## The `ci` pre-push step

`"ci"` in `[team] pre_push` makes a push fail on exactly what CI's clerk job would fail. It also shows what only needs a person's review, such as `protected-change`, and lets that push through. It runs `clerk check --base` against the upstream base, judged by the base's config as CI judges it, and refuses the push on warnings as well as blocks when `ci_fail_on = "warn"`. Each branch being pushed is judged on its own, in a clean copy of the commit git is pushing, whichever branch is checked out. Tag pushes, deletions and pushes to the base branch itself are not judged. If git's input names no refs (the step run by hand or from a script), it judges the checked-out branch and says so. A branch it cannot judge, for example because the clean copy cannot be made, refuses the push with a `ci-step` finding. The findings show the same file, line, rule and fix as CI, under the branch they belong to, and go to the catch log with layer `push`.

With `[coverage] command` set, for example `"coverage run -m pytest && coverage xml"`, it also runs the coverage gate on the changed lines. The command runs in a clean copy of the commit being pushed, with any old report deleted first, so a stale report is never trusted. A failing command, or one that writes no report, refuses the push.

The trade-off is time. The check alone takes seconds; the coverage gate adds one full test run to every push. If a push must go out urgently, skipping the step is a person's decision, never an agent's, and CI still judges the change.

## Team settings

| Key                      | Default                                                    | Effect                                                                                                                                              |
| ------------------------ | ---------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `base`                   | `"main"`                                                   | The branch changes are compared with                                                                                                                |
| `worktree_root`          | `"../{repo}-worktrees"`                                    | Where `task start --worktree` creates folders                                                                                                       |
| `slots`                  | 20                                                         | How many worktree slots exist                                                                                                                       |
| `port_base`, `port_step` | 3000, 10                                                   | Slot n gets ports `port_base + n * port_step` onwards                                                                                               |
| `gate_commands`          | `[]` (detected test and lint)                              | What `clerk merge-check` and `clerk team merge-gate` run                                                                                            |
| `gate_timeout`           | 900 seconds                                                | Time limit for the gate commands                                                                                                                    |
| `context_files`          | `AGENTS.md`, `CLAUDE.md`, `.clerk/config.toml`, `docs/adr` | Files whose change on main triggers the stale-context note                                                                                          |
| `context_check_every`    | 20 tool calls                                              | How often the stale-context note checks                                                                                                             |
| `ai_window_minutes`      | 30                                                         | How soon after agent activity a commit is labelled AI-assisted                                                                                      |
| `max_agents`             | 3                                                          | How many agents can be active across worktrees before `task start --worktree` asks you to finish one                                                |
| `stale_days`             | 14                                                         | How recently a branch must have been committed to for it to count as active                                                                         |
| `ignore_branches`        | `["dependabot/**", "renovate/**"]`                         | Branches excluded from the active set. Extends the default rather than replacing it                                                                 |
| `max_conflict_branches`  | 20                                                         | Caps how many branches are checked for pairwise conflicts                                                                                           |
| `pre_push`               | `["conflicts", "shared-core"]`                             | What runs before each push. Also available: `"overlap"`, `"merge-check"`, `"deps"`, `"scan"`, [`"ci"`](#the-ci-pre-push-step) (on for new projects) |

## Environment variables

| Variable                      | Effect                                                                                                                                                                                                                          |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CLERK_AI_TOOL`               | Names the tool in the `AI-Assisted-By` trailer                                                                                                                                                                                  |
| `CLERK_MODEL`                 | Adds the model to the `AI-Assisted-By` trailer, unless the agent's session or the commit message names one. Set it per session: one value for a shared environment is wrong for every session on another model                  |
| `CLERK_ACCOUNTABLE`           | Names the accountable person when the git identity is shared or a bot                                                                                                                                                           |
| `CLERK_NO_UPDATE_CHECK=1`     | Turns off the notice about new releases                                                                                                                                                                                         |
| `CLERK_SSH_KEY`               | In the pipelines from `clerk init --ci`: a deploy key for installing the clerk from a private copy. See [Work on a restricted network](../how-to/work-on-a-restricted-network.md#install-the-clerk-in-ci-from-a-private-mirror) |
| `CLERK_REPO`, `CLERK_PACKAGE` | In the pipelines from `clerk init --ci`: where the SSH install fetches from, and the pip requirement installed otherwise                                                                                                        |
