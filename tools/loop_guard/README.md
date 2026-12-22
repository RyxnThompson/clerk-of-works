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
| `loop:not-converging` | The blocking count of any round did not strictly fall, or a third review said `changes`: both stay, even if a later review says `ready`. Also when a `loop-review` block is missing or unreadable. |
| `loop:ready` | The newest review says `ready`, is a GitHub review of the current head and not a comment, was not dismissed, and names that head in `head-reviewed`. Every check in `required_checks` passed, and none failed or is unfinished. |
| `loop:escalated` | A `loop-report` or `loop-review` block does not link to its brief, or an agent's pull request has no `loop-report`. Only a person removes this label. |

A malformed field that is not `verdict`, `blocking`, `round` or `brief`, or a `guard:` line that is not `installed from main <commit>`, gets a line in the comment and no label.

Pull requests opened from 23 December 2026 (UTC) also get notes on models. These never set a label or block anything, because a different model is required only for risky changes and the guard cannot tell which those are. There is a note when:

- the newest `loop-report` and `loop-review` name the same model
- `model-start` and `model` in one block differ, so the model changed part-way
- either field is missing or unreadable. It must be an id such as `claude-opus-5-6` or a name such as `Claude Opus 5.6`, which count as the same, and nothing else. An id may end in a date (`-20250805`) and may have `[1m]` after it; both are ignored when models are compared.

A pull request with no loop block is left alone, unless an account in `agent_authors` opened it. A brief is a comment whose first line starts with its id in bold: `` **Brief `brief-264-engineer-r0`** `` or `**brief-264-r1**`. The number must be the block's `issue:`.

## What counts as a review

- Only text from `trusted_authors` counts.
- An empty review (a reply to a thread) and an approval without a block are not rounds.
- A comment with a `loop-review` block counts as a review of the commit its `head-reviewed` names. It never gives `loop:ready`, because GitHub records no commit for a comment. A comment does not start a run, so it is read at the next one.
- An unreadable review is corrected by editing it, or by a newer block for the same commit.
- On a pull request in the loop, a person's ordinary review with text and no block counts as unreadable. Sessions and people share accounts, so the guard cannot tell them apart.
- Every `changes` review counts as a round, even two of the same commit.
- A block inside an HTML comment (`<!-- -->`) is ignored, because a reader cannot see it.

## Limits

- **It cannot tell who reviewed.** While engineer and reviewer share the `ryxn-agent` account, an engineer's session can post a review that counts.
- **The model is the session's own claim.** The guard only compares what the blocks say.
- **An edited review leaves no trace.** The guard reads the text as it is now. Changing `changes` to `ready` removes the round.
- **`loop:ready` is advice. Never make it a condition for merging.**
- A label a person removes comes back at the next run while the reviews still show the problem.
- It judges one pull request at a time. A replacement pull request starts again at round one.
- A finished CI run does not start it. If CI finishes after a `ready` review, `loop:ready` waits for the next review, edit or push, or until someone re-runs the check.
- `loop:ready` speaks only for the review and CI. A pull request can carry it and `loop:escalated` together.
- A `loop-report` in a comment is newer than the one in the description, even if the description was edited later. Correct the comment.
- GitHub takes the workflow file itself from the pull request, so a branch in this repository can change it for its own run. The code owner's review of `.github/` protects what merges.
