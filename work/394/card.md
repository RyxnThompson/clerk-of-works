# Card for #394, #399 and #400: the security scan says when it does not know
**Outcome.** `clerk scan` says "no security issues found" only when it read every changed file that could hold code, and left out no flaw the change caused. The limits are below. In CI, its warnings fail where yours do.

Start: when merged
Merge: Ryan
## Must never happen
- **N1.** A change causes a flaw the scanner finds, and it is left out. `test_n1_*`
- **N2.** An old flaw that the change did not touch is reported. `test_n2_*`
- **N3.** A changed file that could hold code was not read, and the scan does not name it. `test_n3_*`
- **N4.** Honest work can never be merged. `test_n4_*`
- **N5.** A warning leaves CI green where the project says warnings fail. `test_n5_*`
- **N6.** Pictures, documents and settings fill your pull requests with notices. `test_n6_*`
- **N7.** One link stops the scan of everything else. `test_n7_*`
- **N8.** Warnings fail anything outside CI. `test_n8_*`
## Now, and after
- **E1.** A change makes a call unsafe on its second line, or deletes the check above it. Now: nothing found. After: it blocks.
- **E2.** `notes.txt` becomes `app.py`, with a flaw in it. The same.
- **E3.** A file uses Python 3.15's `lazy import`, which the scanner cannot parse. Now: a harmless-looking warning. After: `main-check` says `refused:` and names the line.
- **E4.** A new `.sql` file. After: a notice that it was not read. Nothing fails.
## How often
In our last 100 merges, no file would have been named. The default rules found nothing in the Python files of the last 60.
## Decisions for Ryan
1. **A file was not read. What happens?**
   - (a) It fails if someone can cure it: a wrong name or encoding, or edited lines the scanner cannot parse. Otherwise a notice: the check stays green, and only the log shows it. That covers `.sql` and links, but also code under a name the scanner does not know, such as `app.wsgi`. **Advice: a.**
   - (b) Always a notice. Then any unread file can hide a flaw.
   - (c) It always fails. Each `.sql` file or link then needs you.
2. **Valid code that the scanner cannot parse. How does it get merged?**
   - (a) Rewrite it, or you accept that version of the file with `clerk accept` and its id. `main-check` then waits for your approval. **Advice: a.** It takes a computer with Semgrep and a new commit, after each edit.
   - (b) Only rewrite it.
3. **An old flaw, and the change edits a line inside it.**
   - (a) Reported. **Advice: a.** In a noisy trial, about twice as many as today.
   - (b) Quiet, though it may get worse.

**Merging takes the advice in all three.**
## What it still will not tell you
- **Code under an unknown name** gets only that green notice.
- **Text, settings and pictures,** such as `.txt`, `.toml`, `.json` or `.svg`, are not named unless the scanner fails on one: then a notice.
- **A language our rules say little about** counts as read. So does a flaw no rule describes.
- **An old flaw made worse from elsewhere,** or one in an untouched file.
- **A branch's own rule file,** if a project has one. We do not.
- **The scanner's own comment** hides a finding. `main-check` asks you about those (#403).
## Other people's CI
It can turn red with no change of theirs: where warnings fail, scan warnings now do too. New blocks can appear whatever they set.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 650, block 800
first-line: Closes #394, closes #399, closes #400
files: src/clerk_of_works/security.py, src/clerk_of_works/unread.py, src/clerk_of_works/git.py, src/clerk_of_works/cli.py, src/clerk_of_works/accept.py, docs/reference/configuration.md, docs/reference/checks.md, docs/reference/commands.md, docs/how-to/work-on-a-restricted-network.md, docs/how-to/show-findings-in-ci.md, docs/how-to/handle-a-wrong-finding.md, docs/explanation/how-the-checks-work.md, docs/explanation/exceptions.md, changelog.d/394.changed.md, evals/cases/must-report-program-the-scanner-cannot-read.toml, evals/cases/index.txt, tests/test_security_scan.py, tests/test_scan_in_ci.py, tests/test_unread.py, tests/test_paths_and_diff.py, tests/test_accept.py, tests/test_card_394.py, .clerk/state/394/
```
Size counts source and documents, never tests. My trial version was about 470 lines of code, and I expect about 100 of documents. In `tests/test_card_394.py` only the marks change; in the other test files, add tests and change none. All approved tests passed on the trial as they are. Any other file: stop and ask. `cli.py` was also changed by #360, now on main. Nothing here meets `tools/loop/` or `tools/main_check/`. Names and structure are yours; list anything this card does not say.
### Which finding belongs to the change
- **It is the change's** if any line from its first to its last is new, or a line was taken out between them. No `end` in the report: it is one line long. Every finding in a new file is.
- **Otherwise, compare with the old file.** Scan the old version, under its old name and mode, in a temporary folder with the same rules (a rule file in the repository by its full path). The finding is old only if that scan has the same rule, message and columns at the lines these came from, each counted once. Get those lines from the hunks of `git diff --no-index --text -U0`. Comparing words is wrong: see `swapped.py` in the tests.
- **Only when needed:** one second run, for only the files with a finding still to settle. It took 6 seconds in place of 3. If it does not finish, that is the "did not finish" finding of today: a block in CI.
- **So a rename needs no rule of its own:** a flaw the scanner found under the old name is old. Where the old version could not be parsed, compare as usual: only a flaw that its scan did not return is new. A file that was a link or a submodule counts as new.
- A change with no `entry` (made by hand, in approved tests) goes by its added lines alone.
### Which files, and what is said
- **Given to the scanner:** each live, ordinary file that has new lines or could hold code. That adds what `_targets` drops today: only deleted lines, a plain rename, a new mode, `binary` in `.gitattributes`. Still not given: a deleted file (nothing is said), a picture, a document only renamed. With nothing to give, no scanner is needed.
- **Could hold code:** everything but what is known not to, so an ending nobody has heard of (`.wsgi`, `.bak`) is named. Without a `#!` line, these are known not to, in any case: an empty file; the endings and names in `SETTINGS`, `DOCUMENTS` and `PAPERS` in the card's tests, which are the whole list, plus `CODEOWNERS`; dot files such as `.gitignore`, unless `looks_like_code`; and what `formats.known` recognises. `Makefile` is named.
- **The fixed words** are `security-scan: not read: ` and then the reason, one finding for each file, with its path. Never the all-clear line beside one. `warn` where someone can cure it, with the cure as its fix; else `notice`.

| Not read | Level | `main-check` | The way through |
| --- | --- | --- | --- |
| `.pyw`, or an extension in the wrong case; a script with a `#!` the scanner knows that is not executable | `warn` | `refused:` | rename it, make it executable, or accept |
| UTF-16 or UTF-32; a carriage return alone; a Python `coding:` under which its ASCII text reads differently | `warn` | `refused:` | save it as UTF-8, or accept |
| In `errors` with its path: a line from the first to the last it gives is new, or one was taken out inside or right beside them; or it gives no lines | `warn` | `refused:` | rewrite, or accept |
| In `errors`, and none of those lines was edited; or a settings file, since `${{ }}` in a workflow or a Helm template has no other spelling | `notice` | `passes:` | none needed |
| An error with no path: today's words, one finding each | `warn` | `refused:` | run it again, or accept |
| A kind the scanner has no language for; a notebook, which it reads as JSON; not in `paths.scanned`; a link; a submodule | `notice` | `passes:` | none needed |
| Not in the working folder | `warn` | `refused:` | scan a clean checkout, rename it if its name is not UTF-8, or accept |
- **`paths.scanned` proves nothing alone.** The default rules make it hold every file, `.pyw` and `.toml` too. So keep the scanner's names in a table (`lang.json` in Semgrep 1.189.0), with a test against the real one. No list in the report: say nothing about it.
- **The lines in `errors` are a span.** With `def (:` on line 8, the scanner gave up on lines 1 to 9 and lost a flaw on line 1.
- Judge name and encoding on the whole file at any change, and say them even when the scanner is missing. "Executable" is as the file system has it. The time limit is for each run. A file its list leaves out stays a notice, though its language has rules: a rule's own `paths` can do that.
### Failing, and accepting
- `_scan` asks `_fail_on`, as `check` does: `base` unless `--all` or `--worktree`. So what level fails does not change outside CI, for those two, or with neither setting on `warn`; `--all` also scans and names what it does today. The new findings and notices themselves show everywhere else. The `scan` step before a push still only prints warnings, and in our sessions often does not run (#356): that stays.
- **Accepting:** a `security-scan` warning that fails ends in ` | id: <10 characters>`, made from its rule, its path and git's object id of the file, so an edit ends it. Never the working folder's bytes: Windows line ends would change the id. With no path: from the message and the object ids of every changed file, so it is needed again after each commit; the changelog says so. `clerk scan --base` honours the `Clerk-Accepted` trailer for these alone, never for `security-issue` or for a scan that did not run, and shows it as `[accepted]`. `clerk accept` finds the id by scanning last, against the base it already uses. `main-check` already lists the trailer under `accepted findings` and waits. A file that can never be parsed needs this in each change that edits it.
- A `WARNING` finding: fix it, or the scanner's comment with a reason, which waits for Ryan.
### Tests and pages
- 15 tests, 11 marked. `test_n2_*`, `test_n4_a_trailer_*`, `test_n6_*` and `test_n8_*` pass today. `StandInTests` run on Windows; the others need Semgrep or a shell script. 23 wrong versions each failed at least one.
- **The eval case** hides Semgrep and adds a `.pyw` file. It cannot be #394's own flaw: `tests/test_eval_index.py` says why no case may need Semgrep.
- **Pages:** the `ci_fail_on` row names `clerk scan`; the restricted-network page corrects both its "does not fail CI" points (a change that only deletes lines is now scanned); the two on exceptions say that `clerk scan` takes an acceptance, and for what; the rest say what is read, compared and accepted. **The changelog says,** first, that CI can turn red with no change by the project, on which findings, and the ways through.
