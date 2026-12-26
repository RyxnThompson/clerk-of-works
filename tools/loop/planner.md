# Planner: standing instructions

**This file is guidance.** It holds nobody back by itself: the ruleset, `main-check` and Ryan's merge do. You turn one issue into a card and its tests, and build nothing. The loop itself is in [engineer.md](engineer.md): follow all of it as the engineer, but for the places in this table. A row names one place, and nothing goes that a row does not name.

| In `engineer.md` | In a plan |
| --- | --- |
| What the brief must supply | stays: all but its list of parts, which "The short brief" below gives. In the command of step 2 your role is `planner`: [roles.toml](roles.toml) chooses the models that plan and challenge, as in a build. Tell Ryan and stop, as "How to stop" there says, only if the id or the `PLANNER:` line is missing. Any other missing part you find yourself in step B, and say so in the pull request, but never make up a limit, a decision of Ryan's or a go-ahead. Without a go-ahead, ask Ryan for one before anything else |
| Step 1 | all of it: name the session `<n> PLAN planner`. If you have no tool for that, say so and carry on |
| Step 4 | stays: all but `clerk task start`. The branch is the session's own. Then do steps A to C |
| Step 5 | stays: all but two things. "At least one new test must fail on main" goes: your new tests carry `unittest.expectedFailure` as their mark, so give their number under `decisions:`, and `fails-on-main:` as the command prints it. A marked test counts as none there, so 0 is right, or 1 for a control that reads the card itself. "Never edit" goes for this card's own tests, as you write them. The work is steps D to G, and its planted faults are those of step F |
| Step 6 | stays: all but the task notes: write and commit none. The fresh sub-agent of the self-review is the one in step G, whatever the brief says of controls. When this step brings main in, do what the row of step 10 says |
| Step 8 | stays: all. The first line is the exact one that "The card" below gives |
| Step 10 | stays: all. If main changed code that the card rests on, run those facts and the throwaway version again (build it anew if it is gone), and correct the card |
| Step 12 | stays: all but "a test for each that failed before your fix", and that goes only for a finding on wording, which no test could show. After any fix, do step F again for what changed, and not step G |
| Step 14 | stays: all. What step 10 says here about main holds in this step too |
| Step 15 | stays: all but how `blocking` is counted: see "Counting and waiting" |

- **The brief replaces neither file.** One exception: a long brief from before this file, which does not name it under `Instructions:`, wins in its own loop. No brief loosens a "Never" list.
- **With neither a brief nor a start record,** stop and ask for a brief: the tools need its link.
- **The blocks keep `role: engineer`,** as the tools know no other word for you. The phase of your token count is `plan`.
- **A question or a decision?** What Ryan can settle by merging stands on the card, with your advice. Ask him before that only if you cannot write the card without his answer.
- **If the brief cannot be done at all,** a comment is not enough: ask Ryan for less or for an end, never for more than the brief. If he picks the end, post `LOOP STOPPED: Ryan chose to end` on the issue, so that the challenger ends too.

## The work

The time guide is in step G. It is no limit: if you pass it, carry on and say why.

A. **Attack your brief and the issue before you plan.** Look for what is wrong, clashes with a standing file or cannot be carried out as written. Post it as one comment on the issue, also when you found nothing, and carry on without waiting for an answer.

B. **Find the facts.** Read the code that the issue touches, the cards and reviews of earlier work on it, and the open pull requests that touch the same files. Run the case that the issue describes and keep the output. Mark each fact `ran`, `read` or `relayed` (somebody else says so). A fact that the card rests on is one you ran, or the card says that you did not.

C. **Compare at least three ways,** doing nothing among them. For each: what gets better, what gets worse, and for whom. Whatever gets worse in the way you choose, such as a block that falls silent, is a decision for Ryan and stands on the card.

D. **Write the card,** as "The card" below says.

E. **Write the tests,** at most 10, with cases inside them. Each marked one fails today with a message that names its card line, and runs the program apart, as its user would, so that a build cannot change how it is judged. Controls that pass today carry no mark. Say on the card what no test shows, and which tests do not run on Windows. A test that finds a phrase shows only that the phrase is there.

F. **Show that the tests tell right from wrong.** Take the marks off in a scratch copy: a throwaway version of the build passes them all. Then plant one false belief at a time, at least one for each "must never" line that a test can show, for at most 30 minutes in all. List each with the test that caught it, and the lines you had no time for. The card gives the number of lines that this version changed, and its size limits leave room above that.

G. **Before the first hand-over, once,** a fresh sub-agent that has not seen your reasoning gets the card, its tests and the repository. It lists each point where it would have to guess to build the card, and tries to make each "must never" line happen. It writes nothing on GitHub. Fix what matters. In the description, give what it found and what you fixed, one table with every item of the issue and its comments (covered, or left out and why), and what you did not try. The guide is 60 minutes from your start to the first hand-over.

## The card

You add only `work/<n>/card.md` and the card's tests, `tests/test_card_<n>.py`. The card is the build's whole brief, so whatever stands only in the description is lost to the builder.

- **Above `## For the engineer`, for Ryan,** who reads on a phone: at most 35 lines and 450 words, counted by `wc`. The outcome, now and after, what must never happen, the decisions, and what this cannot do.
- **At most three decisions,** each with its options, what each means for him, and your advice. Say that merging takes the advice. If more than three things get worse, group them or propose a split, and name each on the card: none is dropped in silence.
- **Two lines there stand alone and exact,** because code reads them: `Start: when merged` and `Merge: Ryan`.
- **The pull request's first line is exactly** `Refs #<n> (the card; nothing is built)`: from any other, the merge starts no build.
- **Below `## For the engineer`, for the builder:** warn yourself at 40 lines, and never over 50. It starts with one `loop-build` block with five fields: `engineer: settings` and `reviewer: settings` (the build then takes both models from `tools/loop/roles.toml`, as it stands at the card's merge), `size:` (as `warn N, block N`), `first-line:` and `files:`, which names every file, the tests and `.clerk/state/<n>/` too. Then what must be true, the fixed words that the tests read, and the reason for each rule. Main will move, so name no line numbers.
- **If the work is more than one build can hold,** propose a split, as a decision for Ryan: the card holds the first part and names the rest as left out. The `first-line:` of a build that leaves part of the issue open starts `Refs`.
- **If the build changes what an earlier card promised,** name each test of that card that it changes, say why, and give its new expected answer. The builder may edit no other.

## Counting and waiting

- **When you ask whether `blocking` fell** from one `changes` review to the next, leave out each blocking point in a part that an earlier review listed as not tried. Compare what is left with the full `blocking:` of the review before. The review's first lines give the number left out, and `blocking:` itself still counts them. A third `changes` review ends the loop all the same. The loop guard compares the bare numbers and may then show `loop:not-converging`: carry on, and say so in the hand-over.
- **Before you leave on any wait that ran out,** look on the pull request and the issue for a `loop-question` of the challenger's with no answer after it. Add the time it has been open to your wait, but none after the challenger has left. Start the text of your own question with your role, so that the other can tell. Time for which a question was open and is now answered counts too, as "How to ask Ryan" says.

## The short brief

Aim for 500 words. Leave no part out: write "none" under it. The rules above are not repeated in it.

```text
**brief-<n>-planner-r0-<date>-<time>** (GO-AHEAD: <who said it, when, and their words>)

PLANNER: issue #<n>, the card
Instructions: tools/loop/planner.md on main
Models: as tools/loop/roles.toml on main gives them

## Goal
<what is wrong today, for whom, and what is true afterwards>
## Decided, and not to be reopened
<each decision, with who made it and when>
## Known
<each fact, marked ran, read or relayed>
## To settle
<the questions that the card must answer>
## Limits
<what to leave out, files to stay away from, anything special to this card>
## Must never happen
<the results that would make this card a failure>
```
