# Card for #364: one check that a pull request cannot alter or imitate
**Outcome.** Every pull request into main gets one new check, `main-check`. Main's own workflow makes it, and a GitHub App of its own reports it. You can believe who made it without reading the workflow. It is one more thing a merge needs, once you require it. You still approve and merge everything.
## Must never happen
- **N1.** A branch reports `main-check` itself, by its name, a workflow it adds or a key it can reach. Shown by: `test_n1_*`; demonstrations 3 and 4
- **N2.** "It did not run" reads as a pass: missing, failed, skipped, cancelled, or unable to read GitHub. Shown by: `test_n2_*`. If nothing is reported, GitHub shows "Expected", which means still waited for, and blocks the merge: demonstration 1
- **N3.** A result for an earlier commit, or an earlier main, counts. Shown by: `test_n3_*`
- **N4.** A change to what defines the checks, or to an existing test, passes without a person you list deciding on that exact commit. Shown by: `test_n4_*`; demonstration 1
- **N5.** The green claims too much. **The tests run the change's own code, and that code can fake a pass.** Every pass says so. Shown by: `test_n5_*`
- **N6.** The app does more than report this check, or its access reaches a job that runs the change. Shown by: `test_n6_*`, `test_n1_the_draft_*`; you set its permissions at step 1
## Now, and after
- **E1.** An ordinary change. Now: green from a workflow the branch could have edited. After: also `passes:`, with nothing extra for you to do. Shown by: `test_e1_*`
- **E2.** #379 changed existing tests. After: `waiting for a person:`, with the files named. It blocks. Your usual approval turns it green, without running the tests again. Shown by: `test_e2_*`
- **E3.** Your own #381 changed a workflow. You cannot approve your own, so you start `main-check` by hand for that commit and tick "I have read what changed". Shown by: `test_e3_*`
- **E4.** A pull request runs against a side branch, then moves to main. Now: its old green stays. After: no `main-check` until main's workflow has judged it. Shown by: `test_e4_*`; demonstration 2
## What each green is worth
- **Can be believed:** which files changed, and main's Clerk (check and security scan). They read the change and never run it.
- **Only if the code is honest:** tests, on main's workflow or not. #360 helps for a card's tests alone.
- **As today, a branch can fake it:** `test`, `windows`, `clerk`, `workflows`, `links`. CodeQL has GitHub's own app; I did not try to fake it.
## Must stay as it is
- **S1.** Today's checks, reviews and merging. Shown by: the reviewer sees no change in `.github/` or an existing test
## Outside it
Anyone who can edit the repository's merge rules, or is on their bypass lists, can go round this, and so can anything signed in as you. I cannot see those lists: you check at step 5.
## Decisions for Ryan
1. **What does main's workflow do?**
   - (a) Only reads: changed files, and main's Clerk. A minute or two, but failing tests can still hide behind a faked green.
   - (b) Also runs the tests again, on Linux. About 7 minutes, beside CI. **Advice: b.**
   - Rejected: trusting the CI run after checking GitHub's record of it. The record of an old run of #380 shows today's commit and base, not its own.
2. **Which app reports it?**
   - (a) A new one that has no key: GitHub lets it in only from this workflow on main. It is a preview; if it breaks, merges stop. **Advice: a.**
   - (b) A new one with a key, in an environment only main may use. You look after the key.
   - (c) `clerk-of-works-reviewer`. Nothing to create, but it can also write reviews, and its key serves another workflow.
3. **What does a change to a definition show?**
   - (a) Blocked until you decide, as in E2 and E3. **Advice: a.**
   - (b) Green with a note. You might miss it.
4. **Which jobs are in it at first?**
   - (a) Clerk, and the tests on Python 3.11. **Advice: a,** then add more once it has run for a week.
   - (b) Windows, evals and all versions too. Up to 8 minutes, and more to go wrong.

**Merging takes the advice in all four; another choice changes the card and its tests first.** After the build merges, you do the nine steps under "Set up" below, once.

## For the engineer
**Files the build may change:** new `tools/main_check/` (`cli.py`, other modules, `config.toml`, `main-check.yml`, `README.md`); `.gitignore`, to name them; `tests/test_main_check.py`; the marks in `tests/test_card_364.py`; a new `docs/how-to/run-the-deciding-check-from-main.md`, with its line in `index.md` there and in `zensical.toml`. Anything else: stop and ask. Python's standard library only. **Clerk's part and ours.** Clerk owns the how-to page: any project can copy its workflow, which runs main's Clerk over a change without running the change. No loop, account or app is named there. `tools/main_check/` is ours, and every name is in `config.toml`. Clerk's core does not change.
### Fixed words, which the tests read
- `python3 -m tools.main_check.cli --settings <file> --checkout <folder> --main <commit> --commit <commit>`, with `--earlier`. Both commits are full ids, in the checkout's git. `--main` is `github.sha`, the commit of main the run started from. **It runs from main's checkout; settings come from there, never from the change.**
- Variables: `GITHUB_API_URL`, `GITHUB_REPOSITORY`, `GITHUB_TOKEN` (every read), `CHECK_TOKEN` (the app's; one POST, no more), `GITHUB_EVENT_NAME`, `GITHUB_ACTOR`, `GITHUB_TRIGGERING_ACTOR`, `DECIDED`, and `JOBS`, which is `toJSON(needs)`. Settings: `check`, `app` (its number), `branch`, `people`, `reads` and `runs` (job names: those that only read the change, and those that run it), `defining` and `tests` (path patterns; `**` is any depth).
- The first line is the answer, the check's title, and its conclusion: `passes:` (exit 0, `success`), `refused:` (3, `failure`), `waiting for a person:` (4, `action_required`), `could not judge:` (6, `failure`). Never `neutral` or `skipped`: GitHub counts [both as passes](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks). `refused:` names the jobs that failed. When no check is due, the first line is `nothing posted:` (exit 0). If the post itself fails, it is `could not judge:` and exit 6.
- The summary names each changed defining file and test, and who decided. A pass has one line that starts `Not shown:`, names the jobs in `runs` and says each `can fake a pass`. No text from the change may start a line with an answer. When the jobs passed, `external_id` is `jobs passed at <main>`, and with a tick `, ticked by <login>` after it. If they did not, it is empty.
- It reads four addresses under `/repos/<repository>/`: `pulls` (open, into `branch`), `pulls/<n>/reviews`, `commits/<commit>/check-runs`, and it posts to `check-runs`. It follows every page, and checks each answer itself rather than trust a filter.
### The rule, in this order
1. No open pull request into `branch` has this commit: `nothing posted:`. If several have it, a decision on any of them counts. Whatever cannot be read, in any step, is `could not judge:`.
2. `JOBS`: any job in `reads` or `runs` that failed is `refused:`, whoever approved. One that is missing, or ended any other way but `success`, is `could not judge:`.
3. With `--earlier`, in place of 2: the newest check (highest `id`) with our `app` number, our name and this commit must hold `jobs passed at <main>`. If not, `nothing posted:`. If so, its `external_id` is kept and an answer is always posted, so an old pass does not stand when the reviews cannot be read. Until that check is found, a failed read posts nothing.
4. The commit must contain `--main`; if not, `could not judge:`, and it says to bring main in. The ruleset already demands an up-to-date branch, so the commit is then exactly what merges.
5. Compare the two commits with renames off. Anything done to a path in `defining`, or an edit or deletion in `tests`, needs a decision. A new test does not.
6. A decision is the newest review by someone in `people` on exactly this commit, comments aside, being `APPROVED`; or `workflow_dispatch` with `DECIDED=true`, where `GITHUB_ACTOR` and `GITHUB_TRIGGERING_ACTOR` are one person in `people`, since a run started again keeps its tick; or, with `--earlier`, a tick recorded there by someone in `people`. If none, `waiting for a person:`.
### The draft workflow, `main-check.yml`
- **Events:** `workflow_run` (`requested`) of `ci` and `loop-guard`, and `workflow_dispatch` with the full commit and the tick box. GitHub runs main's copy for the first. The second can name a branch's copy, which GitHub then does not let act as the app. A run of `loop-guard`, which a review starts, uses `--earlier` and skips the other jobs. Runs whose own event is not `pull_request` or `pull_request_review` do nothing. The commit reaches the shell as a variable, and must be 40 hex digits. **Three jobs.** `clerk`: main's Clerk, installed from main, runs `check` and `scan` on the change as files. `tests`: tools as main pins them, then the change's tests. Both have `contents: read`, no secret, no environment, `cache-mode: none` (a run by hand could otherwise write main's cache) and no credentials kept. `clerk` works from main's folder, so that no tool reads a settings file of the change's. `say` (`if: always()`) checks out main, fetches the commit without checking it out, signs in as the app asking for `checks: write` alone, and runs the command. Its own token reads contents, pull requests and checks, and `id-token: write` is for the sign-in. It reads only `needs.*.result`: never an output, artifact, cache or log of another job.
- `defining` at first: `.github/**`, `.mise/**`, `.clerk/config.toml`, `.clerk/bin/**`, `.agents/**`, `.claude/**`, `.kiro/**`, `AGENTS.md`, `CODEOWNERS`, `pyproject.toml`, `uv.lock`, `lychee.toml`, `tools/**`, `src/clerk_of_works/**` (it is the judge once merged), `CLAUDE.md`, `mise.toml`, `uv.toml`, `ruff.toml`, and `.semgrepignore` and `.gitattributes` in any folder. `tests` at first: `tests/**` and `evals/**`.
### Ways to forge it, and what stops each
| A branch could | What stops it |
| --- | --- |
| Edit or delete `ci.yml` or `loop-guard.yml` | N4 names an edit. With `ci.yml` gone the jobs never start, so the missing check blocks. With `loop-guard.yml` gone your approval is not noticed, so it stays blocked. A run by hand judges either |
| Add a workflow or job with our name, or post a check or status by that name | The ruleset takes it only from our app ([GitHub](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)), and so does `--earlier`; demonstration 3 |
| Ask for the app's access from its own workflow, or start `main-check` on its own branch | The app admits one workflow file on `main` ([GitHub](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/creating-a-workload-federation-policy-for-a-github-app)); demonstration 4 |
| Change what a job installs or runs | N4: `.mise/`, `pyproject.toml`, `uv.lock`, an action's pin |
| Cancel or repeat a run | Cancelled: no new check, so what this same commit earned stays. An approval taken back is then stopped by GitHub's own review rule. Repeated: the same main and commit again. A tick counts only if one person both started and repeated it |
| Use an older commit's result, or one from before main moved | N3, and the ruleset's up-to-date rule |
| Leave a cache or artifact | None is read or written. GitHub keeps a pull request's cache from main's runs too ([GitHub](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)) |
| Run against another base, then move to main; or open two pull requests of one commit | E4. The answer is about this commit and main, whichever pull request asked |
| Print something that reads as a pass, or name a file so | N5. Titles are ours, and names are quoted |
| Make its own code turn the tests green | **Nothing.** N5 says so on every pass |
**You may decide alone, and must list:** how the code is split, words after the fixed ones, retries, time limits. Stop and ask about a fifth answer, any other access, or another way to forge it.
**Documentation.** The how-to and the README say truthfully: which checks are of this kind and which are not; the last row above; that administrators can go round it; that it is not a reason to merge without a person. The README holds the set-up below, with how to rename or remove it.
### Set up: Ryan, after the build merges (if you chose 1b, 2a, 3a, 4a). No key is made, so never paste one anywhere
1. **Create the app:** the organisation's Settings, Developer settings, GitHub Apps, New. Private; webhook off. Repository permissions: Checks, write (to report); Commit statuses, write (GitHub offers an app as a required source only with it; it is never used). Make no private key. Note its App ID, a number, and its client ID. **Install it** on this repository only. You see it under the repository's Settings, GitHub Apps. *Undo:* delete the app.
2. **Copy the draft** to `.github/workflows/main-check.yml`, and put the App ID in `config.toml`, in one pull request of yours. In the repository's Settings, Secrets and variables, Actions, Variables, add `MAIN_CHECK_CLIENT_ID` with the client ID; it is not secret. Runs of `main-check` fail until step 3. *Undo:* revert it.
3. **Let the workflow in:** the app, Edit, Credentials, Workload federation, New policy: this repository, that file, branch `main`, events `workflow_run` and `workflow_dispatch` only. *Undo:* delete the policy.
4. **Try it:** press "Update branch" on an open pull request you have not approved. You see `main-check`, reported by your app; approve, and it says `passes:`. GitHub needs one pass in the last seven days for step 5. If not, stop here: nothing depends on it yet.
5. **Require it:** Settings, Rules, Rulesets, `main-checks`: add `main-check` and choose your app as its source. If the app is not offered, save with "any source", open it again and choose it; merge nothing in between. Check that the bypass list is empty, and tell the planner if not. *Undo:* remove that line, which is also the way out if it ever blocks you wrongly.
6. **Demonstration 1.** Ask an agent to open the pull requests for 6 to 9; you only look. One edits `ci.yml` to always pass: `waiting for a person:`, with that file named. One deletes `ci.yml` and `loop-guard.yml`: "Expected". Merging is blocked in both. *Undo, for each demonstration:* close it, unmerged, and delete its branch.
7. **Demonstration 2:** one opened against a side branch, then moved to main. No `main-check` until its next push or a run by hand.
8. **Demonstration 3:** one whose own workflow reports `main-check` as a job, a check and a status, and tries to edit the app's. The merge box still waits for the app's.
9. **Demonstration 4:** one whose workflow asks to act as the app. Its sign-in step fails. If 6 to 9 show anything else, undo step 5 and tell the planner: the card is wrong.
