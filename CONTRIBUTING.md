# Contributing

Thank you for helping. This repository is built with the harness itself, so the same rules apply here as in any project that uses it. Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

```sh
pip install -e .
pip install ruff==0.16.9 coverage
harness init --agents claude,kiro,copilot   # installs the git hooks for this repository
```

## Before you open a pull request

```sh
python -m unittest discover -s tests -t .
ruff check src tests && ruff format --check src tests
harness check --worktree
coverage run -m unittest discover -s tests -t . && coverage xml && harness coverage --worktree
```

Then, once your work is committed:

```sh
harness mutate   # would the tests notice if your changed code were wrong?
```

## Rules for this codebase

- **Standard library only** in `src/harness/`. The harness has to run in locked-down environments with no extra packages.
- **Checks are deterministic code, never model calls.** Every finding includes file, line, rule and fix, and never prints a detected secret.
- **Evidence for defaults.** A new default or threshold needs a source in `docs/evidence.md`, with an honest note of how strong the evidence is.
- **Narrow checks that are right when they fire** beat broad ones that cry wolf. New checks read only added lines, so existing code never blocks a change.
- **Adapters only route events.** Rules never live in `adapters.py`.
- **Small pull requests.** Aim for under 400 changed lines; the harness warns above that.
- Every new rule needs an entry in `rules.py` (for `harness explain`), a row in `docs/configuration.md`, tests, and [eval cases](docs/evals.md): at least one it must catch and one clean change it must stay quiet on.
- Run `python -m evals` before you open a pull request. Turn every tester report into a case.

## AI-assisted contributions

AI help is welcome. Commits made soon after an agent was active are labelled `AI-Assisted-By` and `Accountable-Human` automatically. If your git identity is shared or a bot, set `HARNESS_ACCOUNTABLE` to your name. You are responsible for every line you submit, whoever or whatever wrote it.

## Reporting security problems

See [SECURITY.md](SECURITY.md). Please do not open public issues for vulnerabilities.
