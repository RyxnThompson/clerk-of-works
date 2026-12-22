# Card for #347: one command that tells an issue's story
**Outcome.** `python3 -m tools.loop.story 335` prints what happened to an issue, when, and by which account, from GitHub's own records. It shows what only you could have done, and what is missing or could not be read.
## Must never happen
- **N1.** It says you approved when you did not. Only your merge counts: not a label, field, comment, edited comment, the issue's text, an approving review, or another account's merge. `test_n1_*`
- **N2.** A card changed after your merge passes for the one you approved. `test_n2_*`
- **N3.** A `ready` review of an older commit passes for one of the final commit. `test_n3_*`
- **N4.** A record it could not read passes for one that does not exist, or part of a list for all of it. `test_n4_*`
- **N5.** A title, name or comment passes for the story's own lines. `test_n5_*`
- **N6.** A merged card passes for a built change, or a pull request that only names the issue passes for its card or change. `test_n6_*`
- **N7.** Your account's merge or release from before 21 December, 22:19 UTC, when agents used it too, passes for yours. `test_n7_*`
## What it prints: #335 at 20:05 on 22 December, shortened
```text
#335 feat: report protected files, hooks and the hooks setting…
Asked for by: missing
Approval to build: yes, RyxnThompson merged PR #338 at 2026-12-22 19:52:09 as 54fd487
Card on main now: as approved
Approval to merge: missing
Release: missing
Edits to its text: not read
2026-12-22 19:01:21 ryxn-agent reviewed PR #338, says ready, names 0257c61, an older commit
2026-12-22 19:52:09 RyxnThompson merged PR #338 as 54fd487
```
- **E1.** Now: records read by hand, one by one. After: the above, with links and every review and comment. `test_e1_*`
- **E2.** #342, built without a card. After: `Approval to build: missing`, and your merge of #345. It adds that missing means no record, not bad work. `test_e2_*`; the added words: wording
- **E3.** After a release: the first one that holds the change, and who published it. `test_e3_*`
## Must stay true
- **S1.** It only reads, stores nothing, and tells the same story twice. It names accounts, never people or roles. `test_s1_*`; names: wording
## Fixed words, which the tests read
The first line starts with `#335`. Each of the six labels above starts one line, once, even when a read fails. After a label: `yes`, `missing`, `not read`, `as approved`, `changed`, or `not shown` (N7; on `Release`, later in the line). An event starts with its UTC time, and names the account and the first seven characters of a commit. Its words: `opened`, `merged`, `says ready`, `older commit`, `edited`. If any read fails: a line that starts `Could not read:`, and an exit code that is not 0. Otherwise neither.
## Outside it, and what it waits for
Setting labels, starting or judging work, who asked (always `missing` for now), and what an edit changed. Possible only if `gh` can read the repository. Waits for nothing.
## Decisions for Ryan
1. **What joins a change to its issue?** Only the pull request's own words, `Closes #342`, which the agent account can edit later. (a) Accept and print them: an edited one could point your real merge at the wrong issue. (b) Do not: `Approval to merge` is always `missing`. Advice: a.
2. **You merge a second version of a card.** (a) Your newest merge is the approval. (b) The first stays, and the card shows as `changed`. Advice: a. For the build loop.
3. **The agent account publishes a release.** (a) Say `yes` and name the account. (b) Say `missing`, though the change is out. Advice: a.
