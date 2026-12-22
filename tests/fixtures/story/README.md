# Two recorded stories

GitHub's own REST answers, read on 22 December 2026, for `tests/test_card_347.py`.

- `335.json`: issue #335 and pull request #338, as they stood at 20:05 UTC.
- `342.json`: issue #342 and pull request #345, as they stood at 21:05 UTC.
- `repository.json`: the newest 130 commits on `main`, the releases and the tags. #335's story starts at its own merge, one commit down.

**Cut:**

- API links, avatars, node ids, email addresses, reactions and patches
- all but the login, id and type of an account, and all but the name of a label
- the repositories of a pull request's two branches, and which app made a record
- lock reasons, archive fields, sub-issue and dependency summaries
- a commit's tree, signature check and counts, and all but the first line of a commit on `main`
- the text of other issues in a timeline, and all release notes

**Changed:** records newer than the times above are left out, and comment counts match. #335's `updated_at` is set to 20:01, when its text was last edited before 20:05, because later comments had moved it. The issues' and pull requests' texts and labels are as read later that evening, and so are the comment counts and `updated_at` of the other issues in a timeline.

No release holds either change. Released cases are invented in the tests, and so is every forgery.
