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
- **E3.** Main is brought in, a new review says ready: the label returns, the comment clears.\
  `test_e3_*`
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
- The standing files, after #328 and #332: bring main in before the first review; name the main reviewed; after `ready`, check main; a moved main is no finding. Until then it counts as one.
- Fixed words: `main-reviewed:` in the review, "main has moved"; "clashes: yes", "no" or "unknown".
## Decisions for Ryan
1. **Does the review name its main?** Yes: one more line, checked against the commit; catches main moved back. No: the commit shows its main; N4 goes. Advice: yes.
2. **Does bringing main in use up a fix round?** (a) Yes: your merges can stop a sound pull request. (b) No: the review says ready, naming its older main; the label waits. You see ready before you can merge. (c) No: the review says `changes`, and an agent claims only main moved. You chose "no" for this loop; its reviews say `changes`. Advice: b; the limit stays two.
3. **What stops it going round, and who tells finished sessions?** Each round needs a merge, which is yours. (a) All restart at each merge: no work for you, 44 minutes each (PR #336). (b) You ask the next one, by Request changes; the others wait. Advice: b.
4. **Main moves during a review.** Finish, then review again; or stop: quicker, findings lost. Advice: finish. Just before you merge: refused (E5).
5. **Bringing main in clashes.** The engineer settles it, or you; it is reviewed as new code. Advice: the engineer, asking you if behaviours conflict. The comment won't name the files (#341 asks).
6. **Main changed something unrelated.** #341 still wants review. Full: everything. Smallest: main's changes, where they meet, whether the merge is exactly what a clean one gives, any line that differs, every test run. Advice: smallest.
