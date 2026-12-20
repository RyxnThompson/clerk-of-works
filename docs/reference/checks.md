---
title: "Checks"
description: "Every rule, its default severity and what it catches."
icon: lucide/list-checks
---

Each check takes `"block"`, `"warn"` or `"off"` under `[checks]` in `.clerk/config.toml`. Run `clerk explain <rule>` to see any rule's purpose and fix advice. Thresholds in brackets are settings described in [Configuration](configuration.md).

## Red lines

These always block, in every layer, and ignore config: `secrets`, `forbidden-files`, `protected-paths` and `hook-bypass`. Their exceptions are visible in the change itself; see [Handle a wrong finding](../how-to/handle-a-wrong-finding.md).

A pack can add red lines of its own in `red_lines`, which projects using it cannot switch off or turn down. The `uk-public-sector` pack makes `a11y-img-alt` and `a11y-html-lang` red lines, because the accessibility regulations are a legal duty.

Two more rules have no severity setting: `loop-detected` (tuned under `[loops]`) and `merge-gate` (it only runs when you ask, with `clerk merge-check`).

## Code quality

| Check                 | Default | What it catches                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| --------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `change-size`         | block   | Changes too large to review well. Warns above `change_warn_lines`, blocks above `change_block_lines`. Set `"warn"` to never block. Whole deleted files are not counted                                                                                                                                                                                                                                                                                                                                   |
| `test-weakening`      | warn    | Net assertions removed while source changed, deleted test files, skipped tests                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `todo-without-ticket` | warn    | A TODO, FIXME, XXX or HACK marker inside a comment without a ticket reference (`ticket_pattern`)                                                                                                                                                                                                                                                                                                                                                                                                         |
| `debug-statements`    | warn    | `print(`, `console.log(`, `debugger`, `breakpoint()` and similar in non-test source, except `paths.debug_allow`                                                                                                                                                                                                                                                                                                                                                                                          |
| `swallowed-error`     | warn    | A handler that catches every error and does nothing, unless a comment explains why: bare `except:` or `except Exception: pass` in Python, an empty untyped or root-type `catch` in C#, C++, Dart, Java, JavaScript, Kotlin, PHP, Swift and TypeScript, an empty `if err != nil {}` in Go, and a bare `rescue` or `rescue nil` in Ruby. An empty catch of one expected error is left alone                                                                                                                |
| `invented-import`     | warn    | An import of a project module that does not exist: Python and JavaScript/TypeScript relative and own-package imports, Go imports under the `go.mod` module, Java/Kotlin/Scala imports under the project's package root, C# `using` under its namespace root, PHP PSR-4 `use` and `__DIR__` includes, Ruby `require_relative`, Rust `mod` and C/C++ quoted includes. Third-party packages, path aliases, generated code and git-ignored build output are skipped                                          |
| `commented-out-code`  | warn    | Two or more added comment lines in a row that read as code, in any common language. Prose, doc comments, links, examples introduced by a line ending in `:` and examples indented inside the comment are left alone                                                                                                                                                                                                                                                                                      |
| `complexity`          | warn    | A new or changed function, in any common language, with more paths than `[limits] complexity` (10). Python scores match ruff's C901                                                                                                                                                                                                                                                                                                                                                                      |
| `long-function`       | warn    | A new or changed function with more lines of code than `[limits] function_lines` (60)                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `deep-nesting`        | warn    | A new or changed function with control blocks nested deeper than `[limits] nesting` (4)                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `many-parameters`     | warn    | A new or changed function taking more than `[limits] parameters` (5); `self`, `this` and receivers do not count                                                                                                                                                                                                                                                                                                                                                                                          |
| `duplication`         | warn    | 6 or more added lines (`[limits] duplicate_lines`) repeating code already in the repository. Tests are not judged                                                                                                                                                                                                                                                                                                                                                                                        |
| `unused-code`         | warn    | A new definition nothing refers to: module-level Python functions and classes, and private definitions in other languages (unexported Go names, non-exported JavaScript, `private` members, non-`pub` Rust items, `static` C functions, Ruby methods under `private`). Runs on whole branches only (`check --base`, CI), so adding a function in one commit and its caller in the next is fine                                                                                                           |
| `policy-change`       | block   | A branch changes a setting in `.clerk/config.toml` (comments, order and line endings do not count), or adds git attributes (`binary`, `-diff`) that hide a file's changed lines. Runs on whole branches only (`check --base`, CI). The branch is still judged by its base's config, so the change does not help it pass; a person reviews it and accepts the finding                                                                                                                                     |
| `unchecked-commit`    | off     | A commit in the branch has no `Clerk-Checked` line, which the commit hook adds to every commit it sees, so it was made without the clerk's git hooks. Runs on `--base` only; merge commits and `[bot]` accounts are skipped. Turn on with `[provenance] require_checked = "warn"` or `"block"`. The mark is a signal, not proof: it can be typed. It survives a squash merge only if the commit messages are kept, so the check reads the pull request's commits in CI, not the squashed commit on main. |
| `untested-change`     | warn    | A change adds `[limits] untested_lines` (20) or more lines of code outside tests and changes no test file. Paths under `[paths] tests_optional` (migrations, scripts, examples, docs, generated code) do not count. Changes only, not audits                                                                                                                                                                                                                                                             |

## Security and supply chain

| Check                 | Default | What it catches                                                                                               |
| --------------------- | ------- | ------------------------------------------------------------------------------------------------------------- |
| `security-issue`      | block   | `clerk scan`: Semgrep found a likely security flaw in an added line. High-severity results block, others warn |
| `security-scan`       | warn    | `clerk scan` could not run (Semgrep missing, timed out, or rules unreachable), so it never looks like a pass  |
| `dependency-missing`  | block   | `clerk deps`: a new dependency does not exist on its registry                                                 |
| `dependency-new`      | warn    | `clerk deps`: a new dependency was first published under `min_age_days` ago                                   |
| `dependency-unpinned` | warn    | A new dependency with no version, `*` or `latest`                                                             |
| `dependency-source`   | warn    | A new dependency from git, a URL or a path instead of a registry                                              |
| `lockfile-drift`      | warn    | A manifest gained dependencies but its lockfile did not change                                                |

## Session guardrails

| Check                | Default | What it catches                                                                                                                                                                                              |
| -------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `scope-fence`        | block   | An agent writing outside the project (the system temp folder is allowed), or outside the paths its task allows (`clerk task start --scope`). See [Scope fence](../explanation/runtime-guards.md#scope-fence) |
| `retry-budget`       | block   | An agent re-running a test command that has failed `[loops] retry_budget` (5) times in a row is told to stop and ask. At twice the budget (10) the command is blocked outright                               |
| `shared-core`        | block   | An agent editing a `paths.shared_core` file (migrations, schemas, API contracts) without a person's `clerk approve`                                                                                          |
| `lockfile-edit`      | block   | An agent writing a lockfile by hand instead of regenerating it                                                                                                                                               |
| `decision-log`       | block   | A change that edits or removes lines in `.clerk/decisions.md` (it is append-only)                                                                                                                            |
| `agents-md-size`     | warn    | `AGENTS.md` longer than `context.agents_md_max_lines`                                                                                                                                                        |
| `overlap`            | warn    | `clerk overlap`: another unmerged branch changes the same files                                                                                                                                              |
| `conflict`           | warn    | `git merge-tree` found real merge conflicts. Pre-push checks pairs involving the current branch; `clerk team status` checks all pairs                                                                        |
| `conflict-unchecked` | warn    | `git merge-tree` could not compare two branches (bad ref or error). Not a conflict, but a gap in coverage                                                                                                    |
| `shared-core-change` | warn    | An active branch changes a file in `paths.shared_core` (migrations, schemas, API contracts), shown in the session brief, dashboard and pre-push                                                              |

## Testing

| Check           | Default | What it catches                                                                                                    |
| --------------- | ------- | ------------------------------------------------------------------------------------------------------------------ |
| `diff-coverage` | block   | `clerk coverage`: under `[coverage] block_below` (60%) of changed lines are tested; warns under `warn_below` (75%) |
| `mutation`      | warn    | `clerk mutate`: a deliberate bug in a changed line did not fail any test                                           |

## Accessibility and public sector

These are off by default and switched on by packs.

| Check                            | Default                         | What it catches                                                                  |
| -------------------------------- | ------------------------------- | -------------------------------------------------------------------------------- |
| `a11y-img-alt`, `a11y-html-lang` | off (block in uk-public-sector) | An `<img>` without alt text, or `<html>` without `lang` (WCAG 2.2)               |
| `a11y-positive-tabindex`         | off (warn in uk-public-sector)  | A tabindex above 0                                                               |
| `tracking-consent`               | off (warn in uk-public-sector)  | Code loading analytics or tracking, which needs consent first (PECR)             |
| `insecure-http`                  | off (warn in uk-public-sector)  | An `http://` link to a real host (local, example and namespace URLs are ignored) |

## Runtime guardrails

These run in the agent hooks only. [Runtime guards](../explanation/runtime-guards.md) explains each one and its limits.

| Event               | Guardrail                                                                                          | Behaviour                                                      |
| ------------------- | -------------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| Before a tool runs  | Protected paths, forbidden files, secrets in written content                                       | Block (exit 2, reason on stderr)                               |
| Before a tool runs  | Hook bypass (`--no-verify`, force push to main), shell writes to protected files                   | Block                                                          |
| Before a tool runs  | Shared-core file without a person's approval, hand-edited lockfile, agent running `clerk approve`  | Block                                                          |
| Before a tool runs  | Package install or download of a name that does not exist or is days old                           | Block                                                          |
| Before a tool runs  | Same tool call repeated 3 times in the last 20                                                     | Block once, then reset                                         |
| After a tool runs   | Context budget at 50%, 70%, 85% of the window                                                      | One message per level                                          |
| After a tool runs   | Write to a configured high-risk path                                                               | One note per file per session                                  |
| After a tool runs   | `AGENTS.md`, clerk config or ADRs changed on main since the session began (checked every 20 calls) | One note per session: reload and rebase                        |
| Agent tries to stop | Blocking checks on uncommitted work and this session's commits                                     | Refuse to stop, up to 3 times, then report what is outstanding |
