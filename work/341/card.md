# Card for #341: `ready` covers the main it will merge into
**Outcome.** `loop:ready` means: this commit, holding main's newest commit, passed its checks and was reviewed. When main moves, the label goes and one comment says why.
## Must never happen
- **N1.** The label is given or stays when the commit lacks main's newest commit: main moved during the review, after it, twice, or was replaced; clash or not; whatever the platform's settings.\
  `test_n1_*`
- **N2.** Main could not be read, and that passes for up to date; or a merge not worked out yet passes for "no clash".\
  `test_n2_*`
- **N3.** A review is believed when it names main's newest commit but its own commit lacks it.\
  `test_n3_*`
- **N4.** A review that names an older main, or none, gives the label. So main moved back takes it off too (decision 1).\
  `test_n4_*`
- **N5.** A moved main alone marks the loop as stuck, or is said twice.\
  `test_n5_*`
- **N6.** Bringing main in hides a stuck loop: it buys a third fix round, or excuses a blocking count that did not fall between two `changes` reviews.\
  `test_n6_*`: passes today
- **N7.** The rule or its comment names a product.\
  `test_n7_*` for the comment; the rule: wording
## Now, and after
- **E1.** PR #343, 22 December: main moved at 20:58; the review said ready at 21:14. Now: it got the label. After: no label, and a comment.\
  `test_e1_*`
- **E2.** Main moves and nobody pushes. Now: the label stays. After: one run takes it off every open pull request.\
  `test_e2_*` for one; every one: for the build loop
- **E3.** Main is brought in and a new review says ready. The label comes back; the comment clears.\
  `test_e3_*`
- **E4.** After ready, main is brought in and a review finds a fault. Now: stuck, for good. After: an ordinary fix round.\
  `test_e4_*`
- **E5.** You merge a pull request behind main: refused. The setting is on; not tried yet.\
  by hand, by you
## Must stay as it is
- **S1.** A push or a failed check takes the label off. The guard only reads, sets labels and keeps one comment.\
  `test_s1_*`
- **S2.** A pull request that was not ready hears nothing when main moves.\
  `test_s2_*`
## Possible only if, and waits for
- E2 for every pull request: only if you commit a workflow file that starts the guard when main moves. Until then, the label goes at its next event.
- The standing files, after #328 and #332, must say: bring main in before the first review; name the main reviewed; a moved main is never a finding.
- Fixed words, for the tests: `main-reviewed:` in the review's block; "main has moved"; "clashes: yes", "no" or "unknown".
## Decisions for Ryan
1. **Does the review name its main?** Yes: one more line, checked against the commit; catches main moved back. No: the commit shows which main it holds; N4 goes. Advice: yes, as #341 says.
2. **Does bringing main in use up a fix round?** Yes: your merges can stop a sound pull request. No: the review says ready, the label waits, E4 applies; the limit stays two. Advice: no. You chose this for this planning loop only.
3. **What stops it going round, and who tells finished sessions?** Each such round needs a merge, which only you do. (a) All restart at each merge: no work for you, 44 minutes each (PR #336). (b) You ask the one you want next, by Request changes; the others wait, unlabelled. Advice: b.
4. **Main moves during a review.** Finish it, then review again: its findings count. Or stop it: quicker, findings lost. Advice: finish. Just before you merge: it is refused.
5. **Bringing main in clashes.** The engineer settles it, or you; either way it is reviewed as new code. Advice: the engineer, asking you when two behaviours conflict. The comment says whether, not which files, though #341 asks "what".
6. **Main changed something unrelated.** #341 still wants a review. Full: read everything again. Smallest: read what main changed, say where they meet, check the merge added nothing else, run every test. Advice: smallest.
