# Records of who approved what

GitHub's own REST answers, read on 23 December 2026 at 11:05 UTC, for `tests/test_card_362.py`. The push logs were read at 14:17. All times are UTC.

- `pr-357.json`: a card Ryan approved at 09:05:18. "Update branch" then made a new final commit at 09:05:34, and the approval moved to it.
- `pr-348.json`: a card with a Request changes from Ryan, then an approval moved the same way.
- `pr-349.json`: a card approved, updated, then approved again at its final commit.
- `pr-358.json`: a build approved at its final commit.
- `pr-361.json`: an approval dismissed by a push, then a live one.
- `pr-353.json`: Ryan's own change, merged with no review.
- `activity/<branch>` in each `pr-*.json`: the platform's log of every push to that pull request's branch, newest first.
- `issue-*.json`: the issues those belong to (#332, #341, #347, #359, #280).
- `release-v0.8.0.json`: the release, its workflow run and that run's approvals, and its deployment with its statuses.
- `repository.json`: the commits on `main` back to 20 December 12:09, the tags, the three cards as each commit on `main` left them (`contents`), and as each approved commit held them (`at`).

**Cut:**

- API links, avatars, node ids, email addresses, reactions, patches, and who may do what
- all but the login, id and type of an account, and all but the name of a label
- all but the first line of a commit's message, of a pull request's or an issue's text, and of a comment or review by an account other than Ryan's, and their last `loop-report` or `loop-review` block
- a commit's tree, files and counts, and all but whether its signature is verified and why
- `referenced` events, and mentions by pull requests that are not recorded here (#351 and #352 among them)
- the text of the other issues in a timeline, all release notes, and every release but v0.8.0

**Changed:** nothing. Every forgery is made in the test that uses it.

**Not as it was then:** GitHub gives only today's state. The approvals of #357 and #348, and the first of #349, show the commit they were moved to, not the one Ryan saw. The push logs do show it: they say when each commit reached the branch. A dismissed review shows only `DISMISSED`; the timeline's `review_dismissed` event says what it was. PR #353 names its issues in its title only, and no issue's timeline shows it, so the test adds both.
