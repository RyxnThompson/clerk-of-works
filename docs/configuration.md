# Configuration

You should not need to change anything to get started: the defaults work for most projects. This page is a reference for when you want to tune a check or change a threshold.

`.clerk/config.toml` is merged over the built-in defaults. Only set what you want to change.

## Severities

Each check takes `"block"`, `"warn"` or `"off"` under `[checks]`. Use `clerk explain <rule>` to see any rule's purpose and fix advice.

### Code quality

| Check | Default | What it catches |
| --- | --- | --- |
| `change-size` | block | Changes too large to review well. Warns above `change_warn_lines`, blocks above `change_block_lines`. Set `"warn"` to never block. Whole deleted files are not counted |
| `test-weakening` | warn | Net assertions removed while source changed, deleted test files, skipped tests |
| `todo-without-ticket` | warn | A TODO, FIXME, XXX or HACK marker inside a comment without a ticket reference (`ticket_pattern`) |
| `debug-statements` | warn | `print(`, `console.log(`, `debugger`, `breakpoint()` and similar in non-test source, except `paths.debug_allow` |
| `swallowed-error` | warn | A handler that catches every error and does nothing, unless a comment explains why: bare `except:` or `except Exception: pass` in Python, an empty untyped or root-type `catch` in C#, C++, Dart, Java, JavaScript, Kotlin, PHP, Swift and TypeScript, an empty `if err != nil {}` in Go, and a bare `rescue` or `rescue nil` in Ruby. An empty catch of one expected error is left alone |
| `invented-import` | warn | An import of a project module that does not exist: Python and JavaScript/TypeScript relative and own-package imports, Go imports under the `go.mod` module, Java/Kotlin/Scala imports under the project's package root, C# `using` under its namespace root, PHP PSR-4 `use` and `__DIR__` includes, Ruby `require_relative`, Rust `mod` and C/C++ quoted includes. Third-party packages, path aliases, generated code and git-ignored build output are skipped |
| `commented-out-code` | warn | Two or more added comment lines in a row that read as code, in any common language. Prose, doc comments, links, examples introduced by a line ending in `:` and examples indented inside the comment are left alone |
| `complexity` | warn | A new or changed function, in any common language, with more paths than `[limits] complexity` (10). Python scores match ruff's C901 |
| `long-function` | warn | A new or changed function with more lines of code than `[limits] function_lines` (60) |
| `deep-nesting` | warn | A new or changed function with control blocks nested deeper than `[limits] nesting` (4) |
| `many-parameters` | warn | A new or changed function taking more than `[limits] parameters` (5); `self`, `this` and receivers do not count |
| `duplication` | warn | 6 or more added lines (`[limits] duplicate_lines`) repeating code already in the repository. Tests are not judged |
| `unused-code` | warn | A new definition nothing refers to: module-level Python functions and classes, and private definitions in other languages (unexported Go names, non-exported JavaScript, `private` members, non-`pub` Rust items, `static` C functions, Ruby methods under `private`). Runs on whole branches only (`check --base`, CI), so adding a function in one commit and its caller in the next is fine |
| `untested-change` | warn | A change adds `[limits] untested_lines` (20) or more lines of code outside tests and changes no test file. Paths under `[paths] tests_optional` (migrations, scripts, examples, docs, generated code) do not count. Changes only, not audits |

### Security and supply chain

| Check | Default | What it catches |
| --- | --- | --- |
| `security-issue` | block | `clerk scan`: Semgrep found a likely security flaw in an added line. High-severity results block, others warn |
| `security-scan` | warn | `clerk scan` could not run (Semgrep missing, timed out, or rules unreachable), so it never looks like a pass |
| `dependency-missing` | block | `clerk deps`: a new dependency does not exist on its registry |
| `dependency-new` | warn | `clerk deps`: a new dependency was first published under `min_age_days` ago |
| `dependency-unpinned` | warn | A new dependency with no version, `*` or `latest` |
| `dependency-source` | warn | A new dependency from git, a URL or a path instead of a registry |
| `lockfile-drift` | warn | A manifest gained dependencies but its lockfile did not change |

### Session guardrails

| Check | Default | What it catches |
| --- | --- | --- |
| `scope-fence` | block | An agent writing outside the project (the system temp folder is allowed), or outside the paths its task allows (`clerk task start --scope`) |
| `retry-budget` | block | An agent re-running a test command that has failed `[loops] retry_budget` (5) times in a row is told to stop and ask. At twice the budget (10) the command is blocked outright |
| `shared-core` | block | An agent editing a `paths.shared_core` file (migrations, schemas, API contracts) without a person's `clerk approve` |
| `lockfile-edit` | block | An agent writing a lockfile by hand instead of regenerating it |
| `decision-log` | block | A change that edits or removes lines in `.clerk/decisions.md` (it is append-only) |
| `agents-md-size` | warn | `AGENTS.md` longer than `context.agents_md_max_lines` |
| `overlap` | warn | `clerk overlap`: another unmerged branch changes the same files |
| `conflict` | warn | `git merge-tree` found real merge conflicts. Pre-push checks pairs involving the current branch; `clerk team status` checks all pairs |
| `conflict-unchecked` | warn | `git merge-tree` could not compare two branches (bad ref or error). Not a conflict, but a gap in coverage |
| `shared-core-change` | warn | An active branch changes a file in `paths.shared_core` (migrations, schemas, API contracts), shown in the session brief, dashboard and pre-push |

### Testing

| Check | Default | What it catches |
| --- | --- | --- |
| `diff-coverage` | block | `clerk coverage`: under `[coverage] block_below` (60%) of changed lines are tested; warns under `warn_below` (75%) |
| `mutation` | warn | `clerk mutate`: a deliberate bug in a changed line did not fail any test |

### Accessibility (off by default, enabled by packs)

| Check | Default | What it catches |
| --- | --- | --- |
| `a11y-img-alt`, `a11y-html-lang` | off (block in uk-public-sector) | An `<img>` without alt text, or `<html>` without `lang` (WCAG 2.2) |
| `a11y-positive-tabindex` | off (warn in uk-public-sector) | A tabindex above 0 |
| `tracking-consent` | off (warn in uk-public-sector) | Code loading analytics or tracking, which needs consent first (PECR) |
| `insecure-http` | off (warn in uk-public-sector) | An `http://` link to a real host (local, example and namespace URLs are ignored) |

**What fails a check.** `[checks] fail_on` is `"block"` by default: only blocking findings fail a commit, CI or the stop guard, and warnings are shown but let work through. Set `fail_on = "warn"` (strict) and warnings fail too. `clerk check --strict` does the same for one run. `[checks] ci_fail_on = "warn"` makes warnings fail only in CI on a branch, for the lines it adds, so commits stay gentle while pull requests stay clean. New projects get it from `clerk init`; set it to `"block"` to turn it off. The clerk recognises CI from `CI`, `TF_BUILD` (Azure Pipelines), `JENKINS_URL` and `TEAMCITY_VERSION`.

**A branch is judged by its base's config.** `clerk check --base <ref>`, `clerk scan --base <ref>` and `clerk coverage --base <ref>` read `.clerk/config.toml` as committed at `<ref>`, not the copy on the branch, so a pull request cannot relax the rules CI judges it by. The config comes from the tip of `<ref>` (the rules in force now), while the diff starts where the branch left it. If `<ref>` cannot be read, the clerk says so and uses the default rules. Commit-time and worktree checks use the working copy, so you can try a config change locally.

**Packs can add red lines.** A pack lists rules in `red_lines` that projects using it cannot switch off or turn down. The `uk-public-sector` pack makes `a11y-img-alt` and `a11y-html-lang` red lines, because the accessibility regulations are a legal duty.

**Path lists add to the defaults.** Setting `debug_allow = ["tools/report.py"]` keeps every built-in entry and adds yours. To remove a default, list it with `!` in front, for example `debug_allow = ["!scripts/**"]`. This applies to every list under `[paths]`, to `limits.change_exclude` and to `team.context_files`. Packs add to lists the same way. The red-line lists, `paths.protected` and `paths.forbidden`, can only grow: a `!` entry there is ignored with a warning. Other lists, such as `team.pre_push` and `team.gate_commands`, are choices, so yours replaces the default.

Red lines always block and ignore config: `secrets`, `forbidden-files`, `protected-paths`, `hook-bypass`. Two more rules have no severity setting: `loop-detected` (tuned under `[loops]`) and `merge-gate` (it only runs when you ask, with `clerk merge-check`).

## Sections

| Section | Keys |
| --- | --- |
| `[limits]` | `change_warn_lines` (400), `change_block_lines` (800), `change_exclude` (lockfiles, snapshots, minified files), `complexity` (10), `function_lines` (60), `nesting` (4), `parameters` (5), `untested_lines` (20), `duplicate_lines` (6) |
| `[context]` | `window_tokens` (200000), `advisory` (0.50), `warning` (0.70), `stop` (0.85), `agents_md_max_lines` (100) |
| `[loops]` | `repeat_limit` (3), `window` (20), `stop_retries` (3), `retry_budget` (5 failed runs of the same test command before the agent is told to stop; blocked at twice this) |
| `[paths]` | `protected`, `tests` (test files in every common language and build layout), `tests_optional`, `forbidden`, `forbidden_allow`, `secrets_allow`, `high_risk`, `debug_allow` (glob lists; `**` supported). `secrets_allow` skips the secret scan for files that cannot hold a `clerk:allow-secret` comment. `debug_allow` exempts files whose job is console output, such as CLIs, scripts, examples and docs. `shared_core` and `lockfiles` drive team-mode guards |
| `packs` (top-level) | Standards packs to apply, for example `packs = ["uk-public-sector"]`. It must come before any `[section]`. Settings apply in order: defaults, then packs, then this file |
| `[coverage]` | `report` ("" = look for coverage.xml, lcov.info, coverage/lcov.info, coverage/cobertura-coverage.xml and the usual JaCoCo paths), `warn_below` (75), `block_below` (60), `min_lines` (5: smaller changes are not judged) |
| `[mutation]` | `test_command` ("" = detected test command), `max_mutants` (10) |
| `[deps]` | `pypi_url`, `npm_url`, `crates_url`, `go_proxy`, `terraform_registry` (public registries by default; point them at your mirror), `min_age_days` (30) |
| `[security]` | `semgrep_configs` (`["p/owasp-top-ten"]`; registry sets need semgrep.dev, or list rule files in the repo), `timeout` (600 seconds) |
| `[team]` | `base` ("main"), `worktree_root` ("../{repo}-worktrees"), `slots` (20), `port_base` (3000), `port_step` (10). Slot n gets ports `port_base + n * port_step` onwards. `gate_commands` ([] = detected test and lint) and `gate_timeout` (900 seconds) drive `clerk merge-check`. `context_files` and `context_check_every` (20 tool calls) drive the stale-context warning. `ai_window_minutes` (30) decides how soon after agent activity a commit is labelled AI-assisted. `max_agents` (3) is how many agents can be active across worktrees before `task start --worktree` asks you to finish one. `stale_days` (14) is how recently a branch must have been committed to for it to count as active. `ignore_branches` (`["dependabot/**", "renovate/**"]`) excludes bot branches from the active set; it extends the default rather than replacing it. `max_conflict_branches` (20) caps how many branches are checked for pairwise conflicts. `pre_push` (`["conflicts", "shared-core"]`) lists what runs before each push; `"overlap"` is still available, add `"merge-check"` to run the merge gate, and `"deps"` to check new dependencies online |

Environment overrides for commit trailers: `CLERK_AI_TOOL` (name the tool), `CLERK_MODEL` (add the model) and `CLERK_ACCOUNTABLE` (name the accountable person when the git identity is shared or a bot). `CLERK_NO_UPDATE_CHECK=1` turns off the notice about new releases.

## Allowing a false positive

For a value that is not a real secret, add `clerk:allow-secret` as a comment on the line. The marker applies only to that line and is visible in review. Use placeholder values that do not look like real vendor keys (for example `EXAMPLE_KEY_abc123` rather than `sk_live_...`) so platform push protection does not fire either. For a file that cannot hold comments, such as a JSON export with placeholder values, add its path to `[paths] secrets_allow`. For a file type the red line forbids but this file is safe, use `[paths] forbidden_allow`. All three show up in review, and agents cannot edit the config.

For any other wrong blocking finding, a person can run `clerk accept <id> --reason "why"`. The next commit skips that one finding and records it in a `Clerk-Accepted` trailer, which CI honours for that rule only. Red lines (secrets, forbidden files, protected paths, skipped hooks) cannot be accepted this way: CI cannot tell who wrote a trailer, so a forged one must not be able to let a secret through. Agents cannot run the command. Please also [report the finding](https://github.com/RyxnThompson/clerk-of-works/issues/new?template=false-positive.yml) so it gets fixed.

## Scope fence

The scope fence has two rules. It always blocks agent writes outside the repository (the system temp folders are allowed). When a task has a declared scope (`clerk task start --scope "src/pay/**"`), it also blocks writes inside the repository but outside that scope.

**What is allowed:**

- Files matching the task's scope globs
- `.clerk/state/**` and `.clerk/local/**` (task state files)
- The system temp directory and `/tmp` / `/var/tmp`
- Gitignored files within the repository
- When no task scope is set, any file inside the repository

**What is blocked:**

- Files outside the repository (unless in the system temp folder), always
- Files inside the repository but outside the declared scope, when a scope is set

The scope fence is enforced at the agent hook layer, not at the git level. The commit hook and CI do not check it, because they judge the change itself, not where it was written from.

**Changing the scope:** a person (not the agent) runs `clerk task scope <id> <paths...>` with the **full** new list, for example `clerk task scope PAY-12 "src/pay/**" "tests/pay/**"`. With no paths, the task may change anything in the project.

**Configuration:** `.clerk/config.toml` is itself a protected file, so an agent cannot widen the fence by editing the config. The scope fence severity is set under `[checks]` as `scope-fence` (default `"block"`).
