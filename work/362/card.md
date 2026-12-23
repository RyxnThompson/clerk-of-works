# Card for #362: who decided each gate
**Outcome.** For plan, merge and release, an issue's story says who approved which exact version, and what shows it. A merge no longer counts as approval. A person decides every gate; rules decide none yet.
## Must never happen
- **N1.** A merge, a label, a comment or anyone else's review passes for your approval. `test_n1_*`
- **N2.** Your approval of an older version passes for the final one, or one you followed with Request changes still counts. `test_n2_*`
- **N3.** "Could not read" becomes "nobody approved". `test_n3_*`
- **N4.** The policy file gives a gate to anything but a person, or cannot be used and something still counts as approved. `test_n4_*`
- **N5.** A dismissed approval reads as your request for changes. `test_n5_*`
- **N6.** An approval by your account before 21 December, 22:19 UTC, when agents used it too, passes for yours. `test_n6_*`
- **N7.** An approval that the platform moved to a newer version passes for one of a version you saw. `test_n7_*`
## What it prints for #341, shortened
```text
Gate policy: 1a2b3c4, owner RyxnThompson
Approval to build: yes, RyxnThompson approved PR #348 at 2026-12-23 09:15:38, version e7edceb, carried over
  decided by: person RyxnThompson
  written by: ryxn-agent
  version approved by: RyxnThompson, carried over from 675112c
  changed by a person: yes, RyxnThompson asked for changes at 2026-12-22 23:42:29
```
- **E1.** #347. Now: approved because you merged. After: you approved PR #349 at `cb2ce0f` and PR #358 at `5158921`. `test_e1_*`
- **E2.** #341. Now: your request for changes is only an event. After: as above. `test_e2_*`
- **E3.** PR #353, your own, merged with no review, had it named its issue. Now: approved. After: `missing`, "merged by its author". `test_e3_*`
- **E4.** PR #358, had a merge queue merged it. Now: `missing`. After: approved by you. `test_e4_*`
- **E5.** v0.8.0's records, given a later date. Now: only who made the release. After: also who approved the upload. `test_e5_*`
- **E6.** PR #357 before its merge. Now: `missing`. After: approved, "not merged yet". `test_e6_*`
## Must stay as it is
- **S1.** It only reads, stores nothing and tells the same story twice. The record's words name no product. `test_s1_*`
- **S2.** The policy file we commit gives all three gates to a person. `test_s2_*`
- **S3.** The other promises of card #347. `python3 -m unittest tests.test_card_347` says `OK`, changed only as listed below.
## Outside it
Rules deciding a gate; a stored or signed record (#268); whether a build kept the approved tests (#360); past owners: today's policy is applied to old work.
## Decisions for Ryan (the tests follow my advice)
1. **Your own pull requests.** You cannot approve them. (a) `missing`, and it says you wrote and merged it. (b) Your merge counts, so a merge is sometimes an approval. Advice: a.
2. **You approve, then press "Update branch".** The approval moves to a version you have not seen, as on #348 and #357. (a) `yes, carried over`, only if the platform itself made that update. A clash you settle on its web page looks the same. (b) `missing` until you approve again. Advice: a.
3. **A card approved but not merged.** (a) Approved at once; "Card on main now" says `missing`, and building waits for that. (b) Only once merged. Advice: a.
4. **What decides a release?** (a) Your approval of the upload to PyPI. (b) The release's named author, who may not have published it. Advice: a. `Release:` still says it is out, and by whom.
5. **Who may change the policy file?** (a) As today: any change to main needs your approval. (b) Also name it in the code owners file, which only you can do, so this survives if you loosen (a). Advice: b.
6. **What counts as "changed by a person"?** (a) Only your Request changes, or refusing an upload. (b) Your comments and commits too, which need interpreting. Advice: a.
7. **Older work.** (a) One rule for all. Of your merges since 21 December, 22:19, all 27 of the agents' stay approved; your own 6 become `missing`. (b) Older merges still count. Advice: a.
## For the engineer
**May change:** `tools/loop/story.py`, `tools/loop/gates.toml` (new), `tests/test_loop_story.py`, `tests/test_card_347.py` as listed below, `tests/test_card_362.py` (marks, and its `POLICY_FILE` line if the file lives elsewhere), `docs/explanation/who-decides.md` (new), its links in `docs/explanation/index.md` and `zensical.toml`, `.gitignore`, a changelog fragment, `.clerk/state/362/`. Anything else: stop and ask. Never `.github/`, the code owners file, a ruleset or `tools/loop_guard/`.
**Decide alone:** names, structure, where the policy file lives, the words after the fixed ones. **List in the pull request:** any behaviour this card does not mention.
### The policy
- TOML: `owner = "<account>"`, then `[gates]` with `plan`, `merge` and `release`, each `"person"`. Its contract names no product. It is read through the platform from main, never from disk. Its version is the newest commit on main that touched it.
- A gate that is absent, unknown or not exactly `"person"`, or an unknown setting: read as `person`, named on `Gate policy:` and (if it is one of the three) on that gate's `policy:`, with `not accepted`. All else goes on, exit 0.
- No file, a file that cannot be read or parsed, or no usable owner (not one string, or one of the loop guard's `agent_authors`): there is no account to look for. `Gate policy: not read, treated as person`, each gate and field `not read` (`policy: not read, person`), a `Could not read:` line, exit not 0.
### The record, and the fixed words
- Card #347's labels stay. New: `Gate policy:` and `Approval to release:`. Each starts one line, always. Below each `Approval to …:` line, indented by two spaces, one line each: `policy:`, `decided by:`, `written by:`, `plan approved by:`, `version approved by:`, `changed by a person:`, `rests on:`, and no others.
- `Gate policy:` starts with seven characters of the policy's version and names the owner; each gate's `policy:` starts with the same seven, then says `person`.
- An `Approval to …:` line starts `yes`, `missing`, `not read` or `not shown` (N6). For `yes` or `not shown` it names the account, the item, the approval's UTC time and seven characters of the exact commit. Where they hold: `carried over`, `not merged yet`, `merged by its author`, `not approval` (beside every merge it names). `missing` names the item, if there is one.
- `decided by:` is `person <account>`. `changed by a person:` is `yes, <account>…<time>` or `no`. `rests on:` is a link to the review or run. Every other field starts with an account. Nothing recorded: `missing`; unread: `not read`; before N6's time: `not shown`.
- `written by:` is the account that opened the change or, for a release, its author: names on commits are only typed. `plan approved by:` is the plan gate's answer. With no change or release found, `changed by a person:` is `no` and the other fields but `policy:` and `plan approved by:` are `missing`.
### What counts
- **Plan and merge:** the newest approve-or-request review by the policy's owner must be an approval, live, and recorded on the pull request's final commit. Changes: merged into main, or open against it and named in the issue's timeline. The newest approved one is told, else the newest.
- **Carried over:** the final commit was made at or after the approval. It counts only if that commit has two parents, the platform's account (`web-flow`) committed it and its signature is verified; the first parent is what the owner saw. Otherwise `missing`.
- **Changed:** any Request changes by the owner on that pull request, before or after. For a dismissed review, only the timeline's `review_dismissed` event says what it was.
- **Release:** the first release that holds the change. The owner approved environment `pypi` in a run of `release.yml` for that tag and commit (`actions/runs/<id>/approvals`). The time is the `queued` status of the deployment whose `log_url` names that run. A `rejected` approval counts as changed.
- **Card on main now:** main's card against the card at the approved commit. `not approved` when no approval is `yes`.
### What this replaces in card #347
- N1 ("only your merge counts… not an approving review"), N2 and N7 (merges, now approvals), the merge times in E1 and the sample, decision 2 (now the newest approved version), S1's "never people or roles" (now `person` and `owner`), and `not approved`. Decision 3 is kept for `Release:` only.
- **Helpers in `tests/test_card_347.py`:** its `gh` answers `actions/runs` with an empty list, and `commits/<sha>` for every pull request it holds; `World` serves the committed policy file, first touched by its oldest commit; new `World.unapproved()` takes out the owner's approving reviews; `unmerged()` calls it and drops only the card from `contents`; `merged_at()` moves the reviews to the merge's time and the commits to an hour before. `not_approved` and `tests/fixtures/story/**` stay as they are.
- **Tests:** `test_n1_a_merge_by_another_account_is_not_approval` adds `unapproved()` to both worlds, same answers. `test_n2_a_card_changed_after_its_merge` and `test_n4_what_is_on_the_second_page_is_read` expect `FINAL[:7]` for `CARD_MERGE[:7]` on `Approval to build:`. `test_e1_*` expects `2026-12-22 19:51:44` and `FINAL[:7]` there. `test_e2_*` expects `2026-12-22 20:57:54` and `2654f15` on `Approval to merge:`. The other 15, and all that use `unmerged()`, keep every expected answer.
- `tests/test_loop_story.py` is the command's own: change what follows from this card, list each test changed and why, drop none.
### The page must be able to say, truthfully
- Who is accountable: the owner the policy names, a person, for all three gates, whoever wrote or merged the change.
- The record is worked out from the platform's records each time and is only as trustworthy as they are. Who can use the owner's account can approve. A commit's time is its maker's claim unless the platform made it. An administrator can go round a gate, and then the record says `missing`.
- One owner is one named person, not a second reviewer (issue #362, item 5). On the owner's own work nobody else approved.
- "Written by" is an account, not proof of who typed it. "Carried over" is a version the owner did not see. Shown by: the reviewer runs the story for #347, #341 and #332 and finds no sentence on the page that they contradict.
