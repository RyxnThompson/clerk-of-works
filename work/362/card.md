# Card for #362: who decided each gate
**Outcome.** For plan, merge and release, an issue's story says who approved which exact version, and what shows it. A merge no longer counts as approval, and an approval never passes to a newer version. A person decides every gate; rules decide none yet.
## Must never happen
- **N1.** A merge, a label, a comment or anyone else's review passes for your approval. `test_n1_*`
- **N2.** Your approval counts though it is of an older version, was dismissed, or was followed by your Request changes, even one since dismissed. `test_n2_*`
- **N3.** "Could not read" becomes "nobody approved". `test_n3_*`
- **N4.** The policy file gives a gate to anything but a person, or cannot be used and something still counts as approved. `test_n4_*`
- **N5.** A dismissed approval reads as your request for changes. `test_n5_*`
- **N6.** An approval by your account before 21 December, 22:19 UTC, when agents used it too, passes for yours. `test_n6_*`
- **N7.** The platform moves your approval to a newer version, and that version reads as approved. `test_n7_*`
- **N8.** A change to the policy file decides who may approve that change. `test_n8_*`
## What it prints for #341, shortened
```text
Gate policy: 1a2b3c4, owner RyxnThompson
Approval to build: missing, PR #348, RyxnThompson approved 675112c at 2026-12-23 09:15:38; e7edceb was not approved
  decided by: missing
  version approved by: missing
  changed by a person: yes, RyxnThompson asked for changes at 2026-12-22 23:42:29
```
- **E1.** #347. Now: approved because you merged. After: you approved PR #349 at `cb2ce0f`, on your second approval, and PR #358 at `5158921`. `test_e1_*`
- **E2.** #341 and #332. Now: approved because you merged. After: `missing`, #341 as above (`test_e2_*`). For #332 you approved PR #357 at `0c46d23`; `a7c1dce` was not approved (`test_n7_an_approval_moved_*`).
- **E3.** PR #353, your own, merged with no review, had it named its issue. Now: approved. After: `missing`, "merged by its author". `test_e3_*`
- **E4.** PR #358, had a merge queue merged it. Now: `missing`. After: approved by you. `test_e4_*`
- **E5.** v0.8.0's records, given a later date. Now: only who made the release. After: also who approved the upload. `test_e5_*`
- **E6.** PR #349 before its merge. Now: `missing`. After: approved, "not merged yet". `test_e6_*`
## Must stay as it is
- **S1.** It only reads, stores nothing and tells the same story twice. The indented lines name no product. `test_s1_*`
- **S2.** The policy file we commit gives all three gates to a person. `test_s2_*`
- **S3.** The other promises of card #347. `python3 -m unittest tests.test_card_347` says `OK`, changed only as listed below.
## Outside it
Rules deciding a gate; a stored or signed record (#268); whether a build kept the approved tests (#360); past owners: today's policy judges old work, apart from N8.
## Decided by Ryan on 23 December
1. Your own pull requests are `missing`, and it says you merged your own.
2. Your approval is of the exact version. "Update branch" makes a new one, which needs your approval again. Nothing is carried over. A pull request from another repository leaves no record here of which version you saw, so it reads `not shown`.
3. A card counts as approved at once. "Card on main now" says `missing` until you merge.
4. Your approval of the upload to PyPI decides a release.
5. You add the policy file to the code owners file, once the build names it.
6. Only your Request changes, or refusing an upload, is "changed by a person".
7. One rule for all work. Of your 33 merges since 21 December, 22:19, 25 read approved; #348, #357 and your own 6 read `missing`. That means the records do not show approval under this policy, not that the work was unauthorised at the time.
8. Every change needs its own approval, before its merge. One in the same second is too late.
## For the engineer
**May change:** `tools/loop/story.py`, `tools/loop/gates.toml` (new), `tests/test_loop_story.py`, `tests/test_card_347.py` as listed below, `tests/test_card_362.py` (marks, and its `POLICY_FILE` line if the file lives elsewhere), `docs/explanation/who-decides.md` (new), its links in `docs/explanation/index.md` and `zensical.toml`, `.gitignore`, a changelog fragment, `.clerk/state/362/`. Anything else: stop and ask. Never `.github/`, the code owners file, a ruleset or `tools/loop_guard/`.
**Decide alone:** names, structure, where the policy file lives, the words after the fixed ones. **List in the pull request:** any behaviour this card does not mention, and the policy file's path, for Ryan's code owners line. Drop or loosen none of the 28 tests: some wrong builds are caught by one alone.
### The policy
- TOML: `owner = "<account>"`, then `[gates]` with `plan`, `merge` and `release`, each `"person"`. Its contract names no product. It is read through the platform from main, never from disk. Accounts are compared ignoring capitals. Its version is the newest commit on main that touched it.
- A gate that is absent, unknown or not exactly `"person"`, or an unknown setting: read as `person`, named on `Gate policy:` and (if it is one of the three) on that gate's `policy:`, with `not accepted`. All else goes on, exit 0. So no setting can loosen what protects the file.
- No file, a file or version that cannot be read or parsed, or no usable owner (not one string, empty, or one of the loop guard's `agent_authors`): there is no account to look for. `Gate policy: not read, treated as person`, each gate and field `not read` (`policy: not read, person`), a `Could not read:` line, exit not 0.
- **A change to it (N8):** a merged pull request whose files hold the policy file, under its new or old name, is judged by the owner and version at its merge's first parent; its `policy:` shows that version. If the file was not there, by the last version main held before; if it never held one, by the policy this change brings, as its merge left it. An open one changes nothing. Once main has no policy file, nothing is approved: all is `not read`, as above.
### The record, and the fixed words
- Card #347's labels stay. New: `Gate policy:` and `Approval to release:`. Each starts one line, always. Below each `Approval to …:` line, indented by two spaces, one line each: `policy:`, `decided by:`, `written by:`, `plan approved by:`, `version approved by:`, `changed by a person:`, `rests on:`, and no others.
- `Gate policy:` starts with seven characters of the policy's version and names the owner; each gate's `policy:` starts with seven of the version that judged it, then says `person`.
- An `Approval to …:` line starts `yes`, `missing`, `not read` or `not shown`. For `yes` or `not shown` it names the account, the item (`PR #348` or `v0.9.0`), the approval's UTC time, seven characters of the final commit, and `not merged yet` if so. `not shown` also says which it is: before N6's time, or no push record. `missing` names the item, if there is one, who merged it, with `not approval`, and `merged by its author` if so. If the owner's newest verdict was an approval, it also says `approved <7>` (`approved an earlier version` if no entry shows which), its time, `since dismissed` if so, and, if that was another commit, `<7> was not approved` of the final one.
- When the gate is `yes`: `decided by: person <account>`; `version approved by: <account>`; `rests on:` a link to the review or run. Otherwise the first two repeat the gate's word (`missing`, `not read`, `not shown`), and `rests on:` is `missing` when the gate is.
- `changed by a person:` is `no`, or `yes, <account>` and the time of the newest request (a refused upload has none), or `not shown` for a request from N6's time. These seven lines, `rests on:` apart, hold none of: GitHub, pull request, PR, PyPI, Actions.
- `written by:` is the account that opened the change or, for a release, its author, even when the gate is `not shown`. `plan approved by:` starts with the plan's approver, or the plan gate's word. With no change or release found, `changed by a person:` is `no` and the other fields but `policy:` and `plan approved by:` are `missing`.
### What counts
- **Plan and merge:** find the owner's newest approval or request for changes on the pull request, leaving out any not strictly before its merge. A dismissed review counts as what the timeline's `review_dismissed` event says it was. With no such event: a `Could not read:` line, exit not 0, `changed by a person: not read`, and the gate is `not read` only if that review is the newest. At equal times the later in the platform's list is newer. It must be an approval, not dismissed, and of the final commit.
- **Of the final commit:** the review's `commit_id` is the final commit **and** the branch held it when the owner approved: in the push log, `activity?ref=refs/heads/<branch>&per_page=100`, the newest entry strictly before the approval left it there. Every kind of entry that leaves a commit counts (a creation, a push, a forced one); a deletion is skipped. The platform rewrites `commit_id` when it moves an approval; the log it does not. So the version approved is `commit_id` if that is an older commit, else what the branch held. Dates in commits decide nothing. The log ignores `page`, so ask once.
- **No entry before the approval:** `missing` if the log has the final commit, since it came no earlier. Else, if it gave 100: `not read`, a `Could not read:` line, exit not 0. Else `not shown`, as for a branch in another repository.
- **Which one:** those merged into main, or open against it and named in the issue's timeline. Plan: the newest approved, else the newest merged, else the newest open. Merge: `yes` only if every merged one is approved; else it names the newest `not read`, else `missing`, else `not shown`. Open ones count, by the same rule, only when none is merged.
- **Changed:** any request for changes by the owner on that pull request before its merge, dismissed since or not.
- **Release:** the first release that holds the change. The owner approved environment `pypi` in a run of `release.yml` for that tag and commit (`actions/runs/<id>/approvals`). The time is the `queued` status of the deployment whose `log_url` holds that run's id (the recorded one has the repository's old name). No such status: `not read`, a `Could not read:` line, exit not 0. A `rejected` one by the owner counts as changed.
- **Card on main now:** main's card against the card at the approved pull request's final commit. `not approved` when no approval is `yes`.
### What this replaces in card #347
- N1 ("only your merge counts… not an approving review"), N2 and N7 (merges, now approvals), the merge times in E1 and the sample, decision 2 (now the newest approved version), S1's "never people or roles" (now `person` and `owner`), and `not approved`. Decision 3 is kept for `Release:` only.
- **Helpers in `tests/test_card_347.py`:** its `gh` answers `actions/runs` with `{"total_count": 0, "workflow_runs": []}`, and, for every pull request it holds, `commits/<sha>` and `activity` (one push of that pull request's final commit, at its committer date); `World` serves the committed policy file, first touched by its oldest commit; new `World.unapproved()` takes out the owner's approving reviews, from the timeline too; `unmerged()` calls it and drops only the card from `contents`; `merged_at()` moves every review to a minute before the merge and the commits' committer dates to an hour before. `not_approved` and `tests/fixtures/story/**` stay as they are.
- **Tests:** `test_n1_a_merge_by_another_account_is_not_approval` adds `unapproved()` to both worlds, same answers. `test_n2_a_card_changed_after_its_merge` and `test_n4_what_is_on_the_second_page_is_read` expect `FINAL[:7]` for `CARD_MERGE[:7]` on `Approval to build:`. `test_e1_*` expects `2026-12-22 19:51:44` and `FINAL[:7]` there. `test_e2_*` expects `2026-12-22 20:57:54` and `2654f15` on `Approval to merge:`. The other 15, and all that use `unmerged()`, keep every expected answer.
- `tests/test_loop_story.py` is the command's own: change what follows from this card, list each test changed and why, drop none.
### The page must be able to say, truthfully
- Who is accountable: the owner the policy names, a person, for all three gates, whoever wrote or merged the change. One owner is one named person, not a second reviewer (issue #362, item 5). On the owner's own work nobody else approved.
- "Missing" means the records do not show approval under this policy. It does not mean the work was unauthorised at the time.
- "Which version" rests on two times the platform stamps itself: when a commit reached the branch, and the approval. A review's own commit is not enough, because the platform changes it. The record is worked out each time and is only as trustworthy as the platform. Who can use the owner's account can approve. An administrator can go round a gate, and then it says `missing`.
- The change that first brings the policy file is judged by the policy it brings. So is one that deletes it and adds another under a new name, which is why Ryan's code owners line matters.
- "Written by" is an account, not proof of who typed it. Shown by: the reviewer runs the story for #347, #341 and #332 and finds no sentence on the page that they contradict.
