# Card for #368: merging a card starts its build
**Outcome.** You approve and merge a card that says `Start: when merged`. Its engineer and reviewer start, with nothing pasted. You still approve and merge the build.

Start: when merged
Merge: Ryan

This card's own build cannot use what it builds. A hand-written stand-in from the interface session starts it, or your two pastes.
## Must never happen
- **N1.** A build starts from anything but a card you approved, in that exact version, and then merged. A `ready` never helps. The loop's newest review asking for changes, at the merge or since, stops it. `test_n1_*`
- **N2.** Two builds start from one card. `test_n2_*`
- **N3.** Something that could not be read counts as a yes. `test_n3_*`
- **N4.** Words on GitHub steer the build: the brief is made by code from the merged card. `test_n4_*`
- **N5.** Your account starts a build, or one model builds and reviews. `test_n5_*`
- **N6.** The switch is off, or an agent turned it on, and a build starts. `test_n6_*`
- **N7.** A build goes on after you merge a newer card. `test_n7_*`
- **N8.** Nothing starts, or a loop stops, and nobody tells you. `test_n8_*`
## What you would have seen
- **E1.** #377, which you merged by accident: `no start: the loop asked for changes`. You are told within the hour. `test_n1_pr_377_*`
- **E2.** Had its review said `ready`: two comments on the issue, one for each role. Each names the card, its merge, and a code that changes if its contents do. The same for #380 and #383.
- **E3.** You merge a newer card while the old build runs. The old one stops before it next pushes or hands over, which can be hours. If its pull request is open, the new one is refused and you are told. Close the old one, then start the new one by hand (below).
## When GitHub assigns you
You get a comment on the issue and are assigned when: nothing started; a start has no pull request after 4 hours; a loop stopped; or a build is ready for you. A separate workflow does this, so it works if the scheduled tasks fail. It looks every half hour, but [GitHub can run it late or skip a turn](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
## To stop
- **Every start:** close the switch issue. Only your reopening turns it on again. Running builds go on.
- **One running build:** close its issue. It stops as in E3.
- **To start again after a stop:** approve and merge a new version of the card.
## Decisions for Ryan
1. **How long before you hear that nothing started?** (a) 30 minutes, so up to an hour with the half-hourly look. **Advice: a.** (b) 2 hours: fewer false alarms, later news.
2. **When does the reviewer start?** (a) At the same merge, and it waits up to 6 hours. **Advice: a.** (b) When the build's pull request opens: no idling, but one more event to lose.
3. **What may a refused start do?** (a) Nothing; the workflow tells you why. **Advice: a.** (b) Comment at once: sooner, but every refused session then writes.
4. **A build changes a file its card does not name. When does code stop it?** (a) In the next card, straight after this. Until then: the reviewer checks the list, and you read the files. **Advice: a.** (b) In this one: bigger, and not today.

**Merging takes the advice in all four.** The cost: two sessions for each card, one idle for hours.
## What this cannot do
- **The engineer, the reviewer and any other agent share one account.** An agent could delete a start record, or edit a review to `ready`, unseen. A start still needs your approval and merge.
- **`Merge:` has no effect yet.** Any value but `Ryan` is treated as `Ryan`, and the record says so.
- **Today the agents' account could merge a build once you have approved it.** Step 4 below closes that.
## By hand, once, after the build merges
Six steps, at the end, each with how to undo it. None asks for a key.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 700, block 800
first-line: Refs #368 (the build; stopping a file the card does not name is left)
files: tools/loop/start.py, tools/loop/start_watch.py, tools/loop/start.toml, tools/loop/loop-watch.yml, tools/loop/launchers.md, tools/loop/engineer.md, tools/loop/reviewer.md, tools/loop_guard/rules.py, tools/loop_guard/README.md, tests/test_loop_start.py, tests/test_loop_guard_models.py, tests/test_card_368.py, .gitignore, .clerk/state/368/
```
Size counts source and documents, never tests. In `tests/test_card_368.py` only the marks change. Any other file: stop and ask. Never `.github/`. Use `story.py` (`Gates.change`), `rules.py`, `wait.py` and `history.py`; do not write them twice. Names, structure and words after the fixed ones are yours; list anything this card does not say.
### The command: `python3 -m tools.loop.start`, reading and writing only through `gh`
- `card <pull> --role engineer|reviewer --model <the session's own> [--post]`; `still <comment id>`; `watch [--post]`. The only forms: `gh api <path>`, and `gh api --method POST <path> --input -` with JSON. Only `--post` writes.
- The output starts with one of these, and exits: `start:` with the record's link, `go on:`, `told:`, `nothing to tell:` 0; `would start:`, `would tell:` 3; `no start:`, `stop:` 4; `could not read:` 6. After `no start:` or `stop:` come all the reasons that hold, separated by `;`, with any detail in brackets. A failed, cut or odd answer is `could not read:`, never a guess.
- **Reasons.** `not only a card` (alone, when it holds): the first line is not `Refs #<n> (the card; nothing is built)`, `work/<n>/card.md` is not among the files, or a file, or its old name, is outside `work/<n>/` and `tests/test_card_<n>.py`. `not merged by the owner`: not merged, not into main, or not by the owner in `gates.toml`. `not approved`: `Gates.change` does not say `yes`, or the owner has any verdict at or after the merge. `the loop asked for changes`: of the reviews and comments that `rules.counted_reviews` gives for `agent_authors`, the newest at the merge, or any since, says `changes`. An unreadable one there is `could not read:`; none at all is fine. `changed since the approval`: those files' modes and blobs are not the same at the approved commit, the merge and main now. `the card does not say start`: not exactly one visible `Start:` line above `## For the engineer`, or not `when merged`. `the card is incomplete`: not exactly one `loop-build` block with the five fields above, `size` as `warn N, block N`, `first-line` naming the issue, and two readable models. `the same model twice`. `the issue is not open`.
- **Only for `card`:** `not the card's model`; `not the loop's account` (`gh api user` is not in `agent_authors`); `switched off`; `already started`: a record for this role with the same merge or fingerprint; `another build is open`: an open pull request by `agent_authors`, not a card, whose `loop-report` or first line names the issue, unless its `brief:` is this version's engineer record.
- **Records** are comments on the issue by `agent_authors` that start with a brief id and hold one `loop-start` block. With `--post` it posts one, then reads the comments again: only the lowest id for that role and version is `start:`, the other is `already started`. If that read fails, `could not read:` gives the link, and `still` settles it.
- **The record** starts ``**Brief `brief-<n>-<role>-…`**``, has the line `ENGINEER: issue #<n>, the build` (or `REVIEWER:`), says `git show <merge>:work/<n>/card.md`, and has a `loop-start` block with, in order: `role`, `issue`, `card`, `approved`, `merge`, `fingerprint`, the card's five fields, `merged-by: Ryan`. Fingerprint: SHA-256 of `<mode> <blob> <path>\n` for each file, by path. No title, body or comment goes in. If `Merge:` is not `Ryan`: ``treated as `Ryan` ``.
- **`still`** gives the reasons above but those only for `card`, and on main now it compares only `work/<n>/`: mending a test there, as #389 did for #364, does not end a build. It also stops if the record is edited, not the loop's, or not the first (`already started`).
- **The switch:** `start.toml` on main, read through `gh`, holds `switch = 0` and `minutes = 30`. It is on only if that issue is open and the owner was the last to reopen it, or opened it if nobody has.
- **`watch`** looks at every pull request merged into main in the last 7 days, and since the owner last opened or reopened the switch, that leaves a `work/<n>/card.md`, whatever its first line, if that card has a `Start:` line that is not `by hand`. With `switch = 0`: `nothing to tell:`. Kinds: `nothing started` (a role has no record after `minutes`; says the reasons and the card's models), `no pull request` (none, open or closed, names the engineer's record 4 hours on), `the loop stopped` (since the engineer's record, a comment by the loop that starts `LOOP STOPPED` or `BUILD ENDED <that record's id>:`), `your turn` (`loop:ready` on that pull request). Each is told once per version, stop or commit: assign the owner, then comment, with a hidden mark that counts only from the guard's `comment_author`.
### The other files
- **`rules.py`:** a model may also be `provider/model`, from any maker. The provider, capitals, dots or dashes, a date and `[1m]` never make two models different. What cannot be read, or names Claude unreadably, is a note, never "different". The command uses the same function.
- **Role files,** when the brief is a start record. The record and its card are all the brief must supply; the card replaces the issue's text, and comments are information. The engineer first makes a new branch from `origin/main`: the session starts on the card's. Nobody is watching, so "tell Ryan", "ask Ryan" and a failed set-up become `LOOP STOPPED: <reason>` on the issue. Run `still` before the first push, before each hand-over or review, and before any `LOOP STOPPED`. On `stop:`, post `BUILD ENDED <record id>: <reasons>` and end. Never `LOOP STOPPED` then: `wait.py` would end the newer build too. `could not read:` waits. The reviewer checks the changed files against `files:`.
- **Every loop:** the reviewer waits up to 6 hours for the first hand-over, and when any wait runs out it says that it left, never `LOOP STOPPED`.
- **`launchers.md`:** the text Ryan copies, for each role: take only the pull request's number, from the event or typed by a person; fetch main; unpack main's `tools` into a new folder and run `card … --post` there; go on only on `start:`. If `could not read:` holds a record's link, run `still` on it up to 3 times, and go on only on `go on:`. Else end and write nothing. Then what any other agent's launcher must supply: that number, a checkout, `gh` as the loop's account, `python3`, the session's model, a session that lasts 6 hours. The command names no agent product.
- **`loop-watch.yml`:** a draft; the schedule `13,43 * * * *` and by hand; main's copy; `issues: write`, reads for the rest. A failed run is red, and GitHub mails whoever set its schedule.
### Known, and how
The dry run (issue #368): the event gives a number, not whether it merged; the run starts on the pull request's head; it acts as `ryxn-agent`. [Claude's page](https://code.claude.com/docs/en/routines): events over an hourly cap are dropped, so `watch`; a filter for merged; it is a preview. The tests that run the command skip Windows, as #362's do, since their `gh` is a shell script and the loop runs on Linux; the draft's test runs there, and only reads a text file.
### Ryan's steps, after the build merges
1. **Open an issue** "Automatic starts" yourself: open is on. *Undo:* close it.
2. **One pull request of yours:** copy `loop-watch.yml` to `.github/workflows/`, and put that issue's number in `start.toml`. Then Actions, `loop-watch`, Run workflow: green, `nothing to tell:`. *Undo:* revert it.
3. **Two scheduled tasks** in Claude, one for each role, with the text from `launchers.md`, the model (engineer Opus 5.6, reviewer Fable 5.2; a card that names others is refused until you change it), and this trigger: pull request closed, base `main`, merged, body contains `(the card; nothing is built)`. *Undo:* switch them off.
4. **Only you can merge:** Settings, Rules, a new ruleset for `main` with "Restrict updates", and "Repository admin" as its only bypass, for pull requests only. *Undo:* delete it. I have not tried it, so step 6 does.
5. **Try it with a small card.** You see two records within minutes. None within the hour: you are assigned, with the reason.
6. **Ask an agent to try each of these on a throwaway pull request** and show you the refusal: approve its own (GitHub refuses [authors](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/approving-a-pull-request-with-required-reviews)); merge it before you approve, and again after; edit a ruleset (it is no admin); run `card` again on step 5's card (`already started`). Only the last is shown before this, by `test_n2_*`. If any works, close the switch and tell the planner.

**To start one by hand,** if it never started: a new session with the text from `launchers.md` and the card's number, once for each role. **If a session died without a stop:** a new session with that text and its record's link, which runs `still` and carries on.
