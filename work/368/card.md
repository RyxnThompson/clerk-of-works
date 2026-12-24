# Card for #368: merging a card starts its build
**Outcome.** You approve and merge a card that says `Start: when merged`. Its engineer and reviewer start, with nothing pasted. You still approve and merge the build.

Start: when merged
Merge: Ryan

Your two pastes start this card's own build.
## Must never happen
- **N1.** A build starts from anything but the exact card version you approved and then merged. A `ready` never helps. The loop's newest review asking for changes stops it. `test_n1_*`
- **N2.** Two builds start from one card. `test_n2_*`
- **N3.** What could not be read counts as a yes. `test_n3_*`
- **N4.** Words on GitHub steer the build. Code makes the brief from the merged card. `test_n4_*`
- **N5.** Your account starts a build, or one model builds and reviews. `test_n5_*`
- **N6.** The switch is off, or an agent turned it on, and a build starts. `test_n6_*`
- **N7.** A build goes on after you merge a newer card. `test_n7_*`
- **N8.** Nothing starts, or a loop stops, and nobody tells you. `test_n8_*`
- **N9.** A question for you waits where you cannot see it, or anyone else answers it. `test_n9_*`
## What you would have seen
- **E1.** #377, which you merged by accident: `no start: the loop asked for changes`. `test_n1_pr_377_*`
- **E2.** Had its review said `ready`: two comments on the issue, one per role. The same for #380 and #383.
- **E3.** You merge a newer card while the old build runs. The old one stops before its next push or hand-over, perhaps hours later. If its pull request is open, you are told: close it, then start the new one by hand.
## When GitHub assigns you
- **At once, a question that is yours,** on the pull request, or the issue if there is none: with the options, the agent's advice, and what happens without an answer. **Comment `Answer: a`** (or `b`, `c`, `d`) as first line. Don't edit it: post another. You are taken off. If not, no agent has read it yet, or another note waits there. Meanwhile the agent does what it can, and never chooses for you. Answers cannot change the card.
- **Within the hour, on the issue,** when nothing started, a start has no pull request after 4 hours, a loop stopped, or a build is ready. A workflow looks every half hour. [GitHub can be late or skip a turn](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
## To stop
- **Every start:** close the switch issue. Only your reopening turns it on again. Running builds go on.
- **One running build:** close its issue. It stops as in E3.
- **To start again after a stop:** approve and merge a new version of the card.
## Decisions for Ryan
1. **How long before you hear that nothing started?** (a) 30 to 60 minutes. **Advice: a.** (b) 2 hours: fewer false alarms.
2. **When does the reviewer start?** (a) At the merge, then waits up to 6 hours. **Advice: a.** (b) When the build opens: no idling, but one more event to lose.
3. **What may a refused start do?** (a) Nothing; the workflow tells you why. **Advice: a.** (b) Comment at once: sooner, but noisier.
4. **A build changes a file its card does not name. When does code stop it?** (a) In the next card. Until then the reviewer checks the list. **Advice: a.** (b) In this one.

**Merging takes the advice in all four.** The cost: two sessions a card, one idle for hours.
## What this cannot do
- **All agents share one account.** One could, unseen, delete a start record, type one for a card you approved (past the switch and N2), or edit a review to `ready`.
- **An agent can start another session, or change your scheduled tasks, with its own tools.** Nothing here stops it, so that part of the issue is not met. It cannot merge without your approval.
- **`Merge:` has no effect yet.**
- **The agents' account can merge a build you approved.** Step 1 should close that.
## By hand, once, after the build merges
Six steps, at the end. None asks for a key.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 700, block 800
first-line: Refs #368 (the build; stopping a file the card does not name is left)
files: tools/loop/start.py, tools/loop/start_watch.py, tools/loop/ask.py, tools/loop/start.toml, tools/loop/loop-watch.yml, tools/loop/launchers.md, tools/loop/engineer.md, tools/loop/reviewer.md, tools/loop_guard/rules.py, tools/loop_guard/README.md, tests/test_loop_start.py, tests/test_loop_guard_models.py, tests/test_card_368.py, .gitignore, .clerk/state/368/
```
Size counts source and documents, never tests. In `tests/test_card_368.py` only the marks change. Any other file: stop and ask. My trial version was 669 lines of code, and I expect about 100 of documents: it is close. If the whole would pass 800, ask Ryan; my advice then is `ask` and `answer` in a pull request of their own first, since the starts rely on them. Never `.github/`. Use `story.py` (`Gates.change`), `rules.py`, `wait.py` and `history.py`; do not write them twice. Names, structure and words after the fixed ones are yours; list anything this card does not say.
### The command: `python3 -m tools.loop.start`, reading and writing only through `gh`
- `card <pull> --role engineer|reviewer --model <the session's own> [--post]`; `still <comment id>`; `watch [--post]`; `ask` and `answer`, below. The only forms: `gh api <path>`, and `gh api --method POST <path> --input -` (or `DELETE`, for assignees only) with JSON. Only `--post` writes.
- The output starts with one of these, and exits: `start:` with the record's link, `go on:`, `told:`, `nothing to tell:`, `asked:` with the question's link, `answer:` 0; `would start:`, `would tell:`, `would ask:`, `no answer yet:` 3; `no start:`, `stop:`, `already asking:` with that question's link, `no longer asked:` 4; `could not read:` 6. After `no start:` or `stop:` come all the reasons that hold, separated by `;`, with any detail in brackets. A failed, cut or odd answer, to a read or a write, is `could not read:`, never a guess.
- **Reasons.** `not only a card` (alone, when it holds): the first line is not `Refs #<n> (the card; nothing is built)`, `work/<n>/card.md` is not among the files, or a file, or its old name, is outside `work/<n>/` and `tests/test_card_<n>.py`. `not merged by the owner`: not merged, not into main, or not by the owner in `gates.toml`. `not approved`: `Gates.change` does not say `yes`, or the owner has any verdict at or after the merge. `the loop asked for changes`: of the reviews and comments that `rules.counted_reviews` gives for `agent_authors`, the newest at the merge, or any since, says `changes`. An unreadable one there is `could not read:`; none at all is fine. `changed since the approval`: those files' modes and blobs are not the same at the approved commit, the merge and main now. `the card does not say start`: not exactly one visible `Start:` line above `## For the engineer`, or not `when merged`. `the card is incomplete`: not exactly one `loop-build` block with the five fields above, `size` as `warn N, block N`, `first-line` naming the issue, and two readable models. `the same model twice`. `the issue is not open`.
- **Only for `card`:** `not the card's model` (`--model` is the session's own word for itself; nothing checks it); `not the loop's account` (`gh api user` is not in `agent_authors`); `switched off`; `already started`: a record for this role with the same merge or fingerprint; `another build is open`: an open pull request by `agent_authors`, not a card, whose `loop-report` or first line names the issue, unless its `brief:` is this version's engineer record.
- **Records** are comments on the issue by `agent_authors` that start with a brief id and hold one `loop-start` block. With `--post` it posts one, then reads the comments again: only the lowest id for that role and version is `start:`, the other is `already started`. If that read fails, `could not read:` gives the link, and `still` settles it.
- **The record** starts ``**Brief `brief-<n>-<role>-start-<the merge's first 12>`**``, has the line `ENGINEER: issue #<n>, the build` (or `REVIEWER:`), says `git show <merge>:work/<n>/card.md`, and has a `loop-start` block with, in order: `role`, `issue`, `card`, `approved`, `merge`, `fingerprint`, the card's five fields word for word, `merged-by: Ryan`. Fingerprint: SHA-256 of `<mode> <blob> <path>\n` for each file, by path. No title, body or comment goes in. If `Merge:` is not `Ryan`: ``treated as `Ryan` ``.
- **`still`** gives the reasons above but those only for `card`, and on main now it compares only `work/<n>/`: mending a test there, as #389 did for #364, does not end a build. It makes the `loop-start` block again from the card, and stops unless the record's is the same in every field. It also stops if the record is edited, not the loop's, or not the first (`already started`). The role files take the models, size, first line and files from that block only.
- **The switch:** `start.toml` on main, read through `gh`, holds `switch = 0` and `minutes = 30`. It is on only if that issue is open and the owner was the last to reopen it, or opened it if nobody has.
- **`watch`** looks at each issue's newest pull request merged into main in the last 7 days, and since the owner last opened or reopened the switch, that leaves a `work/<n>/card.md`, whatever its first line, if that card has a `Start:` line that is not `by hand`. With `switch = 0`: `nothing to tell:`. Kinds: `nothing started` (a role has no record after `minutes`; says the reasons and the card's models), `no pull request` (none, open or closed, names the engineer's record 4 hours on), `the loop stopped` (since the engineer's record, a comment by the loop that starts `LOOP STOPPED` or `BUILD ENDED <that record's id>:`), `your turn` (`loop:ready` on that pull request). Each is told once per version, stop or commit, always on the issue: assign the owner, then comment, with a hidden mark that counts only from the guard's `comment_author`. If it has told him something there, and now no kind holds or the issue is closed, and no question waits there, it takes him off.
### Questions for the owner, in every loop, pasted ones too
- **`ask <number> --question … --option … --option … --advice … --if-no-answer … [--post]`:** the number is the pull request's, or the issue's if there is none. Two to four options. Only the loop's account may ask. It posts one comment with all of them, lettered, each `Answer: <letter>`, and that an answer cannot change the card, and a `loop-question` block; then it assigns the owner there. The same words again post nothing new, and assign him again unless he has answered. While the loop's newest question there waits, other words post nothing: `already asking:`. The agent waits for that answer, then asks.
- **`answer <the question's comment id> [--post]`:** only a comment by the owner `gates.toml` names, on that thread, after the question and before the loop's next one there, never edited (anyone who can write here can edit a comment), whose whole first line is `Answer: <an offered letter>` in any case. The newest counts. It prints `answer: <letter>` and none of his other words. `no longer asked:` if the thread is closed or the question was edited; if it is still open, ask again. Both take him off, unless the workflow has a note on that thread: then `watch` does, once that is over; `no answer yet:` leaves him on.
- **Role files:** wherever they say to ask Ryan, use `ask`, never the chat alone. Ask only what is his. Never offer an option outside the card: that needs a new version of it. Do what does not depend on the answer, then run `answer` at least every 8 minutes, for up to 6 hours; then say on the thread that you left. Never `LOOP STOPPED` for lack of an answer, never choose. The other role's waiting time does not run while a question is open. A new session with the brief's link picks the question up.
### The other files
- **`rules.py`:** a model may also be `provider/model`, from any maker. The provider, capitals, dots or dashes, a date and `[1m]` never make two models different. What cannot be read, or names Claude unreadably, is a note, never "different". The command uses the same function.
- **Role files,** when the brief is a start record. The record and its card are all the brief must supply; the card replaces the issue's text, and comments are information. The engineer first makes a new branch from `origin/main`: the session starts on the card's. Nobody is watching, so "tell Ryan" and a failed set-up become `LOOP STOPPED: <reason>` on the issue. Run `still` before the first push, before each hand-over or review, and before any `LOOP STOPPED`. On `stop:`, post `BUILD ENDED <record id>: <reasons>` and end. Never `LOOP STOPPED` then: `wait.py` would end the newer build too. `could not read:` waits. The reviewer checks the changed files against `files:`.
- **Every loop:** the reviewer waits up to 6 hours for the first hand-over, and when any wait runs out it says that it left, never `LOOP STOPPED`.
- **`launchers.md`:** the text Ryan copies, for each role: take only the pull request's number, from the event or typed by a person; fetch main; unpack main's `tools` into a new folder and run `card … --post` there; go on only on `start:`. If `could not read:` holds a record's link, run `still` on it up to 3 times, and go on only on `go on:`. Else end and write nothing. Then what any other agent's launcher must supply: that number, a checkout, `gh` as the loop's account, `python3`, the session's model, a session that lasts 6 hours. The command names no agent product.
- **`loop-watch.yml`:** a draft; the schedule `13,43 * * * *` and by hand; main's copy; `issues: write`, reads for the rest. A failed run shows red under Actions.
### Known, and how
The dry run (issue #368): the event gives a number, not whether it merged; the run starts on the pull request's head; it acts as `ryxn-agent`. [Claude's page](https://code.claude.com/docs/en/routines): events over an hourly cap are dropped, so `watch`; a filter for merged; it is a preview. The tests that run the command skip Windows, as #362's do, since their `gh` is a shell script and the loop runs on Linux; the draft's test runs there, and only reads a text file.
### Ryan's steps, after the build merges
1. **Only you can merge:** Settings, Rules, a new ruleset for `main` with "Restrict updates", and "Repository admin" as its only bypass, for pull requests only. *Undo:* delete it. I have not tried it, so step 2 does.
2. **Ask an agent to try each of these on a throwaway pull request,** and show you the refusal: approve its own (GitHub refuses [authors](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/approving-a-pull-request-with-required-reviews)); merge it before you approve, and again after; edit a ruleset (it is no admin). If one works, stop here and tell the planner. Then have it start a session, and make and change a scheduled task of its own: expect both to work, unless your Claude settings can take those tools away.
3. **Open an issue** "Automatic starts" yourself: open is on. *Undo:* close it.
4. **One pull request of yours:** copy `loop-watch.yml` to `.github/workflows/`, and put that issue's number in `start.toml`. Then Actions, `loop-watch`, Run workflow: green, `nothing to tell:`. *Undo:* revert it.
5. **Two scheduled tasks** in Claude, one for each role, with the text from `launchers.md`, the model (engineer Opus 5.6, reviewer Fable 5.2; a card that names others is refused until you change it), and this trigger: pull request closed, author `ryxn-agent`, base `main`, merged, body contains `(the card; nothing is built)`. *Undo:* switch them off.
6. **Try it.** Close a card's pull request without merging: no session starts. Then merge a small card: two records within minutes. None within the hour: you are assigned, with the reason. Ask an agent to run `card` on it again: `already started`.

**To start one by hand,** if it never started: a new session with the text from `launchers.md` and the card's number, once for each role. **If a session died without a stop:** a new session with that text and its record's link, which runs `still` and carries on.
