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
| `loop:not-converging` | The blocking count did not strictly fall, a third review said `changes` (this stays even if a later one says `ready`), or a `loop-review` block is missing or unreadable. |
| `loop:ready` | The newest review says `ready`, was not dismissed, names the current head in `head-reviewed`, and CI is green. |
| `loop:escalated` | A `loop-report` or `loop-review` block does not link to its brief, or an agent's pull request has no `loop-report`. Only a person removes this label. |

A malformed field that is not `verdict`, `blocking`, `round` or `brief`, or a `guard:` line that is not `installed from main`, gets a line in the comment and no label.

A pull request with no loop block is left alone, unless an account in `agent_authors` opened it. A brief is a comment whose first line starts with its id in bold: `` **Brief `brief-264-engineer-r0`** `` or `**brief-264-r1**`.

## What counts as a review

- Only text from `trusted_authors` counts.
- An empty review (a reply to a thread) and an approval without a block are not rounds.
- A comment with a `loop-review` block counts as a review of the commit its `head-reviewed` names. A comment does not start a run, so it is read at the next one.
- An unreadable review is corrected by editing it, or by a newer block for the same commit.
- On a pull request in the loop, a person's ordinary review with text and no block counts as unreadable. Sessions and people share accounts, so the guard cannot tell them apart.
- Every `changes` review counts as a round, even two of the same commit.

## Limits

- It judges one pull request at a time. A replacement pull request starts again at round one.
- A push or a finished CI run does not start it. If CI finishes after a `ready` review, or commits arrive after `loop:ready`, the label is out of date until the next review or edit, or until someone re-runs the check.
- `loop:ready` speaks only for the review and CI. A pull request can carry it and `loop:escalated` together.
- A `loop-report` in a comment is newer than the one in the description, even if the description was edited later. Correct the comment.
- It runs the guard from the commit the pull request is based on. A pull request opened before this folder existed fails the check until its base moves.
- GitHub takes the workflow file itself from the pull request, so a branch in this repository can change it for its own run. The code owner's review of `.github/` is what protects it.
