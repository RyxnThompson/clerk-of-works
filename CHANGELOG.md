# Changelog

All notable changes. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [semantic versioning](https://semver.org/). Until 1.0, minor versions may change interfaces.

## [Unreleased]

## [0.9.0] - 2026-12-23

### Before you upgrade

- **A broken or misspelt setting in `.clerk/config.toml` now blocks** every commit, and every branch in CI while it is on the main branch. Install 0.9.0 yourself first, run `clerk doctor`, and have a person correct the file on the main branch. Remove names Clerk does not know too: they only warn, but that also fails CI where it fails on warnings (#279).
- **Some acceptances stop counting.** Each accepted `change-size` or `unchecked-commit` finding needs accepting again, with its new id. `clerk check --base <base>` prints the id of a blocking finding; for a warning, it is the `fingerprint` that the same command gives with `--format json`. With the `uk-public-sector` pack, `a11y-img-alt` and `a11y-html-lang` can no longer be accepted at all: fix the page (#205, #266).
- **New warnings fail CI where it fails on warnings,** which the config that `clerk init` writes asks for (`ci_fail_on = "warn"`): `binary-text`, a text file with a NUL byte, and `unknown-binary`, a file in no format Clerk knows. In the first, remove the NUL byte, or save a UTF-16 file as UTF-8; for real data, mark the path `binary` in `.gitattributes` on the main branch. `clerk coverage` also fails on a file that is not a coverage report (#206, #287, #284).
- **Agents can now run commands the hooks used to block:** a force push to `main`, `git commit --no-verify` and a changed `core.hooksPath`. Turn on branch protection for your main branch, and `[provenance] require_checked` (#199).
- **A pipeline that `clerk init --ci` wrote installs the newest Clerk,** so it moves to 0.9.0 the day it is published, before the people on the project do. To choose the day yourself, set `CLERK_PACKAGE: "clerk-of-works==0.8.0"` in it until you are ready. A pipeline that uses `CLERK_SSH_KEY` ignores that setting: write `.git@v0.8.0` for `.git` in its install line.
- **After upgrading, run `clerk init` again,** each person in their own clone, for the new hook launcher and git hooks. The old ones still work. It stops without writing anything if git's hooks folder is outside the repository. If `clerk init` made your `AGENTS.md`, running it again adds its section at the end once, as 0.8.0 does: remove what is repeated (#271, #276).

### Added

- `clerk doctor` warns when git ignores `.clerk/state/`, as a deny-by-default `.gitignore` does, because task progress and handoff notes are then lost with the machine instead of travelling with the task branch (#226).
- A `ci` pre-push step refuses a push that CI's clerk job would fail: it checks the branch against its base at `ci_fail_on`, by the base's config, and with `[coverage] command` set runs the coverage gate on the changed lines from a fresh report. On by default for new projects; an existing one adds `"ci"` to `[team] pre_push` (#229).
- The catch log now also holds what a `clerk check` you or an agent runs finds (layer `manual`) and what the check at the end of an agent's turn finds (layer `stop`), each finding once per session, and `clerk caught [--since REF]` prints the log as counts by layer, rule and severity for a pull request (#231).
- The agent hooks now report a protected file, a git hook or `core.hooksPath` that has changed since the session began, whatever changed it: a script, a git command, a merge or your own edit. Before, only a command that named the file was seen. The agent is told once after the call, and held for one more turn when it stops, up to three in a row. It is told not to undo the change and to tell you. Nothing is undone, and nobody is blamed. What Clerk could not look at is said too. The runtime guards page in the docs lists what it does not see (#335).

### Changed

- `clerk check` no longer prints "accepted by a person for this change". It cannot tell who wrote a `Clerk-Accepted` trailer or the local list, so it now says what it read. Every accepted finding, of any rule, a `policy-change` in CI among them, stays in the output in every format (text, JSON, SARIF, JUnit, code quality) and in `clerk task summary`, with the severity `accepted`, what accepted it and the reason, when the trailer gives one in brackets. For example: `[accepted] change-size: accepted by commit trailer in 1a2b3c4 (reason given: "generated table"), and the clerk cannot tell who wrote it; ...`. Accepted findings still do not fail the check. Tools that read the JSON, SARIF, JUnit or code quality output will now see these entries; before, an accepted finding was in none of them, and the text output gave only its rule and file. `clerk task summary` lists them in place of the line `N accepted finding(s)` (#138, #208).
- The agent hooks no longer block a command because its text skips or redirects git hooks (`git commit --no-verify` or `-n`, `core.hooksPath` and similar) or force pushes (`git push --force origin main`, a `+main` refspec, `--mirror`): these now run. Reading command text could not be made complete, and it blocked ordinary commands that only mentioned the flag, such as writing a doc. A commit made without the commit hook is reported afterwards instead: it has no `Clerk-Checked` line, so `clerk check --base` lists it (`unchecked-commit`). That report is off by default, so turn it on with `[provenance] require_checked`: set to `"block"`, or to `"warn"` where CI fails on warnings, the `ci` pre-push step and CI refuse the branch. While hooks are redirected the pre-push step does not run either, so only CI sees it, and the line is a signal, not proof. What stops a force push to `main`, whoever sends it, is your hosting platform's branch protection: on GitHub, a ruleset or branch protection rule that blocks force pushes and deletion. Turn it on if it is not already. It protects only the branches it lists, so `--mirror`, `--all` and pushes to other remotes are outside it (#199, steps 3 and 4).
- **After upgrading, a project with a broken or misspelt setting in `.clerk/config.toml` is stopped until a person corrects it.** Before, `clerk check` passed on the defaults, or ended in a traceback. Now it reports a blocking `not-checked` finding when the file cannot be read, is a link or is not valid TOML, and for a value of the wrong type or outside its fixed list, an invalid `ticket_pattern`, an unknown pack, a known name in the wrong place and a misspelt name (`fial_on`). Any other unknown name only warns, as the installed clerk may be older than the setting; with `ci_fail_on = "warn"`, that warning fails CI. The default stands in for the part that cannot be used. No setting or acceptance clears the finding. On a branch, the config reported on is the one merging would leave, so the branch that repairs it is not stopped by it. The `clerk doctor` of 0.9.0 lists every problem; the one of 0.8.0 does not (#279).
- `change-size` no longer counts test files towards its limits, so it is now easier to pass for a change with many test lines. This relaxes the check: a change with little source and a very large test diff is no longer reported. Test files are those matching `[paths] tests`. The built-in patterns are broad (`spec/**`, `**/*.spec.*`, `**/*.test.*` among them), so a file such as `api/openapi.spec.yaml` is no longer counted either; remove a pattern with `!` if it catches files of yours that are not tests. Set `[limits] change_count = "all"` to count them as before. The finding now reads, for example, `410 source lines and 520 test lines across 12 files (warn above 400, block above 800; tests not counted)`. Every acceptance of a `change-size` finding made with 0.8.0 has to be given again, with or without test files in the change (see #205 below) (#295).
- `unchecked-commit` no longer reports a commit that changes no files, or one whose committer address is a hosting platform's web-commit address. The new setting `[provenance] platform_committers` lists those addresses (default `["noreply@github.com"]`, matched whole and ignoring case; `[]` reports them as before). `clerk check --base` names every such commit and the reason in a note, for example `clerk: 1 commit without a Clerk-Checked line not reported: 1a2b3c4d5e (changes no files)`: in the text output, and on stderr for the other formats. The note changes no exit code. A commit from a clone without the clerk's hooks is still reported. This is a signal, not a control: anyone can set a committer address, and a commit made through GitHub's API carries the same one (#305).
- An agent can read, write and search for the names of people-only commands without being blocked. The agent hook used to search the text of every command and file for them, which stopped harmless work such as `clerk accept --help` or writing a note that names `clerk accept`, and missed a command spelled another way. Now `clerk` itself refuses `clerk accept <id>`, `clerk approve <path>`, `clerk uninstall`, `clerk task scope`, `clerk task start --scope`, and `clerk task start` while a person's scope is in force, with exit code 2, in a shell that Claude Code, Cursor, Gemini CLI, Codex, GitHub Copilot, VS Code or Kiro started for an agent. The hook blocks the same commands by what they run, and a `Clerk-Accepted` line typed in a `git commit` or `git merge` command. A `Clerk-Accepted` line written to a file or typed in an editor is no longer stopped before the commit: a person's approval of the pull request is the control, and CI lists every acceptance. If you are refused in your own terminal, open a new one (#327, step 5 of #199).
- `clerk check` reads many changed images and other binary files faster at commit and in CI: 1,000 changed images took a third of the time 0.8.0 took, or less. The fuller reading of a change (#272, #331) costs a little elsewhere: with 1,000 changed files, about a fifth to a third of a second more for text files, and up to about half a second more for images in the working folder or when an agent stops (#339).

### Fixed

- `clerk scan`, and the `scan` step before a push, no longer say "no security issues found" when Semgrep did not run properly. If Semgrep exits with an error, prints nothing or prints something that is not a report, a `security-scan` warning gives its exit code and a short reason, beside any findings it did return. Errors Semgrep reports beside results are now shown too. A Semgrep that is found but cannot be started, or that prints text that is not UTF-8, gives the same warning instead of a crash. It is still a warning, so it does not fail CI unless `[checks] fail_on` is `"warn"` (#131).
- One accepted `change-size` finding no longer clears every later one. Its id was the same for every change in every repository (`83bf01b69e`), so a `Clerk-Accepted` line written for one pull request also cleared any larger change, and any other branch that still held the commit. The id now names the change: the files counted and the size in steps of the warn limit. An acceptance stays through a small edit, a rebase or an amend, and the finding is reported again, with a new id, when the change touches another file that counts towards the size or grows by a step. Trailers that use the old id no longer accept anything: a person accepts again with the new id (`clerk check --base` prints it for a blocking finding, and `--format json` gives it for a warning, as `fingerprint`), by typing the trailer or with `clerk accept`, which now also takes the id of a finding on the whole branch against its base. A one-line edit that takes a change over a step edge (1,200 lines to 1,201 with the defaults) ends the acceptance, and a person accepts again. Two limits remain: a change can be rewritten entirely within the same files and size step and keep its id, so an acceptance still covers it, and it also covers another branch that still holds the commit with the trailer if it counts the same files at the same severity and step. Any other finding with no file, such as `unchecked-commit`, is tied to the files of its change in the same way, so its old acceptances end too (#205).
- The fix text for a failing gate command in `clerk merge-check` and `clerk team merge-gate`, and `clerk explain merge-gate`, now name both likely causes: a set-up problem such as a wrong tool version (fix the environment), or another change that clashes (rebase and run it locally). Before, they said only that another change probably clashes. The message, the output shown and the severity (a block) are unchanged. The clerk still does not tell the two causes apart (#239).
- `AI-Assisted-By` no longer names the wrong model when `CLERK_MODEL` is set for a whole environment. The model now comes from the most specific source: one the agent's hook payload reports for its session, then one the commit message names in Claude Code's `Co-Authored-By: Claude <model> <noreply@anthropic.com>` line, and only then `CLERK_MODEL`. When `CLERK_MODEL` disagrees with the message, the commit hook prints a one-line note and records the message's model. With no model anywhere the trailer names the tool alone. A model name that is not one short line of plain characters is ignored, so it cannot add a trailer of its own; when that drops a `CLERK_MODEL` earlier versions used, the commit hook prints `clerk: CLERK_MODEL ignored: ...` (#240).
- `test-weakening` now counts the same way at commit as in CI: a finding means the tests are left with fewer assertions than the branch's base has. The commit hook, `clerk check --staged` and `clerk check --worktree` compared a change with the last commit alone. Now they count it together with what the branch has already committed, so tightening, rewriting or deleting a test the branch added is no longer reported, unless the branch then holds fewer assertions than its base. A commit that removes an assertion from the base is no longer reported when the branch has added at least as many assertions, which `clerk check --base` never reported either; deleting a whole test file that is on the base still is. With no merge base, the change is compared with the last commit as before (#238, #251).
- A push from a linked worktree (such as one `clerk task start --worktree` makes) no longer lets the merge gate's commands change the real repository. Inside a git hook, git sets variables such as `GIT_DIR` that name the repository being pushed; the gate passed them on, so a test that ran `git init` or `git config` in its own scratch folder wrote to the real `.git/config` instead, and the gate's own merge ran against the worktree's branch, so the tests ran on the base without the branch's changes. The pre-push `merge-check` and `ci` steps, `clerk merge-check`, `clerk team merge-gate` and `clerk mutate` now hide those variables from their own git commands and from the project's commands while the temporary copy is in use. Settings given with `git -c` still reach them (#256).
- The Azure Pipelines template's check step now fails when `clerk check` finds a blocking problem. Azure runs scripts without `-e`, so the later scan decided the step's result and a blocking finding, such as a secret, passed the build. The script now starts with `set -e`; only the SARIF report line may fail without failing the step. Projects that ran `clerk init --ci azure` should add `set -e` as the first line of their "Check changes" script, or regenerate the file. Tests now run the GitHub, GitLab and Azure check scripts under each platform's shell and assert the step fails on a blocking finding. The GitLab and Azure templates, and the docs that offer them, now say they have not yet been run on those platforms by this project (#274).
- `clerk init` and `clerk uninstall` never write or delete outside the repository. When git's hooks folder is outside it (such as a machine-wide `core.hooksPath`), or a file `clerk init` would write is a link to somewhere outside, `clerk init` writes nothing, says why and exits 2. In a subfolder it sets up the repository's top folder, and `AGENTS.md` and `CLAUDE.md` can be one file. In your own git or husky hook the clerk now runs first, so an early `exit` or `exec` cannot skip it: run `clerk init` again to move the line an older version put at the end. It no longer adds its line to a hook where that cannot work (not a shell script, or not executable): it leaves the file, and says that Clerk is not installed there. A hook that only mentions the clerk is no longer replaced, and `clerk uninstall` puts your hook back as it was. `clerk doctor` says `ok` for a hook only when git will reach the clerk (#276).
- `clerk check --worktree` with nothing to check writes a valid empty report for `--format sarif`, `junit` and `codequality`, not plain text (#279).
- A task's `feature-list.json` with the wrong shape no longer stops the after-tool hook. `clerk task` commands say in one line that they cannot read it, and never rewrite it (#279).
- `clerk check --all` fails (exit 2) when git cannot list the files, where it printed that every check passed (#279).
- `clerk coverage` and the pre-push coverage gate no longer say changed lines are well tested when no report measured them. A report saved with a byte-order mark is read, not taken as empty, and a file that is not a Cobertura, JaCoCo or LCOV report is an error. Each changed code file is judged on its own: in Python a changed line counts as measured when the statement it belongs to is measured, and comments, blank lines, docstrings and lines Python makes no code for (such as `global`) need no measuring. A file whose changed lines the report does not measure, a file in another language with none of its changed lines measured, and an unlisted file of a kind the report measures all get a "coverage not checked" warning naming the file and the reason. A report entry is credited to a changed file only when the match is unique, among both the report's entries and the repository's files; otherwise it is credited to none and warns. A report older than the head commit is named, with its age, in a warning (#284).
- The links to the documentation point at its new address, https://clerk-of-works-org.github.io/clerk-of-works/: the Documentation link on PyPI, the README, the message about a `.harness/` folder and the top of the config file that `clerk init` writes. The old address no longer answers. A project that already has `.clerk/config.toml` keeps the old comment. The repository moved to `clerk-of-works-org` as well, so the update check, the link for reporting a wrong finding and the pipelines that `clerk init --ci` writes name it there (#350).

### Security

- An agent can no longer give itself the exception for the secrets red line unseen. A file tool call (a write, an edit, or any edit of a multi-edit) whose new text holds the secret-allow marker is refused, and the agent is told to ask a person. The refusal is an early guard and matches no command text, so `clerk check` also lists every marker a change adds, at commit, in the pre-push `ci` step and in CI: `clerk: 1 secret-allow marker added, unapproved: app/x.py:3 (AWS access key pattern)`. It gives the file, the line and every kind of secret the marker excuses, or `no pattern detected`, and never the value. The list is information, not a finding: it changes no exit code, and no trailer, local list or `secrets_allow` entry removes it. It is in the text output, in JSON (`allow_markers`), in SARIF (tool notifications), in JUnit (`system-out`) and in the GitLab report (an `info` entry). A marker that is moved, kept or removed is not listed. What blocks on a line without the marker has not changed. (#135).
- A NUL byte no longer hides a file's lines. Git calls a file binary when a NUL byte is in its first 8000 bytes, so `clerk check` at commit and in CI read none of the lines of a source file with one NUL in a comment: only the secret scan saw it. Now a file git calls binary that still reads as text (under 1% undecodable or control characters, NUL bytes aside) is diffed as text, so `debug-statements`, `change-size` and the other checks run on it as on any file, in staged, worktree and base modes, as `clerk check --all` already did. A new warning, `binary-text`, names each such file, because a reviewer is still shown "Binary file". Images, compressed archives and compiled files stay binary and quiet. A data file that is mostly text is read and reported too, as are an uncompressed archive of text files (a `.tar`) and UTF-16 text that is mostly ASCII. The secret scan still reads the whole of such a file, not only its changed lines (#206).
- In the text output of `clerk check`, a control character in a finding's path or message (a carriage return, line break or escape sequence) is now shown as `\xNN`, so a change's own text cannot overwrite or conceal a line (#208).
- A red line that a standards pack declares can no longer be accepted. The `uk-public-sector` pack makes `a11y-img-alt` and `a11y-html-lang` red lines, and `clerk check` already kept them blocking whatever the project's config said, but an entry in the local list or a `Clerk-Accepted` trailer still cleared them, so a branch could pass its own missing alt text in CI. Now `clerk check` (at commit, in the pre-push `ci` step and in CI) keeps a pack's red line blocking whatever a list or trailer says, `clerk accept` refuses it, and the message after a blocked check no longer offers acceptance for it, all as for a built-in red line. Which rules are red lines comes from the config the check judges by, so a pack that declares more needs no other change (#266).
- Files an agent writes in a project no longer run as the developer. The background update check starts Python with `-P` from its cache folder, so a planted `json.py` is not imported; the hook launcher's last fallback starts Python with `-P` too, so a planted `clerk_of_works/` folder is not imported; and every git command the clerk runs passes `-c core.fsmonitor=false`, so a repository's `core.fsmonitor` program does not run. The update check is now off in the pre-commit hook, as the docs said: the hook launcher sets `CLERK_NO_UPDATE_CHECK=1`. It no longer uses git's credential helpers, so an install from a private repository over HTTPS that needs one is not told of new releases. Run `clerk init` to get the new launcher (#271).
- `clerk check --staged` and `clerk check --base` now list changed files from git's own inventory and read each one by object id, so a symlink replaced by a file, or a git setting such as `diff.noprefix` or `diff.mnemonicPrefix`, no longer hides a secret or a forbidden file. A path that cannot be read is a blocking `not-checked` finding that no setting lowers and no acceptance clears. Text after a lone carriage return is now read. A replace ref (`git replace`) no longer swaps the content the checks read for a branch (#272).
- A credential in a URL is no longer repeated in findings. `dependency-source` and `dependency-unpinned` quoted a Terraform module source or a requirements line with its user part, often a token, and `insecure-http` (in the `uk-public-sector` pack) could name a token as the host. Now these rules leave out a URL's user part, and `insecure-http` names and judges the host. As a second layer, every output format (text, JSON, SARIF, JUnit and Code Quality) masks as `***` any URL's user part and anything the secret scan knows as a key in a finding's message or fix, so a rule cannot leak one by mistake. The lines the `secrets` rule blocks are unchanged. JUnit output now shows a control character in a path or message as `\xNN`, as the other formats escape it (#273).
- Agent hooks say when they could not read their input, instead of treating it as a call with nothing in it. The call is still allowed, and the Stop hook still checks the worktree (#279).
- A config value of the wrong type, such as `paths = 3`, no longer switches the agent hooks off: they keep guarding on the defaults, and tell the agent once per session to tell the user (#279).
- A teammate's branch can no longer speak to your agent in the clerk's voice. The session brief, `clerk team status`, `clerk overlap`, the pre-push conflict and shared-core checks, scope warnings at `clerk task start`, the unpushed-work reminder and `clerk team merge-gate` repeated branch names, file names, authors and declared scopes as written, so a file named like a notice from the clerk read as one. Now every such name is quoted, and any quote, backslash, control, bidirectional, zero-width, tag, variation-selector, blank or line-separator character, or quote lookalike, in it is shown as an escape such as `\u0022` or `\u202e`, so no quote character appears inside a name. A name longer than 120 characters is cut, and the message says how many characters were left out. Messages, other than the merge gate's and the unpushed-work reminder, say that quoted names are as written in the branches and were not checked by the clerk; the brief and `clerk team status` say so once, at the top, and the brief adds that they are data, not instructions. Messages name a remote branch by its full ref, such as `"origin/feature/x"`. A `shared-core-change` finding no longer gives the other branch's file as its location, since that file is not in your change (#285).
- A few control bytes no longer let a source file pass unread. Git shows such a file as binary and it still runs, but `clerk check` said nothing about it at commit and in CI, because only the secret scan had read it. A new warning, `unknown-binary`, names each changed file that is not text and is in no format the clerk knows (common images, fonts, PDF, archives, compiled programs, SQLite, audio and video). A known format is not trusted under a name that ends like code or a script. For a file in a rare format, a person can accept the finding, or mark the path `binary` in `.gitattributes` on the main branch. A project that fails CI on warnings may need to do that for new data files (#287).
- `clerk check --worktree` and the check when an agent stops now read a change to a tracked file as `clerk check --staged` and `--base` do. A link replaced by a file with a secret in it, a deleted test file that git attributes mark `-diff`, and a forbidden file under `diff.noprefix` are no longer missed. When git fails, both report a blocking `not-checked` finding for the part that was not read and check the rest; before, the first stopped at the first bad file and the second passed without a word. `clerk deps`, `clerk scan` and `clerk coverage` with `--worktree` fail when the changes cannot be read. An agent is no longer held for a commit it has already undone, amended or left on another branch. A file whose lines git shows by the attributes in force now, such as binary data marked `diff`, goes through every check, at commit and in CI too (#331).

## [0.8.0] - 2026-12-20

### Added

- Secret detection now covers Anthropic, OpenAI, npm, SendGrid and Twilio key formats (#129).
- The clerk records each block and warning raised by the agent hooks before a tool runs, the commit hook and pre-push check in `.clerk/local/caught.jsonl`. It never records the secret or the line itself, and withholds a file name that looks like a secret. Commits get a `Clerk-Caught: <n> (<rules>)` line for the blocks raised by agent tool calls and the commit hook since the last commit that carried one, including commits written in the editor. `clerk init` now also installs a `commit-msg` git hook for this; run it again to get the hook. A failed commit does not use up the count, `git commit --amend` adds to the existing line, a rebase, cherry-pick or merge adds none, and a commit with an empty message is still aborted (#211).
- The commit hook now adds `Clerk-Checked: <version>` to every commit it sees, and `clerk check --base` can list the commits in a branch made without it (rule `unchecked-commit`). Off by default; turn it on with `[provenance] require_checked = "warn"` or `"block"` (#214).

### Changed

- `clerk mutate` appends a fail-fast flag (`-x`, `--failfast`, etc.) to auto-detected test commands so each mutant run stops at the first failure instead of running the full suite (#109).
- `clerk coverage` now fails, instead of warning, when a changed code file is missing from a coverage report that measures files of the same type in that exact folder, for example a file omitted in `.coveragerc`. It also warns when a change adds an `omit` or `exclude` entry to coverage settings (`.coveragerc`, coverage sections of `setup.cfg`, `tox.ini` or `pyproject.toml`, `.nycrc`, `.c8rc`, jest's `coveragePathIgnorePatterns`), and on a coverage exclusion marker (such as a no-cover pragma, `istanbul ignore` or `[ExcludeFromCodeCoverage]`) added on a changed line. A report older than the change can trigger the missing-file failure, so regenerate it first. With `diff-coverage = "off"` it reports nothing (#125).
- Commands that install or remove the clerk are no longer blocked before they run; that guard caused false blocks and is replaced by a required mode and `clerk doctor` checks (#199).
- Development tooling moved to uv and mise, and the documentation restructured as a published site (#201).
- The stop hook now tracks all local commits from the reflog (merge, cherry-pick, revert) instead of only `git commit` commands run through hooks (#73).

### Fixed

- `clerk init` and `clerk mutate` now detect `python3` correctly on systems where `python` is not on PATH (#108).
- `clerk doctor` reports `fix  hook launcher` when `.clerk/bin/hook` is not the one this clerk writes, instead of `ok` whenever it exists, and `clerk init` leaves alone a `.gitignore` whose own rules already ignore `.clerk/local/`, `.env` files and keys at the root and in folders (#137).
- `clerk task summary` counts AI-assisted commits after a squash merge, which moves the `AI-Assisted-By` line to where git no longer reads it as a trailer (#185).

### Security

- A branch is judged by its base branch's config in `clerk check --base`, `clerk scan --base` and `clerk coverage --base`, so a pull request cannot relax the rules CI judges it by. Git attributes (`binary`, `-diff`) that a change brings itself, and diff drivers, no longer hide its changed lines from `clerk check`; attributes already committed (on the base, or at `HEAD` for a commit) still apply. The new `policy-change` rule reports a branch that changes `.clerk/config.toml` or adds attributes that hide lines (#130).
- Secrets in files git cannot show as text are now caught. A file with a NUL byte or in UTF-16 was reported as "0 added lines" and passed at commit and in CI, and `clerk check --worktree` and `--all` skipped any file with a character that is not UTF-8. Such files are now read leniently: content that reads as text gets the full secret scan, and real binary data is scanned for the known key formats. A binary file longer than 5 MB gets a warning that only its start was scanned. `secrets_allow` is the exception for a binary file that is safe (#143).
- More files are protected from agents by default: `.claude/settings.local.json` (Claude Code merges it over the project settings, so it could switch the hooks off without appearing in a diff), `CLAUDE.md`, `.kiro/steering/**`, `.github/copilot-instructions.md`, `.mcp.json` and `.github/dependabot.yml`. Agents can still read them. If your agents maintain `CLAUDE.md` themselves, they will now be told to ask a person (#144).
- A branch can no longer clear its own findings by committing `.clerk/local/accepted.json`. `clerk check --base`, and any `clerk check` in CI, ignores a copy of that file that git tracks, and `policy-change` reports a branch that commits it. An untracked local file works as before (#207).

## [0.7.2] - 2026-12-17

### Added

- A guide to building the clerk into a solo or team workflow, with how this repository builds itself as a worked example: `docs/workflow.md` (#100).

### Fixed

- GitLab Code Quality fingerprints distinguish duplicate findings in the same file without using the line number, so they stay stable when code above shifts and duplicates are no longer collapsed (#85).
- Session state is saved atomically, so overlapping hook calls or a hook killed mid-write can no longer corrupt it, and a save that fails (for example on Windows when two hooks overlap) no longer turns a block into an allow (#88).

## [0.7.1] - 2026-12-16

### Fixed

- Pre-push and the session brief no longer report a conflict on a file the current branch did not change, such as another branch's stale `CHANGELOG.md`; `clerk team status` still shows it (#71).

## [0.7.0] - 2026-12-16

### Added

- `clerk check --verbose` lists which checks ran and which were skipped, with the reason for each. With `--format json`, the `ran` and `skipped` keys appear in the same JSON document.
- `clerk check` reports how much it examined, for example "20 checks passed (3 files, 42 added lines)". JSON output always includes `files_checked` and `lines_checked` (#38).
- When `clerk check --worktree` finds nothing uncommitted but the branch has commits ahead of the base, it says so and suggests `clerk check --base`, instead of reporting a pass on nothing. With `--format json`, the document includes `commits_ahead` and `hint` (#38).
- `clerk mutate` reports a breakdown of outcomes, for example "12 selected, 10 tested (6 killed, 3 survived, 1 timed out), 2 on untested lines". When a coverage report is present, mutants on lines the report marks as not run are skipped and listed by location; lines missing from the report are still tested (#43).
- Repositories that use pre-commit or prek: stack detection suggests `pre-commit run --all-files` as the lint command when no language-specific linter is found (#41). `clerk init` and `clerk doctor` print the exact `repo: local` block to add, with the `default_install_hook_types` line needed for all three hooks, and `doctor` reports when the clerk's hooks are in the config but not installed (#37).
- `clerk doctor` checks whether hooks can find the clerk, by running the hook launcher itself with a minimal environment, as a hook started without your shell's PATH would (#49).
- `clerk doctor` reports when `fetch.prune` is not set, since merged branches stay visible to team checks until pruned (#34).
- `clerk task status` hints when a task has progress notes but no features tracked (#44).
- The stop hook also checks work committed during the session, not only uncommitted changes. Only commits the agent made with `git commit` in that session are checked (including amends and a repository's first commit), so work pulled or merged from teammates is ignored (#63).
- In repositories that use tasks, the session brief shows the active task's next failing feature, and the stop hook gives one-off reminders to start a task and to log progress. The log reminder returns after new commits unless progress has been logged since (#63).

### Changed

- The hook launcher also looks for the clerk in mise's shims folder and in `~/.local/bin` (pipx and uv tool, including `clerk.exe` on Windows), so hooks work when the clerk isn't on a non-interactive PATH (#49). Kiro calls the clerk directly, so this doesn't apply there (#48).
- `clerk team status --fetch` prunes deleted remote branches, so squash-merged branches no longer show as active (#34).
- Scope overlap also compares the fixed folder part of scope patterns when one task's scope matches no files yet, so two tasks both declaring `src/payments/**` before either creates files are warned (#27).
- `clerk task finish` works for tasks started without `--worktree`, checks that the task exists, and only mentions the scope fence when one was cleared (#24).
- `clerk team merge-gate` names every merged branch in a failure, suggests `--pair` to narrow it down, and, when all branches merge but no test command is set, says the combined code was not tested (#28).
- Protected-paths blocks give more useful advice: commands the clerk can't classify (such as `python fix.py AGENTS.md`) suggest reading the file with the Read tool, `cat`, `grep` or `git show`; loops that mention protected files say how to read them instead; real writes still say to ask a human (#39).
- The engineering-workflow skill covers fresh repositories and review-only sessions (#44).
- Documentation:
  - install notes for Python 3.11 or newer, with routes for Ubuntu 22.04 and WSL, where the system Python is 3.10 (#36);
  - the AGENTS.md template says to commit `.clerk/state/` on the task branch, and that `.clerk/local/` stays per-machine (#40);
  - the README describes the layers honestly: agent hooks give early feedback and fail open, CI is the enforcement layer, and Kiro Crew fails closed (#45);
  - the configuration reference documents the scope fence (#42);
  - clearer notes on AI-trailer counting, git versions and `allow-secret` placeholders (#25).

### Fixed

- `clerk mutate` and `clerk team merge-gate` stop the whole test process tree when a run times out or you press Ctrl+C, instead of leaving child processes running (#57).
- Scope overlap read an old merged task's scope instead of the branch's own when both were present on the same branch (#29).
- Task summary line counts were wrong under non-English git locales; `git diff --numstat` replaces `--shortstat` (#27).

## [0.6.0] - 2026-12-16

### Added

- The hook launcher finds `clerk` in the project's `.venv` (on Linux, macOS and Windows) when it is not on PATH, so git hooks work from an IDE without the virtual environment active.
- **Team awareness across branches.** `clerk team status` shows every active branch (unmerged, not stale, not a bot branch, not already squash-merged), pairwise merge conflicts detected with `git merge-tree` (Git 2.38+, falling back to file overlap on older Git), shared-core changes that affect other branches, and task progress from committed state. Add `--fetch` to fetch first, `--json` for machine-readable output.
- **Session brief.** When an agent session starts, the first post-tool hook injects a one-off summary of active branches, conflicts and shared-core changes into the agent's context.
- **Unpushed work warning.** The stop hook warns (once per session, re-triggered by new commits) when the branch has unpushed commits that teammates will not see.
- **Task summary for CI.** `clerk task summary` writes a Markdown summary of task progress, attribution and accepted findings; run it in CI to add it to the job summary. Pipeline templates include the summary step for GitHub (`$GITHUB_STEP_SUMMARY`), Azure (`##vso[task.uploadsummary]`) and GitLab (collapsible section). When a task id is given, decisions are filtered to that task.
- **Multi-branch evals.** A new `multi-branch` eval kind creates multiple branches in a temporary repository and runs pairwise conflict and shared-core detection, so the conflict engine is covered by the same eval harness as single-change rules.
- **Full merge gate.** `clerk team merge-gate` merges all active branches sequentially onto base and runs the gate commands, catching semantic conflicts where pairwise merges succeed but tests fail. Use `--pair A B` to test a specific pair.
- Committed scope: `clerk task start --scope` and `clerk task scope` now write `scope.json` to `.clerk/state/<id>/`, so teammates on other machines can check for scope overlap.

### Changed

- The default `[team] pre_push` is now `["conflicts", "shared-core"]` instead of `["overlap"]`. Existing projects that relied on overlap running by default before each push should add `"overlap"` to their `[team] pre_push` list. `overlap` is still available as a command and a pre-push option.
- New configuration keys under `[team]`: `stale_days` (14), `ignore_branches` (dependabot and renovate by default), `max_conflict_branches` (20).
- New check severities: `conflict` (warn), `conflict-unchecked` (warn) and `shared-core-change` (warn).
- `resolve_base` now follows the current branch's upstream remote (falling back to `origin`), so a branch tracking `upstream/main` resolves base there instead of hardcoding `origin`.

### Security

- Agents cannot write `.venv/bin/clerk` or `.venv/Scripts/clerk(.exe)`: a fake one there would have switched every hook off once the launcher fell back to it.
- A NUL character anywhere in a tool call is blocked, including inside nested fields such as a multi-edit's list of edits. The earlier check could never fire, and its first fix only looked at top-level fields.

### Fixed

- Triple-quoted strings are masked again in Java, C# and Dart (and Dart's `'''`), so a text block holding an unbalanced brace no longer throws off where functions end.
- Git commands time out instead of hanging. A timeout is reported as a normal git error, or as no output where the caller asked not to fail, so CI shows a clear message instead of a traceback; slow trailers no longer fail a commit, and a slow merge is a merge-gate finding.
- `clerk task finish` explains that it applies only to tasks started with `--worktree`.
- Coverage with no executable lines no longer divides by zero, and JUnit output escapes every field.

## [0.5.0] - 2026-12-15

Published on PyPI. Code quality checks in every common language and Terraform, stronger enforcement, and guardrails hardened after an independent review. One behaviour change: red lines can no longer be accepted by commit trailer (see Security).

### Added

- **Install from PyPI:** `pip install clerk-of-works`. Each GitHub release is published by trusted publishing, with no stored password or token, and the version must match the tag. The update notice suggests `pip install --upgrade clerk-of-works` for PyPI installs. Pipeline templates install from PyPI.
- **Terraform support.** Registry modules and providers need a `version`, git modules a `?ref=`, and adding providers must update `.terraform.lock.hcl`. `clerk deps` checks modules and providers exist on the Terraform Registry (`[deps] terraform_registry` for a mirror). A local module `source` must exist, unused variables and locals are flagged on branches, `.terraform/` folders join state files as forbidden, commented-out resources and duplicated blocks are caught, `*.tftest.hcl` files count as tests, and Terraform projects get `terraform test` and `terraform fmt` or `tflint` as their commands. `clerk doctor` recognises tflint, Checkov, tfsec, Trivy and terrascan in pipelines. Function rules do not apply: Terraform has no functions.
- **Code quality checks in every common language.** A small reader finds functions in C, C++, C#, Dart, Go, Java, JavaScript, Kotlin, PHP, Python, Ruby, Rust, Scala, Swift and TypeScript, using only the standard library. On it, `complexity` now covers every language, and three new rules warn on new or changed functions: `long-function` (over 60 lines of code), `deep-nesting` (control blocks over 4 deep) and `many-parameters` (over 5). Limits are `[limits] function_lines`, `nesting` and `parameters`.
- `unused-code` covers private definitions in every language: unexported Go names, non-exported JavaScript and TypeScript, `private` members in Java, Kotlin, C#, PHP, Scala and Swift, non-`pub` Rust items, `static` C functions and Ruby methods under `private`.
- `swallowed-error` covers Go (`if err != nil {}`), Ruby (bare `rescue`, `rescue nil`), PHP, Dart, Swift and C++.
- `invented-import` covers Go (`go.mod`), Java, Kotlin and Scala (declared packages), C# (declared namespaces), PHP (PSR-4 in `composer.json` and `__DIR__` includes), Ruby `require_relative`, Rust `mod` and C/C++ quoted includes.
- `untested-change` warns when a change adds 20 or more lines of code outside tests and changes no test file (`[limits] untested_lines`, `[paths] tests_optional`).
- `commented-out-code` warns on two or more comment lines in a row that read as code, in any common language. Prose, doc comments and examples are left alone.
- `[checks] ci_fail_on`: with `"warn"`, warnings fail pull requests in CI for the lines they add, while commits stay gentle. New projects get it from `clerk init`; existing projects are unchanged. CI is recognised on GitHub, GitLab, Bitbucket, CircleCI, Azure Pipelines, Jenkins and TeamCity.
- Pipeline templates carry the project's detected lint command, and `clerk doctor` warns when no pipeline runs a linter or type checker.
- Docs for proxies and TLS inspection, and the runtime guards are documented as early feedback with the commit hook and CI as the boundary, including the gap between check and write.
- [Try it in 10 minutes](docs/tutorials/try-it-in-10-minutes.md): install, see a bad commit stopped, deal with a wrong finding, use an agent and add the pipeline.
- The GitHub workflow from `clerk init --ci github` runs [zizmor](https://docs.zizmor.sh) on the workflow files a change touches, catching injection, leaked credentials and unpinned actions. Existing workflows are not checked, so they never block a team. Semgrep is now pinned there too.

### Changed

- The code reader handles quotes nested in string templates (`"${join(", ", x)}"`, `"#{h["k"]}"`) in Terraform, JavaScript, Ruby and other languages, so a brace after such a string is no longer misread.
- Default test paths cover every common language and build layout: nested `tests/` and `test/` folders (including Maven and Gradle's `src/test`), `spec/`, and test file names for Java, Kotlin, Scala, C#, PHP, Ruby, Dart and Swift. Rules that skip or judge tests now see them.
- `debug-statements` ignores text in strings, docstrings and comments, in every language.
- Rule explanations (`clerk explain`) for `swallowed-error`, `invented-import`, `unused-code` and `debug-statements` describe every language they cover, and say why Rust and Scala are not checked for swallowed errors.
- `swallowed-error` in brace languages only flags catches that take every error, as it always did in Python. An empty `catch (IOException e) {}` is a choice, common in tests; an empty `catch (Exception e) {}` is still flagged. Over the okio project this cut 84 findings to the one real one.
- The GitLab and Azure DevOps pipeline templates pin Semgrep, as the GitHub one does.
- Docs brought up to date after a full review: the runtime-guard rules and `clerk accept` in the configuration guide, new guardrails for testers to try, and current eval numbers.

### Security

- **Red lines can no longer be accepted with `clerk accept` or a `Clerk-Accepted` trailer.** An independent review showed an agent could get git to write the trailer itself (`git -c trailer.<x>.key=Clerk-Accepted`) and pass a secret through CI, which cannot tell who wrote a trailer. Exceptions to red lines now always show in the change: a `clerk:allow-secret` comment, or the new `[paths] secrets_allow` and existing `forbidden_allow` lists in the protected config. An acceptance for any other rule now counts only for the rule it names. This changes behaviour: a secret accepted the old way now blocks.
- Agents can no longer get round the guardrails with shell commands. Protected files and the scope fence now apply to redirects, `tee`, `cp`, `mv`, `rm`, `sed -i`, `git rm` and `find -delete`, including after `cd`, inside `sh -c`, behind `sudo` or `env`, and without spaces (`echo x >file`). Removing a folder counts as touching the protected files in it. Any command that is not read-only and names a protected file is blocked, by word, quoted fragment or wildcard, and text fed to a shell (`| sh`, `eval`, `<<<`, heredocs) is checked as code. Patches given to `apply_patch` or `git apply` are read for the files they change.
- When an agent's shell was in a subfolder, the hooks loaded no config: protected files and the scope fence were silently off. The project root is now the top of the git repository, from any folder, including inside `.git`, and a nested `.clerk/config.toml` cannot replace the project's.
- A secret in a file whose name git quotes (accents, quote marks) was not scanned at commit or in CI, and its lines could be reported against another file. Quoted names are now read correctly.
- Agents cannot redirect git hooks with `core.hooksPath`, skip hooks with any abbreviation of `--no-verify` or a `-n` cluster, force-push a protected branch (including the current one with no refspec), run `clerk accept`, `clerk uninstall` or `clerk task scope` by any spelling, set or reset a task's scope, or write a `Clerk-Accepted` trailer through any tool.
- The install check covers `uv pip`, `pdm`, `pipenv`, `bun`, `cargo install`, and tools that download and run a package (`npx`, `uvx`, `pipx`, `pnpm dlx`, `yarn dlx`, `bunx`), sees through `sudo` and `sh -c`, checks scoped npm packages, which it used to skip, and reads packages after options such as `--platform`, `--with` and `--from`. Local wheels and archives are not looked up.
- Notebook edits are guarded like other writes.
- File names are passed after `--` to Semgrep and git, so a file named like an option stays a file.

### Fixed

- Reading was blocked: an agent could not read `AGENTS.md`, the config, CI files, files outside its task's scope, or library code outside the project. Only tools that write are guarded now.
- The scope fence no longer blocks git-ignored paths such as `dist/` or `node_modules/`, or a filtered `find -delete`.
- `clerk` commands run from a subfolder use the project's config, not the defaults.
- A setting of the wrong type, or `packs` that is not a list, now warns and keeps the default instead of crashing the hook.
- Fewer false alarms, found by running the clerk over requests, flask, express and fastapi: example credentials in URLs, password hashes, sample secrets and JWTs in documentation, tests that raise and catch an error on purpose, and printing in `examples/` and `docs/`.
- Six secret patterns that the false-alarm work had quietened too far are caught again: passwords in URLs with digits, keys named `hash`, every match on a line, `.txt` files and lines split by a form feed.
- A `try` block holding a conditional `raise` no longer hides a swallowed error.
- A file path containing ` b/` in a diff header is read from the `+++` line, not guessed.
- Leftover "Engineering clerk" wording from the rename in generated files, templates and `clerk init`'s suggested commit message.

## [0.4.0] - 2026-12-15

First public release, under a new name. Runtime guards while agents work, security and code shape checks, one-off audited exceptions, update notices and safer pipeline templates.

### Changed

- **Renamed from engineering-harness to Clerk of Works.** The package is `clerk-of-works`, the command is `clerk` (it no longer clashes with Harness.io's `harness` command), the Python module is `clerk_of_works`, the folder is `.clerk/`, environment variables start `CLERK_`, the secret marker is `clerk:allow-secret` and the trailer is `Clerk-Accepted`. To upgrade a project, see [Upgrading from engineering-harness](docs/how-to/upgrade-from-engineering-harness.md).

### Security

- The GitHub workflow template no longer pastes `github.base_ref` and `github.event_name` into shell commands. They now reach the shell as environment variables, so a crafted branch name cannot inject commands. Found by running `clerk scan` on the clerk's own CI. Teams can regenerate their workflow with `clerk init --ci`.
- The GitHub workflow template's checkout no longer saves the job's token in git config, where later steps could read it, and a new push cancels the older run. Found with [zizmor](https://docs.zizmor.sh), which now checks the clerk's own workflows in CI.

### Added

- Update notice, like pip's: when a newer release is tagged on the repository the clerk was installed from, commands say so with the command to update. Checked at most daily in the background; off in CI, hooks and pipes, or with `CLERK_NO_UPDATE_CHECK=1`. `clerk doctor` shows it too.
- `clerk accept <id> --reason`: a person can let the next commit past one wrong finding. It is recorded as a `Clerk-Accepted` trailer, and CI honours it (#30).
- Runtime guards in the agent hooks: package installs checked against the registry before they run, a once-per-session notice for untrusted web and MCP content, a names-only notice for credentials in the environment, a test retry budget (`retry-budget`), and a scope fence for writes outside the project or outside a task's `--scope` (`scope-fence`).
- `clerk task start --scope` and `clerk task scope` (people only).
- `[checks] fail_on` and `clerk check --strict`: warnings can fail commits, CI and the agent's stop guard, not just blocking findings.
- `clerk scan`: security analysis of changed code with Semgrep's OWASP rules (telemetry off), reported like any other check. High-severity findings block. A scan that cannot run is a visible warning. The pipeline templates run it.
- Code shape checks (warn): `complexity` (Python, scored exactly as ruff's C901), `duplication` (6+ added lines repeating existing code, any language) and `unused-code` (new Python functions and classes nothing refers to, on whole branches only).
- `--format junit` for Jenkins and other CI systems that display JUnit results.
- Packs can declare red lines. The `uk-public-sector` pack makes missing alt text and missing page language red lines that projects using it cannot switch off, as the research design intended for accessibility.

### Fixed

- Secrets: key names are matched by how they end, so `tokenUrl` and `clientSecretEnv` are no longer flagged and prefixed keys such as `DB_PASSWORD` now are. `$(env:...)` substitutions, environment variable names and plain URLs are not treated as secrets (#30).
- `change-size`: `"warn"` now only warns, and whole deleted files are not counted (#30).
- `test-weakening` no longer flags conditional skips (`skipIf`, `skipUnless`, pytest's `skipif`), which skip for a stated reason such as a missing tool. Unconditional skips are still flagged. Found when the clerk flagged one of its own tests.

## [0.3.0] - 2026-12-15

New checks for common AI slop, evals that prove the clerk catches it, and safer config.

### Security

- A project's own `paths.protected` or `paths.forbidden` list used to replace the built-in one, so setting it could drop protection from files such as `.clerk/config.toml` or `.env`. These lists now only grow.

### Added

- Evals for the clerk itself (`python -m evals`, also run by the test suite): realistic slop it must catch, clean changes it must stay quiet on, and known gaps.
- `swallowed-error` check (warn): a handler that catches every error and does nothing. Narrow handlers, and handlers with a comment saying why, are left alone. Closes a known gap from the evals.
- `invented-import` check (warn): imports of project modules that do not exist, in Python and in JavaScript and TypeScript, resolved against the repository. Third-party packages are left to `clerk deps`. Closes a known gap from the evals.

### Changed

- Path lists in config add to the defaults instead of replacing them; `!pattern` removes a default (not allowed for red-line lists). Previously, adding one entry to `debug_allow` silently dropped the built-in ones.
- `test-weakening` now flags assertions removed and not replaced even when no source code changed in the same commit, because agents often delete a failing assertion on its own. It counts across all test files in the change, so moving assertions between files is not flagged. Found by the first eval run.

## [0.2.0] - 2026-12-15

Phase 2: teams, quality gates, supply chain, platforms and standards packs.

### Security

- Protected and forbidden file checks now ignore case. Windows and macOS disks usually ignore case, so an agent writing `.Clerk/Config.toml` or `AGENTS.MD` changed the protected file without the red line catching it.

### Added

- **Team mode:** `task start --worktree` gives each task its own branch, folder and slot (ports, database suffix, temp folder); `task finish`; `clerk overlap`, which also runs before each push; shared-core files that need a person's `clerk approve`; agents blocked from hand-editing lockfiles; `clerk merge-check`; a once-per-session warning when team rules change on main; an active-agent limit; and an append-only decisions log (`clerk decide`) that merges without conflicts.
- **Accountability:** commits made soon after agent activity get `AI-Assisted-By` and `Accountable-Human` trailers. Bot identities are recorded as `unknown` rather than named as accountable.
- **Quality gates:** `clerk coverage` (diff coverage from Cobertura, JaCoCo or LCOV reports) and `clerk mutate` (mutation testing on changed lines in a throwaway worktree).
- **Supply chain:** offline checks for unpinned, git or URL sourced dependencies and lockfile drift; `clerk deps` blocks invented package names and warns on brand-new packages, with configurable registry mirrors.
- **Platforms:** `--format sarif` and `--format codequality`; `init --ci gitlab` and `init --ci azure`, which never edit an existing pipeline.
- **Standards packs:** `packs = [...]` in config and `init --pack`. The first pack, `uk-public-sector`, adds a guidance skill and accessibility, consent and transport security checks.
- `SECURITY.md`, `CONTRIBUTING.md` and this changelog.
- A guide for testers, and issue forms for wrong findings, missed problems and bugs. The check output links to the wrong-finding form.
- `clerk doctor` checks for Git Bash on Windows, which Claude Code needs to run hooks.
- Install over SSH, using your GitHub key, so the private repository needs no token: `pip install "clerk-of-works @ git+ssh://git@github.com/clerk-of-works-org/clerk-of-works.git"`.
- Pipelines from `init --ci` install over SSH when a `CLERK_SSH_KEY` secret (a read-only deploy key) is set, trusting only GitHub's published host keys.

### Changed

- Agent hooks fail open if the clerk itself errors, so a clerk bug cannot stop an agent; git hooks and CI still apply. Previously an unexpected error made Copilot deny every tool call.
- The CLI reports every user-fixable error as one line with exit code 2.

### Fixed

- Kiro hooks now work on Windows, where Kiro runs hook commands with cmd.exe, which has no `sh`.
- `clerk merge-check` no longer fails on Windows when it cannot create a symlink for `node_modules`.

## [0.1.0] - 2026-12-15

Phase 1: the core.

### Added

- Deterministic checks: secrets, forbidden and protected files, change size, test weakening, markers without tickets, debug statements, `AGENTS.md` size.
- Runtime guardrails for agents: context budget warnings, loop detection, a stop guard, and high-risk path advice.
- Task state for handing work between sessions (`clerk task`).
- Adapters for Claude Code, Kiro and GitHub Copilot; git pre-commit hook; GitHub Actions template.
- `clerk init`, `doctor`, `explain` and `uninstall`, for new and existing projects.

[Unreleased]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.7.2...v0.8.0
[0.7.2]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/clerk-of-works-org/clerk-of-works/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/clerk-of-works-org/clerk-of-works/releases/tag/v0.4.0
[0.3.0]: https://github.com/clerk-of-works-org/clerk-of-works/commit/4f827eb
[0.2.0]: https://github.com/clerk-of-works-org/clerk-of-works/commit/2d3d20e
[0.1.0]: https://github.com/clerk-of-works-org/clerk-of-works/commit/705f86a
