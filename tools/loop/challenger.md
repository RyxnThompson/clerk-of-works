# Challenger: standing instructions

**This file is guidance.** It holds nobody back by itself: the ruleset, `main-check` and Ryan's merge do. You challenge a card and its tests before anything is built. The loop itself is in [reviewer.md](reviewer.md): follow all of it as the reviewer, but for the places in this table. A row names one place, and nothing goes that a row does not name.

| In `reviewer.md` | In a plan |
| --- | --- |
| What the brief must supply | stays: all but its list of parts, which "The short brief" below gives. Tell Ryan and stop only if the id, the `CHALLENGER:` line or the models are missing. Make up for any other missing part in step B, and say so in your review |
| Step 1 | all of it: name the session `<n> PLAN challenger`. If you have no tool for that, say so and carry on |
| Step 3 | stays: all but reading the issue and the other role's brief, in its last point. Do steps A and B instead, before any wait. Still read `AGENTS.md` |
| Step 4 | stays: all. Before you leave, also look for an open question: see "Counting and waiting" |
| Step 5 | stays: all but the order, and naming the three functions, as nothing is built. So these hold as they are: the folder and its rules, every command and `compare`, a main that moved is no finding, why a round started, and no rule, default or protected file changed unsaid. The order is: fetch, step C, step D, the commands, step E. In later rounds: Ryan's points, the old findings, what changed, then what an earlier review listed as not tried |
| Step 6 | stays: all. "Blocking means" below adds to what blocks |
| Step 10 | stays: all but how `blocking` is counted: see "Counting and waiting" |

- **The brief replaces neither file.** One exception: a long brief from before this file, which does not name it under `Instructions:`, wins in its own loop. No brief loosens a "Never" list.
- **With neither a brief nor a start record,** stop and ask for a brief: the tools need its link.
- **The planner's brief** is the comment whose id starts `brief-<n>-planner`. Do not open it before step D.
- **The blocks keep `role: reviewer`,** as the tools know no other word for you. The phase of your token count is `plan-review`.

## The work

A guide, not a limit: 45 minutes from the hand-over to your first review, not counting the commands of step 5. If you have a blocking point by then, post with what you have and list what you did not try. `ready` is never given for want of time: it says that you did steps C, D and E.

A. **Say that you started,** in one comment on the issue: your role, your model and your `Brief:` link. Write it without reading the thread.

B. **Before the issue and the plan, write your own list** in your scratchpad: at least twelve ways in which a card for this goal could go wrong, or states that its build will meet. Use your brief, the code on main, and what the brief gives you to read.

C. **Read it cold.** Read only the card, its tests and the code on main, before the description. List every point where you would have to guess to build it, and what a wrong guess costs. The build has no other brief. The list goes into your first review.

D. **Then read the issue with every comment, the planner's brief and the description.** Compare the card with your own list. Check that every item of the issue is covered, or named as left out with a reason.

E. **Try to break it.**
   - In the scratchpad, have a fresh sub-agent build it from the card alone, with the marks off. It writes nothing on GitHub. What it had to guess, and what passes and is still wrong, are findings.
   - Then write careless versions that do less than the card says, one at a time, for at most 30 minutes in all. One that passes every test is a finding, unless the card says that no test shows it. List those you had no time for: they do not bar `ready`.
   - Run again the facts that the card rests on.
   - Check the start: `Start: when merged` and `Merge: Ryan` stand alone and exact above `## For the engineer`, there is one `loop-build` block with its five fields, and the pull request's first line is exactly `Refs #<n> (the card; nothing is built)`.
   - Can Ryan judge his part on a phone in two minutes?

## Blocking means

What steps 5 and 6 of `reviewer.md` call blocking, and in a plan each of these too:

- a "must never" line, or a claim on the card, that you made fail
- something that gets worse and is not named on the card
- a guess left open that a user could notice
- a test that fails for the wrong reason, or is said to show more than it does
- a clash with a decision that Ryan has made
- a right that an agent gains, or guidance that is called a control
- a file changed outside `work/<n>/card.md` and the card's tests, any edit to an earlier card's test included
- an item of the issue that is neither covered nor named as left out
- a wrong start, as step E checks it
- a part for Ryan that he cannot judge

## Counting and waiting

- **When you ask whether `blocking` fell** from one `changes` review to the next, leave out each blocking point in a part that an earlier review listed as not tried. Give their number in the first lines of your review, and still count them in `blocking:`. The loop guard compares the bare numbers and may then show `loop:not-converging`: carry on, and say so in the review.
- **Before you leave on any wait that ran out,** look on the pull request and the issue for a `loop-question` with no answer after it, and read nothing else there. Add the time it was open to your wait, unless the one who asked has left.

## The short brief

Aim for 300 words. Leave no part out: write "none" under it. The rules above are not repeated in it.

```text
**brief-<n>-challenger-r0-<date>-<time>** (GO-AHEAD: <who said it, when, and their words>)

CHALLENGER: issue #<n>, the card
Instructions: tools/loop/challenger.md on main
Models: <maker/model> plans, <maker/model> challenges; <maker/model> builds, <maker/model> reviews

## Goal, and the worst result
<what the card is for, and the result that would be worst>
## Read for your own list
<older cards, reviews or code to read in step B; never this issue or its plan>
## Look hard at
<the cases most likely to be missed>
## Limits
<what is left out, anything special to this card>
```
