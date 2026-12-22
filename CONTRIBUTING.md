# Contributing

Thank you for helping. This repository is built with the clerk itself, so the same rules apply here as in any project that uses it. Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

The repository uses [mise](https://mise.jdx.dev) to install its tools and run its tasks. [Install mise](https://mise.jdx.dev/installing-mise.html), then from the repository root:

```sh
mise trust          # allow mise to load .mise/config.toml
mise install        # installs the tools .mise/mise.lock records
mise run setup      # uv installs the package and dev tools into .venv
mise run hooks      # installs the git hooks for this repository
```

mise activates `.venv` in this directory, so `python`, `clerk` and the dev tools run from there. `mise tasks` lists every task.

Both kinds of dependency are locked, and installs use only what the lockfiles record:

- **Tools** such as Python and uv are in `[tools]` in `.mise/config.toml`. After changing them, run `mise lock` and commit `.mise/mise.lock`.
- **Python packages** are in `pyproject.toml`; the dev tools are in its `dev` dependency group. After changing them, run `uv lock` and commit `uv.lock`.

Both hold back releases less than a week old, so a compromised release has time to be noticed.

`.gitignore` ignores every path it doesn't name. When you add a new file or directory, add it to `.gitignore` too, or git won't see it.

## Before you open a pull request

Commit your work first, then:

```sh
mise run pr
```

That runs these tasks, which you can also run one at a time:

| Task                    | Runs                                                                                                        |
| ----------------------- | ----------------------------------------------------------------------------------------------------------- |
| `mise run test`         | the unit tests                                                                                              |
| `mise run lint`         | `ruff check` and `ruff format --check`; `mise run fmt` fixes what it can                                    |
| `mise run check:branch` | `clerk check --base origin/main`, everything on your branch. `mise run check` only sees uncommitted changes |
| `mise run evals`        | the behaviour evals                                                                                         |
| `mise run coverage`     | the tests under coverage, then `clerk coverage --base origin/main`                                          |
| `mise run mutate`       | `clerk mutate`: would the tests notice if your changed code were wrong?                                     |

Fix any warning `clerk check` raises about code you changed: a warning left on every run teaches people to ignore the clerk. Then go through the [review checklist](docs/reference/review-checklist.md), which lists the mistakes that most often reach review.

## Rules for this codebase

- **Standard library only** in `src/clerk_of_works/`. The clerk has to run in locked-down environments with no extra packages.
- **Checks are deterministic code, never model calls.** Every finding includes file, line, rule and fix, and never prints a detected secret.
- **Read the [product principles](docs/explanation/product-principles.md) first.** They set out the principles that settle design arguments, and decisions already made and why.
- **Evidence for defaults.** A new default or threshold needs a source in `docs/explanation/evidence.md`, with an honest note of how strong the evidence is.
- **Narrow checks that are right when they fire** beat broad ones that cry wolf. New checks read only added lines, so existing code never blocks a change.
- **Adapters only route events.** Rules never live in `adapters.py`.
- **Small pull requests.** Aim for under 400 changed lines; the clerk warns above that.
- Every new rule needs an entry in `rules.py` (for `clerk explain`), a row in `docs/reference/checks.md`, tests, and [eval cases](docs/how-to/add-an-eval-case.md): at least one it must catch and one clean change it must stay quiet on.
- Run `python -m evals --write-index` after adding, removing or changing a case, and explain any removed or changed line of `evals/cases/index.txt` in the pull request.
- Run `mise run evals` before you open a pull request. Turn every tester report into a case. A real false block becomes a clean case and a real miss a caught case, or a `known_gap` until it is fixed. A check that can fail to run needs a `cannot_check` case: it passes only when Clerk says what it did not check.
- **Tests must not sleep or wait on real timeouts longer than 1 s.** Patch the module constant (e.g. `gate.KILL_WAIT`, `mutation.TIMEOUT_FLOOR`) instead.
- **Keep new tests fast on Windows.** Starting a process costs far more there than on Linux, and almost everything these tests wait for is git, so count the processes a test starts:
  - Create repositories once per class, in `setUpClass`. Tests that only read share one; tests that change it each take a copy with `TempRepo(like=self.start)`, which starts no process.
  - Avoid a git process per assertion. Run the command once and assert on what it printed; make many commits or branches with one `git fast-import`.

## AI-assisted contributions

AI help is welcome. Commits made soon after an agent was active are labelled `AI-Assisted-By` and `Accountable-Human` automatically. If your git identity is shared or a bot, set `CLERK_ACCOUNTABLE` to your name. You are responsible for every line you submit, whoever or whatever wrote it.

What works best with agents on this repository:

- **One issue per pull request, and a fresh session for each.** Quality drops as a long session's context fills up.
- **Evidence over claims.** Have the agent run the real scenario (a `git push` through the hooks, Ctrl+C during a run, the launcher with a minimal `PATH`) and paste the output into the PR's Evidence section.
- **A self-review before review.** The [self-review skill](.agents/skills/self-review/SKILL.md) lists the problems that keep reaching review. A fresh sub-agent that didn't write the change finds more than the author does.
- **CI fails on warnings** in the lines a pull request adds (`ci_fail_on = "warn"`), so fix them rather than leaving them for later.

## Releasing (maintainers)

1. In a pull request, set the version in `pyproject.toml` and `src/clerk_of_works/__init__.py`, then run `python scripts/changelog.py <version> --apply` to assemble fragments into `CHANGELOG.md` and delete them.
2. Once it is merged, publish a GitHub release with a matching tag, for example `v0.5.0`, marked as the latest release.
3. The `release` workflow builds the package, checks the version matches the tag, and uploads it to PyPI with trusted publishing: no password or token is stored anywhere. If the `pypi` environment requires approval, approve the run in the Actions tab.

## Reporting security problems

See [SECURITY.md](SECURITY.md). Please do not open public issues for vulnerabilities.
