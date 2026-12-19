# Getting started

The clerk sits alongside your coding agent (Claude Code, GitHub Copilot or Kiro) and checks its work as it goes. You do not need to change how you work: set it up once, then use your agent as normal.

## Installing

You need Python 3.11 or newer and git (2.38 or newer for conflict detection between branches; older git falls back to a file-level check). Then:

```sh
pip install clerk-of-works
```

| If you | Use |
| --- | --- |
| Want it isolated from your project's packages | `pipx install clerk-of-works` |
| Want the latest unreleased code | `pip install "clerk-of-works @ git+https://github.com/RyxnThompson/clerk-of-works"` (or `git+ssh://git@github.com/...` over SSH) |
| Want a newer version | Add `--upgrade` to the same command. The clerk tells you when a release is out (see below) |
| Work inside a department mirror, such as Artifactory | `pip install clerk-of-works` through the mirror as usual, and set `CLERK_PACKAGE` in your pipeline if it installs differently |

Check it worked with `clerk doctor`.

### Knowing when to update

Like pip, the clerk tells you when a newer release is out, with the exact command to update:

```text
clerk: a new release is available: 0.7.1 -> 0.7.2. To update, run: pip install --upgrade clerk-of-works
```

It looks at the release tags on the project's repository, or on the repository you installed from if you installed from git, using the access you already have. It checks at most once a day, in the background, so commands never wait for it. It stays quiet when you are offline, in CI, inside agent and git hooks, and when output is not going to a terminal. `clerk doctor` checks straight away. To turn it off, set `CLERK_NO_UPDATE_CHECK=1`.

### Installing from a private mirror in CI

The pipelines `clerk init --ci` creates install the clerk over HTTPS, which needs no setup. If your department keeps a private mirror, give the pipeline read-only SSH access to it instead:

1. Make a key pair just for this: `ssh-keygen -t ed25519 -N "" -C clerk-ci -f clerk-ci`.
2. On your mirror of the repository, add `clerk-ci.pub` as a **deploy key**, with write access left off.
3. In your project, add the contents of `clerk-ci` as a secret called `CLERK_SSH_KEY`: a repository secret on GitHub, a masked CI/CD variable on GitLab, or a secret pipeline variable on Azure DevOps.
4. Delete both key files from your machine.

When the secret is present, the pipeline installs over SSH. It trusts only GitHub's published host keys, fetched over HTTPS from `api.github.com/meta`, never whatever key the server first offers. If that lookup fails, the install stops rather than continuing unchecked. The lookup is unauthenticated, so very busy shared runners could occasionally hit GitHub's rate limit; a rerun fixes it.

### On Windows

The clerk runs on Windows. Agent hooks differ by tool:

- **Claude Code** runs hooks with Git Bash, so install [Git for Windows](https://git-scm.com/downloads/win). Without it, Claude Code falls back to cmd.exe and the clerk's agent hooks will not run (commit checks still do).
- **Kiro** runs hooks with cmd.exe on Windows, so its hooks call `clerk` directly. Make sure the folder pip installs scripts into is on your `PATH` (`clerk doctor` checks).
- **GitHub Copilot** uses the PowerShell commands in `.github/hooks/clerk.json`.
- **Git hooks** run under the shell that comes with Git for Windows.

`clerk doctor` tells you if anything is missing.

## Upgrading from engineering-harness

Clerk of Works was called engineering-harness up to version 0.3.0. To move a project across:

1. With the old version still installed, run `harness uninstall` to remove its hooks.
2. Install Clerk of Works, as above, and `pip uninstall engineering-harness`.
3. Keep your settings: `git mv .harness .clerk`.
4. Run `clerk init` to put the hooks back.
5. If your pipeline was made with `harness init --ci`, run `clerk init --ci <platform>` to replace it. Rename any `HARNESS_` variables or secrets to start `CLERK_`, and change `harness:allow-secret` comments to `clerk:allow-secret`.

Until you move it, `clerk` warns when it finds a `.harness/` folder.

## Starting a new project

```sh
mkdir my-service && cd my-service
clerk init --init-git
```

`--init-git` creates a git repository first, so every change an agent makes can be undone. Then:

1. Open `AGENTS.md` and fill in how to run tests and lint, if the clerk could not work it out.
2. Commit: `git add -A && git commit -m "Add Clerk of Works"`.
3. Start your agent. Ask it to build something. The clerk steps in only when something is wrong.

## Adding it to an existing project

```sh
cd existing-project
clerk init --dry-run      # see exactly what would change
clerk init
```

What happens to things you already have:

| You already have | What the clerk does |
| --- | --- |
| `AGENTS.md` or `CLAUDE.md` | Keeps your content and adds a short, clearly marked section at the end |
| `.claude/settings.json` | Keeps your settings and adds its hooks alongside yours |
| A git pre-commit hook | Adds one line to it. If the hook uses `exec`, it tells you where to add the line instead |
| Husky | Adds one line to `.husky/pre-commit` |
| The pre-commit framework | Leaves your config alone and tells you the one entry to add |
| CI (GitHub, GitLab, Azure, Jenkins) | Leaves it alone. Use `--ci github`, `--ci gitlab` or `--ci azure` for a ready-made pipeline. If you already have one, the clerk writes a separate file and tells you how to include it |

**Your existing code will not block you.** Checks look only at what you change, so years of history do not suddenly fail. For a one-off health check of the whole codebase:

```sh
clerk check --all
```

Large audits are summarised by rule. Add `--full` to see every finding.

## Day to day

Most of the time you will not run clerk commands yourself. The hooks check every agent action and every commit automatically. When something is wrong, the message says what, where and how to fix it.

You can also tell your agent to run checks as guardrails, for example, "run `clerk check`, `clerk coverage` and `clerk mutate` before you say you are done." The `AGENTS.md` file already teaches agents what to run and when, so this often happens without you asking.

> **The clerk does not replace your linter or formatter.** It checks the things linters miss: secrets, test weakening, scope violations, and AI-specific mistakes. Run your project's linter and formatter as usual.

**The essentials:**

| You want to | Run (or tell your agent to run) |
| --- | --- |
| Check your work before committing | `clerk check --worktree` |
| Understand why something was blocked | `clerk explain <rule>` (or `clerk explain` to list rules) |
| See what is set up | `clerk doctor` |

**Deeper checks (use before review):**

| You want to | Run (or tell your agent to run) |
| --- | --- |
| Check your new code is tested | Run your tests with coverage (for example `coverage run -m pytest && coverage xml`, or `jest --coverage`), then `clerk coverage`. It only judges the lines you changed |
| Check your tests would catch a bug | `clerk mutate` makes up to 10 small deliberate bugs in your committed changes, in a throwaway copy, and lists any your tests miss. It runs your test suite once per mutant, so use it before review rather than on every commit |
| Check new code for security flaws | `pip install semgrep`, then `clerk scan`. It reports injection, unsafe deserialisation, weak cryptography and similar flaws in the lines you changed. The pipelines from `init --ci` run it too |
| Check GitHub Actions workflows for security flaws | The workflow from `clerk init --ci github` runs [zizmor](https://docs.zizmor.sh) on any workflow file a change touches. To check all of yours once: `pip install zizmor`, then `zizmor .github/workflows` |
| Check new packages are real | `clerk deps` looks up each new dependency on PyPI, npm, crates.io, the Go proxy or the Terraform Registry. Using a mirror such as Artifactory? Set the URLs under `[deps]` |

**Project and progress:**

| You want to | Run |
| --- | --- |
| Save progress for the next session | `clerk task start PAY-12 "Refund flow"` then `clerk task log PAY-12 "what changed, what is next"` |
| Track what is done | `clerk task feature PAY-12 add "refund API"`, then `clerk task feature PAY-12 done 1` when its tests pass |
| Work to UK public sector standards | `clerk init --pack uk-public-sector`. On an existing project, also add `packs = ["uk-public-sector"]` at the top of `.clerk/config.toml` |

## Working in a team

For the workflow around these commands, solo and in a team, see [Building the clerk into how you work](workflow.md).

Commit the clerk files so everyone gets the same rules. Teammates who have not installed the clerk are not locked out: their hooks say the clerk is missing and let them carry on, and CI still checks every pull request.

When several people (or several agents) work on one codebase at once:

| You want to | Run |
| --- | --- |
| Start a task without stepping on anyone | `clerk task start PAY-12 "Refund flow" --worktree`, then `cd` into the folder it prints. With three agents already active it asks you to finish one first (`--force` to override) |
| Avoid port and database clashes | Read `.clerk/local/slot.env` in your worktree: each task gets its own port range, database suffix and temp folder |
| See active branches, conflicts and shared-core changes | `clerk team status` (add `--fetch` to fetch and prune from the remote first, `--json` for machine-readable output). Merged branches drop out once pruned; `git config fetch.prune true` does this on every fetch. For a simpler file-level check without merge-tree: `clerk overlap` |
| Check your branch merges cleanly with each active branch | Conflicts and shared-core warnings run automatically before each push. For an on-demand check: `clerk team status` |
| Check your branch still works once merged with main | `clerk merge-check` (run `git fetch` first to test against the latest main) |
| Check all active branches work once merged together | `clerk team merge-gate` (opt-in; runs other people's code). Use `--pair A B` to test a specific pair |
| See a summary of task progress for CI or review | `clerk task summary` (or `clerk task summary PAY-12 --base origin/main`). The AI-assisted count comes from the `AI-Assisted-By` line the clerk adds to commit messages, and is still read after a squash merge moves it out of the trailer block. Commits made without the clerk's hooks are not counted, and neither is a squash merge that kept only the title. Any line that starts with `AI-Assisted-By:` counts, so a commit that shows one as an example in its message, or uses one as its subject, is counted too |
| Let an agent change a migration, schema or API contract | A person runs `clerk approve db/migrations/**`, then `--revoke` afterwards |
| Know which commits had AI help | Nothing to do: commits made soon after an agent was active get `AI-Assisted-By` and `Accountable-Human` trailers. Set `CLERK_ACCOUNTABLE` if your git identity is shared or a bot |
| Record a team decision | `clerk decide "Use Postgres for sessions because..." --task PAY-12`. The log only grows; to change a decision, add a new one |
| Tidy up after merging | `clerk task finish PAY-12` removes the worktree and clears the scope fence; the branch is kept |

## Seeing findings in GitHub, GitLab, Azure DevOps or your IDE

The clerk itself only needs git, so it works the same on any hosting platform. Only the way findings are displayed differs.

**GitLab.** `clerk init --ci gitlab` adds a merge request job that writes a Code Quality report (`clerk check --format codequality`), so findings appear in the merge request's Code Quality widget on every GitLab tier. GitLab Ultimate can also ingest SARIF. To show diff coverage in the merge request too, add your Cobertura report as `artifacts:reports:coverage_report`.

**Azure DevOps.** `clerk init --ci azure` adds a pipeline that publishes SARIF in the `CodeAnalysisLogs` artifact, which the SARIF SAST Scans Tab extension displays. For Azure Repos, make it a build validation policy on `main` so it runs on every pull request.

**GitHub.**

`clerk check --format sarif` writes SARIF 2.1.0, the format code scanning tools read. In GitHub Actions, findings then appear on the pull request's changed lines. Code scanning is free on public repositories; private ones need GitHub Advanced Security.

```yaml
permissions:
  security-events: write
steps:
  # ... checkout and install as usual
  - run: clerk check --base origin/main --format sarif > clerk.sarif || true
  - uses: github/codeql-action/upload-sarif@536ab0cf61cdc964bbc218ac93b5274e7c297b2c # v4.39.7
    with:
      sarif_file: clerk.sarif
```

Keep the plain `clerk check` step as well, so blocking findings still fail the build.

**Jenkins and other CI.** `clerk check --base origin/main --format junit > clerk.xml` writes JUnit XML, which Jenkins (`junit 'clerk.xml'`), GitLab and Azure DevOps display as test results.

**Making warnings fail.** New projects get `ci_fail_on = "warn"` under `[checks]`: in CI, warnings fail a pull request too, but only for lines the change adds, so existing code never blocks anyone, while local commits stay gentle. The clerk knows it is in CI from the variables GitHub, GitLab, Bitbucket, CircleCI (`CI`), Azure Pipelines (`TF_BUILD`), Jenkins and TeamCity set. Set it to `"block"` if only blocking findings should fail, or set `fail_on = "warn"` to apply it everywhere, including commits and the agent's stop guard.

**Your own linters.** As noted above, the clerk does not replace your linter or type checker. `clerk init --ci` writes your project's detected lint command into the pipeline, ready to switch on once the job installs your tools, and `clerk doctor` warns if none of your pipelines runs a linter or type checker.

## Security analysis on a locked-down network

`clerk scan` uses Semgrep's OWASP rule set from semgrep.dev by default. If your network blocks that, keep rule files in the repository (for example `.clerk/semgrep/rules.yml`, written in [Semgrep's rule format](https://semgrep.dev/docs/writing-rules/overview)) and list them in config:

```toml
[security]
semgrep_configs = [".clerk/semgrep/rules.yml"]
```

If the rules cannot be fetched, the scan says so as a warning rather than passing silently. Telemetry is always off.

## Behind a proxy or TLS inspection

Many government networks send traffic through a proxy that inspects TLS with the department's own root certificate. Point each tool at your proxy and at a certificate bundle that includes that root (ask your network team for the file):

| What | Used by | Setting |
| --- | --- | --- |
| Registry lookups | `clerk deps` and the agent's install check | `HTTPS_PROXY` and `NO_PROXY`, and `SSL_CERT_FILE` for the bundle. These are Python's standard settings |
| Update check | `clerk doctor` and the daily check, which ask git for release tags | git's own settings: `git config --global http.proxy ...` and `http.sslCAInfo`, or `GIT_SSL_CAINFO` |
| Installing the clerk | `pip install` | `pip config set global.cert /path/to/bundle.pem` and `global.proxy`, or `PIP_CERT` |
| Security scan | `clerk scan` (Semgrep) | If it still cannot reach semgrep.dev, use local rule files, as above |

Never turn certificate checking off to make a tool work: that hides the inspection proxy and anything pretending to be it. Offline, registry lookups and the update check give up quietly after a short wait, and say so.

## Removing it

```sh
clerk uninstall
```

This removes the hooks and generated files. It keeps `AGENTS.md`, `.clerk/config.toml` and task notes, because those may hold your own content.

## If something looks wrong

- **A false alarm on a secret:** add the comment `clerk:allow-secret` to that line. In files that cannot hold comments, such as JSON, add the path to `secrets_allow` under `[paths]` in `.clerk/config.toml`. Both show up in review.
- **One wrong blocking finding, just this once:** each blocking finding shows an `id`. Run `clerk accept <id> --reason "why it is wrong"`. Your next commit skips that one finding, and the commit records it as a `Clerk-Accepted` trailer so reviewers can see it and CI accepts it too. It works for every rule except the red lines (secrets, forbidden files, protected paths, skipped hooks), and only people can do it: agents are blocked from the command, the file it writes and the trailer. If the commit is abandoned, run it again. Please also report the wrong finding so it can be fixed for everyone.
- **Never use `git commit --no-verify` to get past one finding.** It skips every check, including the secret scan.
- **A CLI or script that is meant to print:** list it under `paths.debug_allow` in `.clerk/config.toml`.
- **A check is too strict for your team:** set it to `"warn"` or `"off"` under `[checks]`. The four red lines (secrets, key files, protected files, skipping hooks) cannot be turned off.
