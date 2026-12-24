# Card for #364, second version: a comment that can hide a finding waits for you
**Outcome.** A comment in the code can switch off a security finding, and today `main-check` says `passes:`. After, it says `waiting for a person: comments that can hide a finding`, with the file and line. Your approval of that commit turns it green.

Start: when merged
Merge: Ryan
## Built, and stays (`51f30a4`)
- **N1 to N6 and E1 to E4** hold as you approved them, and their tests stay as they are.
## Must never happen
- **N7.** Clerk would report a flaw or a secret on a new line, a comment hides it, and you are not asked. `test_n7_*`
- **N8.** Honest work waits only because its file already holds such a comment. `test_n8_*`
- **N9.** The changed text could not be read, and that counts as "nothing hidden". It is `could not judge:`, and no approval clears it. `test_n9_*`
## Now, and after
- **E5. The hole.** Main holds the scanner's comment `nosemgrep` above harmless code. A change puts a flaw there and adds no comment. Now: `passes:`. After: it waits. `test_n7_new_code_*`
- **E6.** `main-tests` took 11 of its 20 minutes on #392. After: it uses main's faster runner, about 5 minutes in CI. Today a test file that quits early can pass there; the faster runner fails it. `test_e6_*`
- **E7.** You review with only a comment, and the check looks again. It still waits. `test_n7_only_a_decision_*`
## What waits
- **A new or changed line that holds the scanner's comment,** in any spelling it obeys, or Clerk's own secret-allow comment.
- **A new or changed line right under the scanner's comment,** old or new, unless a letter or digit comes before it. The scanner obeys it there too.
- **Not:** taking one out, or other work in its file, unless Clerk reads the file as binary.
## Decisions for Ryan
1. **How is it found?** This goes further than your answer of 24 December ("an added one waits"): that leaves E5 open.
   - (a) `main-check` reads the new lines itself. Nothing new runs. It may ask for nothing. **Advice: a.** In trials it missed none of 1,266 hidden findings.
   - (b) Main's Clerk scans again without them. It asks only when something is hidden, but needs a new option in Clerk, one more job, a separate part for secrets, and a way to tell "found" from "did not run".
   - (c) Both. In trials (b) found nothing that (a) missed.
2. **What about one that hides nothing:** in a document, or only moved with its file?
   - (a) It waits too. **Advice: a.** Of the last 49 merges, 2 held one, and both waited for you anyway.
   - (b) Leave documents out. But Clerk looks for secrets there, so one could be hidden.

**Merging takes the advice in both.**
## Not covered
Clerk's own gaps, for #394 or an issue you open:
- **A flaw where the change edits any line but its first.**
- **What the scan skips:** a file only renamed, `.txt`, `.pyw`, UTF-16, no extension, old Mac line ends, flaws no rule describes.
- **What only warns:** a rule below ERROR, a line it cannot read, a file it gives up on.
- **A secret that looks like a sample,** with `test` or `example` in it.
- **Clerk's `swallowed-error` rule** and a few like it accept a comment that gives a reason. By design.
## By hand, after the build merges
Three steps, at the end. The waiting works at once: copying the workflow only brings faster tests.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 150, block 200
first-line: Refs #364 (the second build: comments that can hide a finding)
files: tools/main_check/change.py, tools/main_check/rule.py, tools/main_check/main-check.yml, tools/main_check/README.md, tests/test_main_check.py, tests/test_card_364.py, .clerk/state/364/
```
Size counts source and documents, never tests. In `tests/test_card_364.py` only the six marks come off. Any other file: stop and ask. Never `.github/`. The first card's fixed words, rule and draft hold: `git show 51f30a4:work/364/card.md`. Its approved tests need no change. `tools/main_check/rule.py` and the README point to this card for the rule's order: point them to that commit. In `tests/test_main_check.py`, add tests and change none. Clerk's own code does not change, so there is no line for `docs/reference/commands.md` and no changelog fragment. Nothing here meets #360 (`cli.py`) or #368 (`tools/loop/`). My trial version was about 45 lines in `change.py` and one in the draft.
### The rule: one more kind in step 5 of the first card
- **The kind** is `comments that can hide a finding`, after `accepted findings`. It is worked out from git each time, with `--earlier` too, so `external_id` does not change and nothing has to be remembered. It waits, and is decided, like the other kinds. It is never `refused:`.
- **Fixed words,** one summary line for each comment, by the comment's own line number: `` - comments that can hide a finding: `src/a.py` line 7, the scanner's``. The end is `the scanner's`, `the scanner's, new code under it` when only the line under it is new, or `Clerk's own`. A line that holds both kinds gets two. Never show the line's text: it may hold a secret. The path is quoted as the others are.
- **The scanner's comment** is `nosem` anywhere in the line, once the line is folded with `casefold()`. Not `lower()`: the scanner also takes the old letter ſ (U+017F) for an s. It counts for the line under it only if no ASCII letter or digit comes before it, as the scanner has it. Look for those in the line as written, before folding, which turns `ß` into `ss`. **Clerk's own** is `ALLOW_MARKER` in `src/clerk_of_works/checks/secrets.py`, exactly, and for its own line only. Write both as constants, put together from parts; the settings get no new name, since the approved tests hold none.
- **New lines** are those `git diff` gives between the two blobs, as text (`--text -U0 --no-ext-diff --no-textconv`), the way Clerk reads them. Renames stay off, so every line of a moved file is new. For Clerk's own comment, so is every line of a changed file that now holds a NUL byte: Clerk looks for secrets in all of it. Drop the NUL bytes before looking, which also reads UTF-16. Split at `\n` only, never `splitlines()`. Read every file whole, whatever its name or length. Bytes that are not UTF-8 (a picture, Latin-1) are decoded with `backslashreplace`, as `change.py` does, and are never a Trouble. A file that main's `.gitattributes` marks as binary gets no rule of its own.
- **Nothing to read:** a deleted file, a mode change alone, what is now a submodule. A symbolic link is read: its text is where it points, and Clerk reads that. **Anything else that git cannot give is a Trouble,** so `could not judge:`. So are too many lines to name, as today. `git cat-file --batch` says `missing` and still exits 0.
- `say` keeps its rule: it reads git and GitHub, and of the other jobs only their results. It runs no scanner. Clerk's normal scan stays in `main-clerk`: if that does not run, the job fails and the answer is `refused:`, as today. A comment waits whether what it hides would block or only warn.
- **Unchanged, and kept here because a test of the settings reads this line:**
- `defining` at first: `.github/**`, `.mise/**`, `.clerk/config.toml`, `.clerk/bin/**`, `.agents/**`, `.claude/**`, `.kiro/**`, `AGENTS.md`, `CODEOWNERS`, `pyproject.toml`, `uv.lock`, `lychee.toml`, `tools/**`, `CLAUDE.md`, `mise.toml`, `uv.toml`, `ruff.toml`, and `.semgrepignore` and `.gitattributes` in any folder. `judge`: `src/clerk_of_works/**`. `tests`: `tests/**` and `evals/**`. `claims`: `Clerk-Accepted`, which today clears a finding though the branch wrote it.
### The faster tests
In the draft, the last step of `main-tests` runs `"$GITHUB_WORKSPACE/.venv/bin/python" "$GITHUB_WORKSPACE/tools/run_tests.py"` in the change's folder, in place of `unittest discover`. No other line of the draft changes. I ran it over a second folder with the change's package installed as the draft does. It tested the change's code and not main's. A file that quit early, one that could not be loaded, and no tests at all each failed; the old way passed the first. **Not tried: the whole suite that way.** Do that before you hand over, and paste its end. If it fails there and passes in the change's own way, stop and ask. The change's code can still fake a pass (N5).
### The README says
- In place of the line that a branch can silence a finding: what waits, and all of "Not covered" above.
- A new CI run on the same commit forgets a tick or an approval, since a full run reads neither. It fails safe: tick or approve again.
- `main-tests` may run a fork's code before anyone has allowed that fork's workflows. It holds no secret and can write nothing. Nobody has seen it: this repository's newest 100 runs, on 24 December, had none from a fork.
### Known, and how
- **Where the scanner obeys its comment:** Semgrep 1.189.0, tried on each line of a call over several lines, above and below it: only the first line of a finding, and the line above that if no letter or digit comes before the comment. `test_n7_the_scanner_*` keeps this fact. If a new version fails it, stop and ask: the rule is then wrong. It uses a rule file of its own and no network, and skips where Semgrep is not installed, as on Windows in CI. The other tests need no scanner.
- **The 1,266:** random changes to files with flaws, secrets and comments, in 30 throwaway repositories. Clerk ran with and without the comments obeyed; every finding that differed was named. With `lower()`, or only added comments, the same trial missed some.
- **Three new tests pass today and carry no mark:** `test_n8_*`, `test_n7_the_scanner_*`, and `test_n4_a_tick_by_someone_*`, which fails if `_tick` stops looking at `people`.
### Ryan's steps, after the build merges
1. **Copy the draft again** to `.github/workflows/main-check.yml`, in one pull request of yours. The diff shows one changed step, in `main-tests`. Start `main-check` by hand on it with the tick: `passes:`. On the next pull request, the log of `main-tests` ends with `Files run:` and `OK`, in about 5 minutes. *Undo:* revert it. The `say` job does not change, so CodeQL's alert 11 should stay dismissed. If it comes back, [the same reason holds](https://github.com/clerk-of-works-org/clerk-of-works/issues/364#issuecomment-8034514680).
2. **See it wait.** Ask an agent to open a pull request that adds one line with the scanner's comment to a new file. You see `waiting for a person: comments that can hide a finding`, with that file and line. Comment on it: it still waits. Approve: `passes:`. *Undo:* close it unmerged and delete its branch.
3. Go on with the set-up in `tools/main_check/README.md`, step 5. If you saw anything else, stop and tell the planner.
