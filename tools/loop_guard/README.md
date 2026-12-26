# Loop guard

Counts the review rounds on a pull request and flags a fix loop that is not converging. It sits beside Clerk, not inside it: Clerk judges the change, and this tracks the workflow. It only reads, sets labels and keeps one comment up to date. It never merges, approves, closes or edits code. Once switched on, it also shows [whose turn it is](#whose-turn-it-is), and assigns the owner when it is theirs.

**`loop:ready` means:** this commit holds main's newest commit, its checks passed, and it was reviewed, or adds only main to a reviewed one.

| File | What it is |
| --- | --- |
| `config.toml` | Round limit, label names, trusted accounts and exemption times. Only a person changes it. |
| `rules.py` | The rule: recorded blocks in, labels and one comment out. No network. |
| `roles.py` | Which model was chosen for each role, from [roles.toml](../loop/roles.toml) or a start record. No network. |
| `history.py` | How main, a pull request and their files relate. `tools/loop/wait.py` asks it too. No network. |
| `turn.py` | Whose turn it is, from facts. It names no source control. No network. |
| `guard.py`, `cli.py` | Read GitHub, ask the rules, write labels, comments and the assignment. |
| `loop-guard.yml` | Draft workflow, for events on a pull request. It does nothing until a person copies it to `.github/workflows/`. |
| `loop-guard-main.yml` | Second draft, for when main moves. It runs the guard on every open pull request into the default branch. The same applies. |
| `loop-turn.yml` | Third draft, for when the checks or `main-check` end, and twice an hour. The same applies. |

Try it on any pull request without writing anything:

```sh
python3 -m tools.loop_guard.cli --repository clerk-of-works-org/clerk-of-works --pull 303 --dry-run
```

With `--open` in place of `--pull` it only prints the numbers of the open pull requests, which is what the second workflow runs over.

## What it shows

| Label | When |
| --- | --- |
| `loop:round-N` | N reviews said `changes`, over the whole pull request. |
| `loop:not-converging` | Since the owner's newest request, or from the start if there is none: the blocking count of any round did not strictly fall (a fault found after `ready` is excused if main was brought in between the two reviews), or a third review said `changes`. Both stay, even if a later review says `ready`. Also when a `loop-review` block is missing or unreadable. |
| `loop:ready` | The head holds main's newest commit. The newest review says `ready`, is a GitHub review of the head (or see "When main moves") and not a comment, was not dismissed, names its own commit in `head-reviewed`, and names in `main-reviewed` the newest commit of main which that commit holds, as a full id. Every check in `required_checks` passed, and none failed or is unfinished. After an owner's request, the review must also be newer than the request (not of the same second) and of a commit no owner request was made on. |
| `loop:escalated` | A `loop-report` or `loop-review` block does not link to its brief, or an agent's pull request has no `loop-report`. Only a person removes this label. |

A malformed field that is not `verdict`, `blocking`, `round` or `brief`, or a `guard:` line that is not `installed from main <commit>`, gets a line in the comment and no label.

Pull requests opened from 23 December 2026 (UTC) also get notes on models. These never set a label or block anything, because a different model is required only for risky changes and the guard cannot tell which those are. There is a note when:

- the newest `loop-report` and `loop-review` name the same model, or may: one name stands whole inside the other, but not at its start
- `model-start` and `model` in one block differ, so the model changed part-way
- either field is missing or unreadable. It must be an id or a name from any maker, such as `maker/model-1.2`, `model-1-2` or `Model 1.2`, and nothing else. It needs a number, and may not end in `latest`. Every spelling of one model counts as the same, whoever provides it. A date (`-20250805`), a host's `-v1:0` and `[1m]` at its end are ignored
- `model` is not the one chosen for that role. A build's start record says which was chosen; for any other brief, `tools/loop/roles.toml` on main does. That file may have changed since the loop began

A pull request with no loop block is left alone, unless an account in `agent_authors` opened it. A brief is a comment whose first line starts with its id in bold: `` **Brief `brief-264-engineer-r0`** `` or `**brief-264-r1**`. The number must be the block's `issue:`.

## When main moves

- **The label goes, and one comment says that main has moved** and whether bringing it in clashes (`yes`, `no` or `unknown`). Only a pull request whose newest review is a `ready` that still counts hears this. It uses no fix round.
- **The label comes back without a new review** when the head holds main's newest commit and the reviewed one, no file changed on both sides, every file is as a clean merge leaves it, and every required check passed. Task notes (`.clerk/state/`) are left out. If any of that is not shown, or cannot be read, it needs a new review.
- An owner's request made on a commit that already held the reviewed one means the review came too late, so it does not count.
- When main, or how the commits compare, cannot be read after three tries, the label goes until the next run (with `LOOP_TURN` set, that run fails and changes nothing). When the pull request, its reviews, comments or checks cannot be read, the run fails and changes nothing.
- A comment that is already there says what the label waits for: the checks, or a review. None is posted for that alone.

## Whose turn it is

Off until `LOOP_TURN` is set where the guard runs. All three drafts set it, so a person copies them together. Unset, nothing in this section happens.

**It is the owner's turn** when all of these hold for the newest commit: the newest review says `ready`, every other required check passed, it holds main's newest commit, and `main-check` said `passes:` or `waiting for a person:`. `loop:ready` then means exactly that. `main-check` is left out of "the checks passed", because it can wait for the owner.

On a pull request by an account in `agent_authors`, the guard's comment starts with one line, which ends with the commit:

| Line | When |
| --- | --- |
| `**Your turn:**` | All of it holds. It says what to do: approve this version, or merge once the rest is true. |
| `**Not your turn:**` | It names the first thing awaited: a review, main, the checks or `main-check`. |
| `**Your answer is needed:**` | A `loop-question` waits on the pull request, or the comment lists a problem that needs a person. |

- **The assignment is the notice.** The owner is told once for each commit, and again if the turn was taken back in between. A hidden mark in the comment says how far a run came, so that one cut short tells them twice, never not at all.
- **With `LOOP_TURN=stuck`,** a new comment names the owner when nothing has happened for 4 hours and they have nothing to do: once for each commit and thing awaited.
- **If something cannot be read,** the run fails and changes nothing.
- **It grants nothing.** Nothing may read the line, the label or the assignment to allow a merge, count an approval or skip a review.
- **It cannot** remove an assignment that someone else made before it told the owner, or show `main-check` waiting as anything but a red cross. GitHub can start the clocked runs late.

## What counts as a review

- Only text from `trusted_authors` counts.
- An empty review (a reply to a thread) and an approval without a block are not rounds.
- A comment with a `loop-review` block counts as a review of the commit its `head-reviewed` names. It never gives `loop:ready`, because GitHub records no commit for a comment. A comment does not start a run, so it is read at the next one.
- An unreadable review is corrected by editing it, or by a newer block for the same commit.
- On a pull request in the loop, an ordinary review with text and no block from an account in `agent_authors` counts as unreadable.
- Every `changes` review counts as a round, even two of the same commit.
- A block inside an HTML comment (`<!-- -->`) is ignored, because a reader cannot see it.

## The owner's reviews

An owner is an account in `trusted_authors` that is not in `agent_authors`. This applies to reviews submitted from 2026-12-21T22:19Z. Before that, agents posted through the owner's account, so earlier reviews are read like anyone's in `trusted_authors`.

- **Request changes is the only signal.** It starts an owner round, whatever its text holds; a `loop-review` block pasted in it is ignored. A dismissed review of theirs with no block counts as a request too, because GitHub no longer says which it was. That includes an approval that a push dismissed.
- A comment review or an approval in ordinary words changes nothing, even "do not merge". This is on purpose.
- Any other review of theirs that holds a `loop-review` block is read as anyone's.
- Each request starts the two limits again, so it allows its own two fix rounds. A problem from before it is dropped, because the request shows that a person has seen it.
- There is no label or comment for a request: GitHub's own "Changes requested" shows it. On a pull request with no loop block, the owner's reviews do nothing.

## Limits

- **A dismissed request with a pasted block is not seen as a request.** GitHub no longer says it was one, so it is read like any other review with a block, and it starts no owner round.
- **The commit test uses the commit GitHub records for the request.** If the owner asked on an older commit than the head, a review of the head already under way can still give `loop:ready`.
- **It cannot tell who reviewed.** While engineer and reviewer share the `ryxn-agent` account, an engineer's session can post a review that counts.
- **The model is the session's own claim.** The guard only compares what the blocks say.
- **An edited review leaves no trace.** The guard reads the text as it is now. Changing `changes` to `ready` removes the round.
- **`loop:ready` is advice. Never make it a condition for merging.**
- A label a person removes comes back at the next run while the reviews still show the problem.
- **Different files can clash in meaning.** Main and a pull request may each change a file that the other relies on. The check by code does not see that; only the tests can.
- Whether main clashes is GitHub's word, asked up to five times while it is still working it out. The next run corrects it.
- It judges one pull request at a time. A replacement pull request starts again at round one.
- Without `loop-turn.yml`, a finished CI run does not start it. If CI finishes after a `ready` review, `loop:ready` waits for the next review, edit or push, for main to move, or until someone re-runs the check.
- `loop:ready` speaks only for the review and CI. A pull request can carry it and `loop:escalated` together. With `LOOP_TURN` set, a problem that the comment still lists takes it off.
- A `loop-report` in a comment is newer than the one in the description, even if the description was edited later. Correct the comment.
- GitHub takes the workflow file itself from the pull request, so a branch in this repository can change it for its own run. The code owner's review of `.github/` protects what merges.
