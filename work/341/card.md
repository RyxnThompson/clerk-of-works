# Card for #341: `ready` covers the main it will merge into
**Outcome.** `loop:ready` means: this commit, holding main's newest commit, passed its checks and was reviewed, or adds only main to a reviewed one (decision 7). When main moves, the label goes and one comment says why.
## Must never happen
- **N1.** The label is given or stays when the commit lacks main's newest commit: main moved during or after the review, twice, or was replaced; clash or not; whatever the platform's settings.\
  `test_n1_*`
- **N2.** An unreadable main or comparison passes for up to date, or a merge not worked out yet for "no clash".\
  `test_n2_*`
- **N3.** A review is believed when it names main's newest commit but its own commit lacks it.\
  `test_n3_*`
- **N4.** A review that names no main, or an older one than its commit holds, gives the label, or main moved back keeps it (decision 1).\
  `test_n4_*`
- **N5.** A moved main alone marks the loop as stuck, is said twice, or is said when nothing shows it.\
  `test_n5_*`, `test_n2_*`, `test_n4_*`
- **N6.** Bringing main in hides a stuck loop: it buys a third fix round, clears a stuck mark, or excuses a count that did not fall between two `changes` reviews.\
  `test_n6_*`: passes today
- **N7.** The rule or its comment names a product.\
  `test_n7_*`; the rule: the reviewer searches lines added to `rules.py` and the standing files
- **N8.** The label comes back unreviewed when one of these is not shown or unreadable: the newest review is a `ready` that still counts; main's newest commit is in; all files but task notes are as a clean merge leaves them, none changed on both sides; every required check passed.\
  `test_n8_*`: passes today
## Now, and after
- **E1.** PR #343, 22 December: main moved at 20:58, ready at 21:14. Now: labelled. After: a comment instead.\
  `test_e1_*`
- **E2.** Main moves, nobody pushes. Now: the label stays. After: one run takes it off every open pull request.\
  `test_e2_*` for one; all: the reviewer dry-runs the workflow's command; then by hand: Ryan, at the first merge after committing
- **E3.** Then the loop catches up unasked: main is brought in; when the checks pass and N8's list holds, or else after a new `ready`, the label returns and the comment clears. However often, it uses no fix round.\
  `test_e3_*`; "unasked": by hand: Ryan, at his next merge with another loop `ready`
- **E4.** After ready, main is brought in and a review finds a fault. Now: stuck for good. After: an ordinary fix round.\
  `test_e4_*`
- **E5.** Merging a pull request behind main is refused. Reported for PR #343, unrecorded.\
  `gh api repos/clerk-of-works-org/clerk-of-works/rules/branches/main` shows `"strict_required_status_checks_policy":true`; by hand: Ryan, when next behind
## Must stay as it is
- **S1.** A push or a failed check takes the label off. The guard only reads, sets labels and keeps one comment. Its older tests keep every assertion.\
  `test_s1_*`; the last: `git diff origin/main... 'tests/test_loop_guard_*.py' | grep '^-.*assert'` prints nothing
- **S2.** One that was not ready hears nothing when main moves.\
  `test_s2_*`
## Possible only if, and waits for
- E2 on every pull request needs a workflow file that you commit; until then, the label goes at its next event. #332's build is on main.
- **Your approval.** A session pushes main in, which drops it; you approve the final commit. "Update branch" keeps it, on one you have not seen (#357, #348, #349).
## Decided by Ryan, 22 December (his review of PR #348, 23:42)
1. **The review names its main.** It is checked against the commit, never believed alone. This is how main moved back is caught.
2. **Bringing main in uses up no fix round.** The review says ready, naming its older main, and the label waits. So you may see ready before you can merge. The limit stays two (N6).
3. **Every loop catches up by itself when main moves.** You type nothing. Each of your merges costs every other open loop a round, about 44 minutes (PR #336); by 7, its tests. Only your merges cause these rounds. If a session has died, or left after 3 hours, the label stays off and the comment shows why.
4. **Main moves during a review: finish it, then review again** (unless 7 passes). Its findings count. Just before you merge, the platform refuses (E5).
5. **Bringing main in clashes: the engineer settles it,** and asks you if behaviours conflict. It is reviewed as new code. The comment says whether it clashes, not in which files.
6. **Main changed something unrelated: the smallest review** (unless 7 passes). Main's changes, where they meet, whether the merge is exactly what a clean one gives, any line that differs, every test run.
## For Ryan to decide (written for b)
7. **Only main has moved: must an agent review again?** 23 December: eight such reviews found no blocking fault in the code; you merged #355, #357, #348 without one.
   - (a) Always, as in 6. It may see a clash in meaning that no test does. Every other loop waits for it.
   - (b) Only if N8's check fails; else you wait for tests alone. Risk: different files clash in meaning; no test or agent notices.
   - (c) b, but a when both sides changed `src/` or `tools/`: less risk, more waiting. **Advice: b.**
## For the engineer
**Waiting and catching up** are #332's: by its 4 (a) and Ryan's decisions of 23 December, 11:25 (in place of its 1 (c) and 3 (b)), every waiting session looks at least every 8 minutes and leaves after 3 hours; when main moves, the engineer brings it in, runs everything again and pushes. That is on main (#373). This build changes the same standing files.

**You may change:** `tools/loop_guard/` except `config.toml`; `tools/loop/engineer.md`, `reviewer.md` and, for `after` only, `wait.py`; `tests/test_loop_after.py`; `tests/test_loop_guard_*.py`; in `tests/fixtures/loop_guard/` new files only, never a recording that is there; in `tests/test_loop_wait.py` only the texts it pins from the standing files; in `tests/test_card_341.py` only the `expectedFailure` marks; `.gitignore`, for a new file's line. The older tests may change what they set up, such as adding `main-reviewed:` to an old recording's review as they load it, never what they expect (S1). The reviewer reads each line removed from them, as S1's command misses an expected value on a line of its own. Anything else, this card included: stop and ask Ryan.

**Only Ryan can:** commit under `.github/`, and change `config.toml`. Put the workflow for E2 in `tools/loop_guard/` as a second draft, since the first one's tests are exact. It starts when main moves and runs the guard on every open pull request, one run at a time for each, so that no comment is posted twice. Today's permissions are enough to read files and commits.

**Fixed words, which the tests read:** the field `main-reviewed:` in the `loop-review` block, a full commit id; in the comment, in any letter case, "main has moved", and one of "clashes: yes", "clashes: no" or "clashes: unknown". Labels, and the command `python3 -m tools.loop_guard.cli --pull <n>`, stay as today.

**The named main (N3, N4).** It must be the newest commit of main that the reviewed commit holds: the platform's merge base of the two. So it can be older than main's newest, and a main that was moved back or replaced no longer fits.

**The check by code (N8).** R is the commit of the newest review, M main's newest commit, B their merge base, H the pull request's newest commit.
- It applies only if M is not B, so a push without main takes the label off as today, even one of task notes alone.
- R's review must give the label by every rule of today, except that R need not be H. The checks that count are H's.
- H holds M and R, so the same change made again on main needs a review. For every path outside `.clerk/state/`: if only main changed it since B, H has M's version; else, if main did not, H has R's. A path that both changed, even alike, fails. So does one in H that no side explains. How many commits lie between R and H does not matter.
- If Ryan's Request changes was made on a commit that already holds R, R's review came too late and does not count. If that cannot be read, no label.
- Read the files with `git/trees/<commit>?recursive=1`. A version is its `mode` and `sha`; leave out entries of type `tree`. `truncated: true`, or any read that fails, "not found" too, means no label. Use no git and no other program, and write no file. The stand-in fails a read it does not know by name: use another. The platform's list of changed files in a comparison will not do: it shows no mode and ends at 300 files, so the stand-in leaves it out.

**When the comment says "main has moved" (N5, S2).** When H lacks M and the newest review is a `ready` that still counts, whatever the checks say, whatever was pushed since, and whether or not its `main-reviewed:` fits. A stuck loop with such a review hears it too. It is a note, not a call for a person, and stands beside any other note. "Not ready" in S2 is every other pull request.

**When main is in and the label is not back,** a comment that is already there stops saying "main has moved", and says in your words what it waits for: the checks, or a review. If there is none, none is posted. The reviewer tries both.

**Reviews from before the build** have no `main-reviewed:`, so they give no label, with no exemption by date. An open pull request then needs one new review: say so in the pull request. When a `ready` review's `main-reviewed:` is missing or does not fit, the comment names the field.

**When the pull request, its reviews, its comments or its checks cannot be read,** the run fails and changes nothing, as today: a label that is there stays until the next run. **When main, or how the commits compare, cannot be read,** the run does not fail: the label goes, and if the newest review is a `ready` that still counts, the comment says that main could not be read. The reviewer tries this.

**The `after` command** (`tools/loop/wait.py`) says `not ready` today unless the newest review is of the very commit handed over. After a catch-up that passed the check by code, both sessions would hear that without end, and the reviewer would review after all. So it must not say it then: by the same check, not by the label, which can be a run behind. When the check fails or cannot be read, it answers as today, and card #332's tests stay as they are. Shown by your own test, and the reviewer tries it on such a catch-up.

**The standing files must come to say:** the reviewer writes `main-reviewed:`, and a moved main is no finding. The engineer brings main in before the first review and whenever it moves after that, and hands over only when the checks are green: that edit is the event that lets the guard look again. The reviewer then reads the label first: if it is back, no review, and both go on as after a `ready`; if the guard has run and it is not, decision 6's review. The engineer looks at the label before waiting for a review.

**You decide alone, and list in the pull request:** how main is read, how often a read is tried again, the comment's other words, the name of the second draft and of the way to run on every open pull request.

**Write unit tests of your own,** the usual way. The card's tests run the guard as a separate program, so they count for nothing in coverage or mutation. A build could still recognise their data and answer only that: the reviewer tries cases of its own.
