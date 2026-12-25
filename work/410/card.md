# Card for #410: "your turn" means your turn
**Outcome.** You are told once for each version, when you can act on it. One line on the pull request always says whose turn it is and what is awaited, even with no agent left running.

Start: when merged
Merge: Ryan
## When it is your turn
When all four hold for the same version: the newest review says `ready`; every other required check passed; it holds main; and `main-check` said `passes:` or `waiting for a person:`. A question that waits for you comes first.
## Must never happen
- **N1.** You are told while a review, a check or main says otherwise. `test_n1_*`
- **N2.** It is your turn and nothing says so. `test_n2_*`
- **N3.** A sign counts as permission. `test_n3_*`
- **N4.** You hear twice for one version, unless your turn was taken back in between. `test_n4_*`
- **N5.** A loop goes quiet and nobody tells you. `test_n5_*`
- **N6.** Two workflows start each other for ever. `test_n6_*`
- **N7.** The line tells you to do the wrong thing. `test_n7_*`
## What you will see
- **A build opens as a draft.** No notice.
- **Your turn:** you are assigned, which is the notice. `loop:ready` goes on, and the line says `Your turn:` and the next step.
- **Anything changes** (a commit, main, a check, your Request changes, `main-check` refusing): all three are taken back, silently. The line then says `Not your turn:`, or `Your answer is needed:` for a question or a stalled loop.
- **Quiet for 4 hours, and nothing for you to approve:** one comment names you and says what it is stuck on.
- **The five cases of 24 December:** `test_e1_to_e5_*`. Your own pull requests: no change.
## Decisions for Ryan
**Merging takes the advice in all three.**
1. **Who ends the draft?** (a) You, with "Ready for review", after approving: one more tap, and GitHub refuses to merge until then. **Advice: a.** (b) A workflow. It would probably need the right to change code; I could not confirm that.
2. **Your turn is taken back, then true again for the same version. Told again?** (a) Yes, as taking back meant "do not act". Rare. **Advice: a.** (b) No, only the line changes.
3. **When is quiet too long?** (a) 4 hours. **Advice: a.** (b) 2: sooner, with more false alarms.
## What it cannot do
- `main-check` waiting for you still shows a red cross. The line says which it is.
- It is off until your steps, at the end. GitHub can run late, and if it fails half-way you may hear twice, never not at all.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 480, block 600
first-line: Closes #410
files: tools/loop_guard/turn.py, tools/loop_guard/history.py, tools/loop_guard/guard.py, tools/loop_guard/rules.py, tools/loop_guard/cli.py, tools/loop_guard/README.md, tools/loop_guard/loop-turn.yml, tools/loop_guard/loop-guard.yml, tools/loop_guard/loop-guard-main.yml, tools/loop/wait.py, tools/loop/start_watch.py, tools/loop/engineer.md, tools/loop/reviewer.md, .gitignore, tests/test_loop_turn.py, tests/test_loop_after.py, tests/test_loop_start.py, tests/test_card_410.py, .clerk/state/410/
```
Size counts source and documents, never tests. My trial was about 350 lines, and I expect 60 of documents. If it would pass the limit, ask Ryan for a split; never join lines to fit. In `tests/test_card_410.py` only the marks change; in other test files add tests and change none: on the trial, those of the guard, `wait`, #341 and #368 passed as they are. Any other file: stop and ask. Other loops are open, so this says what must be true, not which line to change. Names and structure are yours, but for the fixed words.
### The rule
- **One pure function, in `turn.py`,** takes facts and a time and gives whose turn, the line, and whether it is stuck. It names no source control. Only `guard.py` reads the facts and shows the answer. The owner comes from `gates.toml`, the deciding check and its app from `tools/main_check/config.toml`; write no name of a person, account or product in code.
- **The deciding check** counts only from its own app, on this commit, newest first, completed, by how its title starts. Leave that one, by name and app, out of "the checks passed", or the circle stays: it waits for him, and the label for it. `wait.py`'s `after` has the same circle (`ci_green`): mend it there too, whatever the switch says, as `after` tells only whether a review is needed.
- **The switch is `LOOP_TURN` in the environment:** unset, the guard does exactly what it does today (approved tests rely on it); `on`, it shows whose turn; `stuck`, it also tells of a quiet one. All three drafts set it, on a line of its own; an approved test pins the first one's command.
- **Only for pull requests by `agent_authors`,** drafts or not. For others the label follows the new rule, and nothing else is shown.
### What it shows
- **The line** is in the guard's one comment, after its marker and any mark, from its first run on. It is edited in place, which sends no notice. It ends with the commit's first 7 characters, as `(1234567).`, and starts in one of three ways. `**Your turn:**` always says `merge once`, with what must be true first: `main-check` says `passes:`, and he has ended the draft if it is one. Before that, `approve this version` while no approval of his counts: his newest verdict approves this commit, and came after `main-check` asked if it asks. If one counts and `main-check` still asks, `is reading your approval` in its place; if it says `passes:`, neither. `**Not your turn:**` goes on `waiting for`, with the first that is lacking and no other of these words: `a review`, `bring main in`, `the checks`, `main-check`. `**Your answer is needed:**` is for `a question`, when a `loop-question` waits there, and `a decision`, when the guard lists a problem under "needs a person" (a first `changes` review is none). While a question waits it is not his turn, as his answer may change the version; he is told once it is answered.
- **The assignment is the notice.** GitHub asks a code owner only the first time a draft ends (#405, #406: later times, nothing), so that cannot be it. If he is assigned already, take him off first, or GitHub stays silent.
- **Two hidden marks in the comment, each with the commit,** so that a run cut short tells twice, never not at all. To tell: write "telling", assign, write "told". To take back: write "telling", take him off, clear it. Only "told" stops a new notice for that commit, even if he took himself off. Either lets a later run take him off. While a question waits, he stays, and so does the mark "telling".
- **A fact that cannot be read,** also inside `history.py`, which can turn it into "no": change nothing, and end red. A closed pull request: write nothing.
- **Quiet** is 4 hours since the newest of: a check, a review, a person's or agent's comment, the commit, and, if main is awaited, the oldest commit of main that this one lacks: a newer one must not start the clock again. It holds when it is not his turn, or `main-check` has not read his approval. An open question is never quiet: he was told of it. One new comment for each commit and thing awaited, with a hidden mark: `Stuck: nothing to approve or merge yet`, `@` and his name, and the line.
- **It never** ends a draft, approves, merges, starts a run or edits a description. Nothing that decides may read a sign, and that includes whether a review can be skipped. A merged pull request keeps its signs.
### When it looks
- **`loop-turn.yml`, a draft,** runs the guard on every open pull request, as `loop-guard-main.yml` does: when `ci` or `main-check` completes and was not skipped, twice an hour, and by hand. A `main-check` run carries main's commit, so it cannot say which pull request it was for. The same group, `loop-guard-<number>`, never cancelling, and the same permissions: never write access to code. The tests read `workflows:`, `types:`, `LOOP_TURN: "on"` and `LOOP_TURN: "stuck"` as that file writes such lines, each on one line.
- **No circle:** `main-check` starts on `ci` and `loop-guard` by name, so this one must have another name. What a workflow's own token does starts no workflow. GitHub allows a chain of three after the first, so nothing should be started by this one.
### The other files
- **`engineer.md`, `reviewer.md`:** open with `-F draft=true`; never end a draft or assign him at `ready`. `If no line says whose turn it is` in the guard's own comment, the switch is not on yet: then the engineer assigns him once the review is ready and `main-check` has answered. Where they read the label to see whether a round that only brought main in needs a review, they ask `wait.py after` once instead, with a past time and that commit: it works from the facts. Only an answer that starts `not yet:` or `found:` and holds no `not ready` means no review; `could not read:` never does. They read no label, line or assignment for that.
- **`start_watch.py`:** no `your turn` where the guard's comment says `**Your turn:**`, or he hears twice.
- Write tests of your own for `start_watch.py`; the card's do not reach it. All the card's tests run on Windows.
### Ryan's steps, after the build merges
1. **One pull request of yours:** copy the three drafts, `loop-guard.yml`, `loop-guard-main.yml` and `loop-turn.yml`, to `.github/workflows/`, all together. *Undo:* revert it, and everything is as today.
2. **Actions, `loop-turn`, Run workflow:** green, and each open pull request of the agents shows the line.
3. **Watch the next build:** no notice as it opens; one when the line says `Your turn:`; approve it while it is a draft, wait for `passes:`, tap "Ready for review", merge. Approving a draft here is untried. If you hear twice or never, undo step 1 and tell the planner.
