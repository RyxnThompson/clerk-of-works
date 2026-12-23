# Card for #362: who decided each gate
**Outcome.** For plan, merge and release, an issue's story says who approved which exact version, and what shows it. A merge no longer counts as approval. A person decides every gate; rules decide none yet.
## Must never happen
- **N1.** A merge, a label, a comment or anyone else's review passes for your approval. `test_n1_*`
- **N2.** Your approval counts though it is of an older version, was dismissed, or was followed by your Request changes, even one since dismissed. `test_n2_*`
- **N3.** "Could not read" becomes "nobody approved". `test_n3_*`
- **N4.** The policy file gives a gate to anything but a person, or cannot be used and something still counts as approved. `test_n4_*`
- **N5.** A dismissed approval reads as your request for changes. `test_n5_*`
- **N6.** An approval by your account before 21 December, 22:19 UTC, when agents used it too, passes for yours. `test_n6_*`
- **N7.** An approval moved to a newer version passes for one of a version you saw. `test_n7_*`
## What it prints for #341, shortened
```text
Gate policy: 1a2b3c4, owner RyxnThompson
Approval to build: yes, RyxnThompson approved PR #348 at 2026-12-23 09:15:38, version 675112c, carried over to e7edceb
  decided by: person RyxnThompson
  written by: ryxn-agent
  version approved by: RyxnThompson, carried over from 675112c
  changed by a person: yes, RyxnThompson asked for changes at 2026-12-22 23:42:29
```
- **E1.** #347. Now: approved because you merged. After: you approved PR #349 at `cb2ce0f` and PR #358 at `5158921`. `test_e1_*`
- **E2.** #341. Now: approved because you merged. After: as above. `test_e2_*`
- **E3.** PR #353, your own, merged with no review, had it named its issue. Now: approved. After: `missing`, "merged by its author". `test_e3_*`
- **E4.** PR #358, had a merge queue merged it. Now: `missing`. After: approved by you. `test_e4_*`
- **E5.** v0.8.0's records, given a later date. Now: only who made the release. After: also who approved the upload. `test_e5_*`
- **E6.** PR #357 before its merge. Now: `missing`. After: approved, "not merged yet". `test_e6_*`
## Must stay as it is
- **S1.** It only reads, stores nothing and tells the same story twice. The indented lines name no product. `test_s1_*`
- **S2.** The policy file we commit gives all three gates to a person. `test_s2_*`
- **S3.** The other promises of card #347. `python3 -m unittest tests.test_card_347` says `OK`, changed only as listed below.
## Outside it
Rules deciding a gate; a stored or signed record (#268); whether a build kept the approved tests (#360); past owners: today's policy judges old work.
## Decisions for Ryan (the tests follow my advice)
1. **Your own pull requests.** You cannot approve them. (a) `missing`, and it says you merged your own. (b) Your merge counts as approval here. Advice: a.
2. **You approve, then press "Update branch".** It moves to a version you have not seen, as on #348 and #357. (a) `yes, carried over`, if only the platform's updates from main came after. A clash settled on its web page looks the same. (b) `missing` until you approve again. Advice: a.
3. **A card approved but not merged.** (a) Approved at once; "Card on main now" says `missing` until you merge. (b) Only once merged. Advice: a.
4. **What decides a release?** (a) Your approval of the upload to PyPI. (b) The release's named author, who may not have published it. Advice: a.
5. **Who may change the policy file?** (a) As today: any change to main needs your approval. (b) Also a line in the code owners file, which only you can add; it holds if you loosen (a). Advice: b.
6. **What counts as "changed by a person"?** (a) Only your Request changes, or refusing an upload. (b) Your comments and commits too, which need judging. Advice: a.
7. **Older work.** (a) One rule for all. Of your merges since 21 December, 22:19, the agents' 27 stay approved; your own 6 become `missing`. (b) Older merges still count. Advice: a.
8. **Two changes for one issue, or an approval after the merge.** (a) Each needs your approval before its merge, else `missing`. (b) One, at any time, is enough. Advice: a.
## For the engineer
**May change:** `tools/loop/story.py`, `tools/loop/gates.toml` (new), `tests/test_loop_story.py`, `tests/test_card_347.py` as listed below, `tests/test_card_362.py` (marks, and its `POLICY_FILE` line if the file lives elsewhere), `docs/explanation/who-decides.md` (new), its links in `docs/explanation/index.md` and `zensical.toml`, `.gitignore`, a changelog fragment, `.clerk/state/362/`. Anything else: stop and ask. Never `.github/`, the code owners file, a ruleset or `tools/loop_guard/`.
**Decide alone:** names, structure, where the policy file lives, the words after the fixed ones. **List in the pull request:** any behaviour this card does not mention.
### The policy
- TOML: `owner = "<account>"`, then `[gates]` with `plan`, `merge` and `release`, each `"person"`. Its contract names no product. It is read through the platform from main, never from disk. Accounts are compared ignoring capitals. Its version is the newest commit on main that touched it.
- A gate that is absent, unknown or not exactly `"person"`, or an unknown setting: read as `person`, named on `Gate policy:` and (if it is one of the three) on that gate's `policy:`, with `not accepted`. All else goes on, exit 0.
- No file, a file or version that cannot be read or parsed, or no usable owner (not one string, empty, or one of the loop guard's `agent_authors`): there is no account to look for. `Gate policy: not read, treated as person`, each gate and field `not read` (`policy: not read, person`), a `Could not read:` line, exit not 0.
### The record, and the fixed words
- Card #347's labels stay. New: `Gate policy:` and `Approval to release:`. Each starts one line, always. Below each `Approval to …:` line, indented by two spaces, one line each: `policy:`, `decided by:`, `written by:`, `plan approved by:`, `version approved by:`, `changed by a person:`, `rests on:`, and no others.
- `Gate policy:` starts with seven characters of the policy's version and names the owner; each gate's `policy:` starts with the same seven, then says `person`.
- An `Approval to …:` line starts `yes`, `missing`, `not read` or `not shown` (N6). For `yes` or `not shown` it names the account, the item (`PR #348` or `v0.9.0`), the approval's UTC time and seven characters of the commit approved, then `carried over to` the final one if that differs, and `not merged yet` if so. `missing` names the item, if there is one, and who merged it, with `not approval`, and `merged by its author` if so.
- When the gate is `yes`: `decided by: person <account>`; `version approved by: <account>`, with `carried over from` the commit approved, if so; `rests on:` a link to the review or run. Otherwise `decided by:` and `version approved by:` repeat the gate's word (`missing`, `not read`, `not shown`), and `rests on:` is `missing` when the gate is.
- `changed by a person:` is `no`, or `yes, <account>` and the time of the newest request; a refused upload has no recorded time. These seven lines, `rests on:` apart, hold none of: GitHub, pull request, PR, PyPI, Actions.
- `written by:` is the account that opened the change or, for a release, its author: names on commits are only typed. `plan approved by:` is the plan gate's answer. With no change or release found, `changed by a person:` is `no` and the other fields but `policy:` and `plan approved by:` are `missing`.
### What counts
- **Plan and merge:** find the owner's newest approval or request for changes on the pull request, leaving out any made after its merge. A dismissed review counts as what the timeline's `review_dismissed` event says it was; with no such event, `not read`. At equal times the later in the platform's list is newer. That review must be an approval, not dismissed, and recorded on the final commit.
- **Which one:** those merged into main, or open against it and named in the issue's timeline. Plan: the newest approved, else the newest. Merge: `yes` only if every merged one is approved; else it names the newest that is not. Open ones count only when none is merged.
- **Carried over:** commits on the pull request were made at or after the approval (committer date). It counts only if each is an update: the final commit, then its first parent, and so on back to one made before the approval, which is what the owner approved. An update has two parents, the second a commit on main, is committed by the platform's account (`web-flow`) and has a verified signature. Any other commit made since: `missing`.
- **Changed:** any request for changes by the owner on that pull request, dismissed since or not.
- **Release:** the first release that holds the change. The owner approved environment `pypi` in a run of `release.yml` for that tag and commit (`actions/runs/<id>/approvals`). The time is the `queued` status of the deployment whose `log_url` holds that run's id (the recorded one has the repository's old name). No such status: `not read`. A `rejected` one by the owner counts as changed.
- **Card on main now:** main's card against the card at the approved pull request's final commit, carried over or not. `not approved` when no approval is `yes`.
### What this replaces in card #347
- N1 ("only your merge counts… not an approving review"), N2 and N7 (merges, now approvals), the merge times in E1 and the sample, decision 2 (now the newest approved version), S1's "never people or roles" (now `person` and `owner`), and `not approved`. Decision 3 is kept for `Release:` only.
- **Helpers in `tests/test_card_347.py`:** its `gh` answers `actions/runs` with `{"total_count": 0, "workflow_runs": []}`, and `commits/<sha>` for every pull request it holds; `World` serves the committed policy file, first touched by its oldest commit; new `World.unapproved()` takes out the owner's approving reviews, from the timeline too; `unmerged()` calls it and drops only the card from `contents`; `merged_at()` moves every review's `submitted_at` to the merge's time and the pull request's commits' committer dates to an hour before. `not_approved` and `tests/fixtures/story/**` stay as they are.
- **Tests:** `test_n1_a_merge_by_another_account_is_not_approval` adds `unapproved()` to both worlds, same answers. `test_n2_a_card_changed_after_its_merge` and `test_n4_what_is_on_the_second_page_is_read` expect `FINAL[:7]` for `CARD_MERGE[:7]` on `Approval to build:`. `test_e1_*` expects `2026-12-22 19:51:44` and `FINAL[:7]` there. `test_e2_*` expects `2026-12-22 20:57:54` and `2654f15` on `Approval to merge:`. The other 15, and all that use `unmerged()`, keep every expected answer.
- `tests/test_loop_story.py` is the command's own: change what follows from this card, list each test changed and why, drop none.
### The page must be able to say, truthfully
- Who is accountable: the owner the policy names, a person, for all three gates, whoever wrote or merged the change.
- The record is worked out from the platform's records each time and is only as trustworthy as they are. Who can use the owner's account can approve. A commit's time is its maker's claim, so "carried over" also relies on the platform dismissing an approval when a push changes the content, which is a setting of the repository. An administrator can go round a gate, and then the record says `missing`.
- One owner is one named person, not a second reviewer (issue #362, item 5). On the owner's own work nobody else approved.
- "Written by" is an account, not proof of who typed it. "Carried over" is a version the owner did not see. Shown by: the reviewer runs the story for #347, #341 and #332 and finds no sentence on the page that they contradict.
