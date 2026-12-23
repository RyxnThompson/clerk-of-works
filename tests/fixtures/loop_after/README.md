# Four pull requests after `ready`

GitHub's own REST answers, read on 23 December 2026 at about 00:45 UTC, for `tests/test_card_332.py`. All times are UTC.

- `338.json`, `343.json`, `349.json` and `352.json`: the pull request, its reviews, commits and comments, and the comments on its issue (#335, #339, #347, #335).
- `main.json`: the newest commits on `main`, back to `34bc5fa`, and 14 of GitHub's own comparisons. One test checks that the stand-in for `gh` compares commits as GitHub did.

**Cut:**

- API links, avatars, node ids, email addresses, reactions, labels, counts and who may do what
- all but the login, id and type of an account
- all but the first line of a comment, of a commit's message, and of the text of a pull request or a review by the agent account, and their `loop-report` or `loop-review` block. Ryan's reviews are whole.
- a comparison's commits and files, and a commit's tree, author and signature

**Changed in these files:** nothing.

**Rebuilt by the test, because GitHub gives only today's state, with all four merged.** For a time such as 21:14:30 the test:

- leaves out every review, comment and commit that is newer. A commit's own time stands in for the time it was pushed, which GitHub does not give here.
- makes the newest commit left the pull request's head, and the pull request open until its merge.
- sets the pull request's `base.sha` to the main it last contained. GitHub leaves that field behind when main moves: PR #348 showed `8ae2367` while main was `10df5b6`.
- puts a review back on the head of that time if its commit did not exist yet. Ryan approved PR #349 at 23:39:13, and GitHub now shows that approval on a commit made at 23:39:26.

**Not as it was then:** titles, the pull requests' own text and block, and comments that were edited since are as read on 23 December.

**Reconstructed:** PR #352's first review said `ready` at 22:54:48 and was edited to `changes` before 22:55:27, when the loop guard changed its labels. GitHub's REST answers keep neither the old text nor the time of the edit. `test_e3_*` puts `verdict: ready` and `blocking: 0` back; the rest of that review stays as edited.

Every forgery is made in the test that uses it. Strangers, their accounts and commits such as `aaaa…` are invented.
