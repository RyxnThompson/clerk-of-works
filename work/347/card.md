# Card for #347: one command that tells an issue's story
**Outcome.** `python3 -m tools.loop.story 335` prints what happened to an issue, when, and by which account, from GitHub's own records. It shows what only you could have done, and what is missing or could not be read.
## Must never happen
- **N1.** It says you approved when you did not. Only your merge counts: not a label, field, comment, edited comment, the issue's text, an approving review, or another account's merge. Your account is a setting only a person changes. `test_n1_*`; the setting: for the build loop
- **N2.** A card changed after your merge passes for the one you approved. `test_n2_*`
- **N3.** A `ready` review of an older commit passes for one of the final commit, or one that asks for changes passes for `ready`. `test_n3_*`
- **N4.** A read that failed, was refused or was cut short passes for "nothing there", or part of a list for all of it. `test_n4_*`
- **N5.** A title, name or comment passes for the story's own lines. `test_n5_*`
- **N6.** A merged card passes for a built change, or a pull request that only names the issue, or calls itself its card, passes for it. A card is known by its file. `test_n6_*`
- **N7.** Your account's merge or release before 21 December, 22:19 UTC, when agents used it too, passes for yours. `test_n7_*`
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
- **E1.** Now: records read by hand. After: the above, with links and every review and comment. `test_e1_*`
- **E2.** #342, built without a card. After: `Approval to build: missing`, and your merge of #345. It adds that missing means no record, not bad work. `test_e2_*`; the added words: wording
- **E3.** After a release: the first one that holds the change, and who published it. `test_e3_*`
## Must stay true
- **S1.** It only reads, stores nothing, and tells the same story twice. It names accounts, never people or roles. `test_s1_*`; names: wording
## Fixed words, which the tests read
- The first line starts with `#335`. Each of the six labels above starts one line, always. If a read fails: a line that starts `Could not read:`, and an exit code that is not 0. Otherwise neither.
- After a label: `yes`, `missing`, `not read`, or `not shown` (N7; on `Release`, later in the line). For the card on main: `as approved`, `changed`, or `not approved` when no merge shown to be yours put it there.
- An event starts with its UTC time, and names the account and the first seven characters of a commit: `opened`, `merged`, `says ready` (only from `verdict:` in the review's one `loop-review` block), `older commit`, `edited`.
## Outside it, and what it needs
Setting labels, judging work, who asked (always `missing` for now), and what an edit changed. Needs `gh` to read the repository. Waits for nothing.
## Decisions for Ryan
1. **What joins a change to its issue?** Only the pull request's words: a line that starts `Closes`, `Fixes` or `Resolves #342`. The agent account can edit them later.
   - (a) Accept them. An edit could point your real merge at the wrong issue.
   - (b) Also need the issue's timeline to show it was named before your merge. That stops most late edits, not all.
   - (c) Accept none: always `missing`. Advice: b, as tested.
2. **You merge a second version of a card.** (a) The newest is approved. (b) The first stays approved, and yours shows as `changed`. Advice: a. For the build loop.
3. **The agent account publishes a release.** (a) Say `yes` and name the account. (b) Say `missing`, though the change is out. Advice: a, as tested.
