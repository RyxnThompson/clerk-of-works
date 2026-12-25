# Card for #367: a plan runs from files on main, with a short brief
**Outcome.** A planner and a challenger each get a standing file. A pair of briefs falls from about 2,800 words to about 750, and the planner attacks its brief first.

Start: when merged
Merge: Ryan
## Now, and after
| | Now | After |
| --- | --- | --- |
| Where planning is explained | each brief, by hand | `planner.md`, `challenger.md` |
| A brief that is wrong | found if someone looks | the planner's first comment |
| Words, #423 rewritten as a trial | 1,814 and 1,094 | 507 and 270 |
| Every build too | | fresh self-review on control work; edits to approved tests checked against the card; 30 minutes for planted faults; rules for a refused command |

**300 words is not reached for the planner:** the rest is that issue's own facts.
## Must never happen
- **N1.** A plan is challenged less than today, or a known rule is lost, and you are not told. `test_n1_*` finds only the rules' words.
- **N2.** Two files say different things and each session picks one. `test_n2_*`, and the dry runs.
- **N3.** A file gives an agent a right, or is taken for a control. `test_n3_*` finds commands; sentences are for the review.
## Decisions for Ryan
**Merging takes the advice in both.**
1. **How long do sessions stay after `ready`?** (a) 6 hours, as your own messages say. **Advice: a.** You can ask for changes later with nothing pasted. (b) 3, as the files say: fewer tokens, more new sessions.
2. **No review in 4 hours, in a build or a plan?** (a) The engineer leaves, and a comment that starts `@RyxnThompson` tells you. Nothing moves until you restart it. **Advice: a.** (b) It stops the loop after 2, as today: that also ends a reviewer who is only slow.
## What this cannot do
- **Make a session obey.** The files are guidance. What holds is the ruleset, `main-check` and your merge.
- **Show that a plan is challenged as hard as today.** The first real plan is that proof, still missing.
- **Start a plan.** You still paste two boxes, until #418.
- **Reach open sessions.** The issue says not to merge while loops run. I advise merging the build anyway: an open session keeps the files it began with. By reading, not tried.
- **Left out:** checks on a brief or card by code (#363), the route as a checked field, its lighter review, a third verdict, the guard telling a plan from a build, an approval dismissed later.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 285, block 340
first-line: Refs #367 (the files; the first plan from a short brief follows)
files: tools/loop/planner.md, tools/loop/challenger.md, tools/loop/engineer.md, tools/loop/reviewer.md, tools/loop/launchers.md, .gitignore, tests/test_card_367.py, .clerk/state/367/
```
Size counts documents and task notes, never tests. My throwaway version changed 226 lines. The limit asks for a split, never for joining lines. A split puts the two old files last. In `tests/test_card_367.py` only the marks come off. Any other file: stop and ask. The words are yours, but for the fixed ones.
### One place for each rule
- **The two old files hold the loop; each new file holds only what a plan adds,** and starts with a table, headed ``| In `engineer.md` | In a plan |`` (or `reviewer.md`), of every place it replaces: a heading, or a step written as Step 5. Each such place in the old file says `**In a plan:** [planner.md](planner.md)` (or `[challenger.md](challenger.md)`). **Each row starts `all of it`, or says after `stays:` what of that place still holds;** what a row does not name stays. `This file is guidance` comes first, then the table. A brief replaces neither file, but for a long one from before them, which wins in its own loop and never loosens a "Never" list: the new files say so.
- I tried both ways on two rules, the waits and the evidence steps. Files that stand alone repeat both, and most of 7,700 words more; #372 and #410 changed those steps within a day, and each would have had four files to keep the same.
- **Replaced for the planner:** `What the brief must supply` (only its list of parts; stays: the placeholders, and to tell Ryan and stop if the id, a role's line or the models are missing; any other missing part the planner finds in step B, and says so); steps 1 (the name `<n> PLAN planner`), 4 (the session's branch, no `clerk task`, then the planner's steps A to C), 5 (the work is D, which is writing the card, to G, and of the rest only "at least one new test must fail on main" goes; marked tests, their number under `decisions:`, and `fails-on-main:` as the command prints it: a marked test counts as none, so 0 is right, or 1 for a control that reads the card itself), 6 (only the task notes go; stays: the sub-agent's review, which is step G and the same sub-agent, bringing main in, and every evidence step), 8 (the first line, exactly `` Refs #<n> (the card; nothing is built) ``: `start.py` starts no build from another), 12 (only "a test for each that failed before your fix" goes: a finding on words needs none; redo F, not G), 10 and 14 (main changed code that the card rests on: run those facts and the throwaway version again, and correct the card; stays: all) and 15 (only how `blocking` is counted; stays: the rest). If the brief cannot be done, the planner asks Ryan for less or for an end, never for more than the brief; if he picks the end, it posts `LOOP STOPPED: Ryan chose to end`, so that the challenger ends too: `How to ask Ryan` stays whole.
- **For the challenger:** `What the brief must supply` (the same); steps 1 (`<n> PLAN challenger`), 3 (its last point: not the issue yet, but A and B, before any wait), 4, 5 (fetch, then C, D, the commands and E; in later rounds only the old findings and what changed), 6 (what blocks, which is C7) and 10. The planner's brief is the comment whose id starts `brief-<n>-planner`.
- **In 15 and 10, said in the new files only, so for plans only:** a blocking point in a part that an earlier review listed as not tried counts in `blocking:`, but not when asking whether it fell; the review's first lines give their number. **In 15 and 4:** before leaving on a wait, look on the pull request and the issue for a `loop-question` with no answer after it, and add the time it was open, but not after the one who asked has left. A challenger reads nothing else there.
- **With neither a brief nor a start record, the planner stops and asks for one:** the tools need its link. #418 has to supply that link, the models and the go-ahead.
- The new files say that blocks keep `role: engineer` and `role: reviewer`, as the tools know no other, and name the phases `plan` and `plan-review`. Each says `This file is guidance`, and shows no command that approves, merges, ends a draft or starts anything. The old "Never" lists stay, and also forbid making an environment or starting a workflow.
- **The waits (W1, W2) stand only in the old files:** 6 hours for a first hand-over, for Ryan's answer, and after `ready` (steps 13 and 9 say `` 6 hours from the newest `ready` ``); 4 for every other (step 4 of `reviewer.md` says `4 hours after that`). Step 15 says `never post a stop` for a wait that ran out: leave, with a comment that `` starts `@RyxnThompson` `` if no review has said `ready`; no assignment, which is a sign of his turn. So exit code 5 in `engineer.md` ends with leaving, not a stop, and step 10 of `reviewer.md` no longer says that the engineer stops then. `launchers.md` asks for a session that lasts the build and those 6 hours. The reason: on #382 a wait that ran out posted a stop, which ends the other session too.
### The rules, each with its fixed words and its reason
| | Where | Rule | Why |
| --- | --- | --- | --- |
| P1 | `planner.md`, `Step A` | Attack the brief or issue `before you plan`; post what is wrong in `one comment on the issue` | #341's, #362's and #133's briefs held 16 must-fix faults |
| P2 | `planner.md`, `Step B` | Find the facts: what to read and run; mark each `ran`, `read` or `relayed`. `A fact that the card rests on` is one you ran, or the card says so | After #418 nobody finds them first |
| P3 | `planner.md`, `Step C` | Compare `at least three ways`; what gets worse is `a decision for Ryan` | #425: a block that fell silent was not on the card |
| P4 | `planner.md`, `Step E` | Tests: `at most 10`; each marked one `names its card line`, runs the program apart; say `what no test shows` | #360: a build could change how it is judged |
| P5 | `planner.md`, `Step F` | A `throwaway version` passes; plant `one false belief` at a time, `30 minutes` | #402: 11 got past both suites |
| P6 | `planner.md`, `Step G` | A `fresh sub-agent` lists its guesses; the description says what is `left out and why`, and what you `did not try`. A guide of `60 minutes` to the first hand-over | #332: 12 guesses. #352 against #373 |
| P7 | `planner.md`, `The card` | Only `work/<n>/card.md` and the card's tests. Above `## For the engineer`, for Ryan, 35 lines, `450 words`, `at most three decisions`, merging takes the advice; below, `never over 50`; `Start: when merged`, `Merge: Ryan`, `loop-build`, `Refs #<n> (the card; nothing is built)` | He reads on a phone; #392's code reads those lines |
| P8 | `planner.md`, `The card` | What `an earlier card promised`: name each test, why, and `its new expected answer`. A split's `first-line` `` starts `Refs` `` | Ryan, 24 December, 01:20 |
| C1 | `challenger.md`, `Step A` | Say that you started, in `one comment on the issue` | 23 December: two loops thought to run had not started |
| C2 | `challenger.md`, `Step B` | Before the issue and the plan, `your own list`, `at least twelve` | #411 and #425: it found the blocking point |
| C3 | `challenger.md`, `Step C` | `Read it cold`; list `where you would have to guess`, before the description | #332; this is the dry run of a card, before he merges |
| C4 | `challenger.md`, `Step D` | Then the issue and the planner's brief: `every item of the issue` is covered or named | A silent loss |
| C5 | `challenger.md`, `Step E` | Build it `from the card alone`; `careless versions`, `30 minutes`; the start lines; can Ryan judge it | #412, #425. #402's took 1 hour 49 |
| C6 | `challenger.md`, `The work` | A guide of `45 minutes` to a first review, without the commands of step 5; `ready` is `never given for want of time` | #402's review took over two hours |
| C7 | `challenger.md`, `Blocking means` | All of: a "must never" line or a claim that you made fail; what gets worse and is not named; `a guess left open` that a user could notice; a test that fails `for the wrong reason`, or is said to show more than it does; a clash with a decision of Ryan's; a right gained; guidance called a control; a file outside the two; an item of the issue not covered or named; a wrong start; a part Ryan cannot judge; and what steps 5 and 6 of `reviewer.md` call blocking | What the six pairs of briefs block on |
| E1 | `engineer.md`, `Step 5` | Never edit `the tests of the card you build`, but its marks; an earlier card's only as listed. Split, `never for squeezing`. `One false belief for each` "must never" line a test can show | Ryan, 24 December, 01:20; #395; #402 |
| E2 | `engineer.md`, `Step 6` | A `fresh sub-agent` does the self-review skill, unless the brief says it is `not work on controls`. Main changed a file of yours: `read that change's card or issue` | Ryan, 23 December, 15:57; 24 December, 01:20 |
| R1 | `reviewer.md`, `Step 5` | Compare `every edit to an earlier card's test` with the card's list; any other blocks. Name the three functions `hardest to follow`. Planted faults `30 minutes`, then list what you did not try | The same; #395; #402 |
| B1 | Both old files, `When a command is refused` | `A post that is refused` under both repository names: no other route, and no `LOOP STOPPED`, which is a post too; say so in the session, end. A command Clerk blocks by mistake: `if it only reads, leave it out`, put it under `false-blocks:`, carry on | #368: a review that was not posted, seen by nobody for hours |
### The short brief
- Each new file holds one form, in one `text` fence: the id `brief-<n>-planner-r0-<date>-<time>` in bold (or `challenger`), who said go ahead; `PLANNER: issue #<n>, the card`; `Instructions: tools/loop/planner.md on main`; `Models: `, the build's too; then `##` parts, none left out. The challenger's lines are the same with `CHALLENGER:` and `challenger.md`. It needs no `Brief:` line, as Ryan's message holds that link, and no sizes, which are in P7. Planner: Goal; Decided, and not to be reopened; Known; To settle; Limits; Must never happen. Challenger: Goal, and the worst result; Read for your own list; Look hard at; Limits.
- **Aim for 500 words and 300.** The trial: #423 gave 507 and 270, #427 469 and 265. #425's blocking point came from the challenger's own list, which the form keeps; #429 has no review yet, so that is not known.
### Before you hand over
- **Do both dry runs again, on your files:** for each role a fresh sub-agent gets its two files, one short brief written from an issue, and the repository. It lists each guess and each clash, each row of a table where it cannot tell what stays, and each sentence that takes a rule back or gives a right, which no test sees. It writes nothing on GitHub. Fix, and repeat once. Put the counts and what you left in the description. Mine, planner and challenger: 14 and 13 points, then 9 and 12, of which 8 and 5, then 3 and 7, mattered. A third for the planner, after the review: 3 faults that mattered. The last are fixed here and not run again.
- `python3 tests/test_card_367.py <merge base>` prints every sentence that an old file lost. List each with a reason; most will be a changed wait. The tests of #372, #382, #410 and `test_loop_wait.py` read these files and pass as they are.
- **Running loops:** a session reads the version it unpacked at its start; one that is carried on later unpacks the new. Both hold every step under its number, so a pair with one of each still meets; an old engineer has not seen the new blocking rule R1, so its reviewer names it and lets it answer. Plans under way keep their long brief, which wins there. The first plan from a short brief starts after this merges; count its guesses on #367.
- **Known:** ran on `e4bb9b8`: every count above, the guard's pattern on both ids, my version against the tests. Read: the rest. All tests run on Windows.
