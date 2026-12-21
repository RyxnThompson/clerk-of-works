# Loop guard

Counts the review rounds on a pull request and flags a fix loop that is not converging. It sits beside Clerk, not inside it: Clerk judges the change, and this tracks the workflow. It only reads, sets labels and keeps one comment up to date. It never merges, approves, closes or edits code.

| File | What it is |
| --- | --- |
| `config.toml` | Round limit, label names, trusted accounts and exemption times. Only a person changes it. |
| `rules.py` | The rule: recorded blocks in, labels and one comment out. No network. |
| `guard.py`, `cli.py` | Read GitHub, ask the rule, write labels and the comment. |
| `loop-guard.yml` | Draft workflow. It does nothing until a person copies it to `.github/workflows/`. |

Try it on any pull request without writing anything:

```sh
python3 -m tools.loop_guard.cli --repository clerk-of-works-org/clerk-of-works --pull 303 --dry-run
```

## What it shows

| Label | When |
| --- | --- |
| `loop:round-N` | N reviews said `changes`. |
| `loop:not-converging` | The blocking count did not strictly fall, a third review said `changes`, or a `loop-review` block is missing or unreadable. |
| `loop:ready` | The newest review says `ready`, for the current head, and CI is green. |
| `loop:escalated` | A `loop-report` or `loop-review` block does not link to its brief, or there is no `loop-report`. Only a person removes this label. |

A malformed field that is not `verdict`, `blocking`, `round` or `brief`, or a `guard:` line that is not `installed from main`, gets a line in the comment and no label.

## What counts as a review

- Only text from `trusted_authors` counts.
- An empty review (a reply to a thread) and an approval without a block are not rounds.
- An unreadable review is corrected by editing it, by a new review of the same commit, or by a comment from the same account with the corrected block. A comment does not start a run, so it is read at the next one.

## Limits

- It judges one pull request at a time. A replacement pull request starts again at round one.
- A push or a finished CI run does not start it. If CI finishes after a `ready` review, or commits arrive after `loop:ready`, the label is out of date until the next review or edit, or until someone re-runs the check.
- It runs the guard from the commit the pull request is based on. A pull request opened before this folder existed fails the check until its base moves.
