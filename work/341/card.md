# Card for #341: `ready` covers the main it will merge into
**Outcome.** `loop:ready` means: this commit, holding main's newest commit, passed its checks and was reviewed. When main moves, the label goes and one comment says why.
## Must never happen
- **N1.** The label is given or stays when the commit lacks main's newest commit: main moved during or after the review, twice, or was replaced; clash or not; whatever the platform's settings.\
  `test_n1_*`
- **N2.** An unreadable main or comparison passes for up to date, or a merge not worked out yet for "no clash".\
  `test_n2_*`
- **N3.** A review is believed when it names main's newest commit but its own commit lacks it.\
  `test_n3_*`
- **N4.** A review that names an older main, or none, gives the label, or main moved back keeps it (decision 1).\
  `test_n4_*`
- **N5.** A moved main alone marks the loop as stuck, is said twice, or is said when nothing shows it.\
  `test_n5_*`, `test_n2_*`, `test_n4_*`
- **N6.** Bringing main in hides a stuck loop: it buys a third fix round, clears a stuck mark, or excuses a count that did not fall between two `changes` reviews.\
  `test_n6_*`: passes today
- **N7.** The rule or its comment names a product.\
  `test_n7_*`; the rule: wording
## Now, and after
- **E1.** PR #343, 22 December: main moved at 20:58, ready at 21:14. Now: labelled. After: a comment instead.\
  `test_e1_*`
- **E2.** Main moves, nobody pushes. Now: the label stays. After: one run takes it off every open pull request.\
  `test_e2_*` for one; all: for the build loop
- **E3.** Then the loop catches up unasked: main is brought in, a new review says ready, the label returns and the comment clears. However often this happens, it uses no fix round.\
  `test_e3_*`; "unasked": for the build loop
- **E4.** After ready, main is brought in and a review finds a fault. Now: stuck for good. After: an ordinary fix round.\
  `test_e4_*`
- **E5.** Merging a pull request behind main is refused. Reported for PR #343, unrecorded.\
  by hand
## Must stay as it is
- **S1.** A push or a failed check takes the label off. The guard only reads, sets labels and keeps one comment. Its older tests keep every assertion.\
  `test_s1_*`; the last: for the build loop
- **S2.** One that was not ready hears nothing when main moves.\
  `test_s2_*`
## Possible only if, and waits for
- E2 on every pull request needs a workflow file that you commit; until then, the label goes at each one's next event.
- The standing files, with #332: bring main in before the first review; name the main reviewed; after `ready`, stay until you merge or close, and catch up when main moves (today: finished, push nothing); a moved main is no finding. Until then you ask, and it counts as one.
- Fixed words: `main-reviewed:` in the review, "main has moved"; "clashes: yes", "no" or "unknown".
## Decided by Ryan, 22 December (his review of PR #348, 23:42)
1. **The review names its main.** It is checked against the commit, never believed alone. This is how main moved back is caught.
2. **Bringing main in uses up no fix round.** The review says ready, naming its older main, and the label waits. So you may see ready before you can merge. The limit stays two (N6).
3. **Every loop catches up by itself when main moves.** You type nothing. Each of your merges costs every other open loop a round, about 44 minutes (PR #336). Only your merges cause these rounds. If a session has died, the label stays off and the comment shows why.
4. **Main moves during a review: finish it, then review again.** Its findings count. Just before you merge, the platform refuses (E5).
5. **Bringing main in clashes: the engineer settles it,** and asks you if behaviours conflict. It is reviewed as new code. The comment says whether it clashes, not in which files.
6. **Main changed something unrelated: the smallest review.** Main's changes, where they meet, whether the merge is exactly what a clean one gives, any line that differs, every test run.
