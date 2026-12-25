# Card for #398: you are told when a build changes a file its card does not name
**Outcome.** `main-check` compares each agent's pull request with the card it names, as main has it. The check's title starts with the answer and the card's number. A file outside the card waits for you, by name.

Start: when merged
Merge: Ryan
## What you will see first in the title
| Words | Meaning | Waits for you |
| --- | --- | --- |
| `card #368 names every file` | It kept to its card | No |
| `OUTSIDE CARD #368 (2 files)` | The summary names them first | Yes |
| `CARD CHANGED (#368 before, #341 now)` | The same commit was compared with another card before | Yes |
| `no card to compare with (…)` | It names none or two, or that card has no list | Yes |
| `only the card of #398` | A planning pull request | No |

**Your glance:** is that number the one you expect? The summary gives the card's heading too. A pull request you opened is not compared, even if an agent pushes to it.
## Must never happen
- **N1.** A build changes a file outside its card, in any way, and you are not told. `test_n1_*`
- **N2.** The build supplies the list. It comes from main's card. `test_n2_*`
- **N3.** The build picks the card and you are not shown which, or your approval counts for a card you were not shown. `test_n3_*`
- **N4.** No card, or one that cannot be read, counts as "nothing outside". `test_n4_*`
- **N5.** Honest work waits for no gain. `test_n5_*`
## Decisions for Ryan
1. **An agent's pull request with no card to compare with?** (a) It waits. Of the 20 merged up to #403, 9 had none, and 8 waited anyway. The ninth, #366, was planning, with test data. **Advice: a.** (b) It only says so. Then naming no card is the way round.
2. **A file outside the card?** (a) It waits, and your approval of that commit lets it in. If a card forgot a file, the build asks you first. **Advice: a.** (b) It is refused: take the file out, or merge a new card. Slower now, but right once builds merge themselves.
3. **A card whose list grew, in a pull request of its own?** (a) The title adds `whose list grew`, and stays green: you approve that pull request anyway. **Advice: a.** (b) It waits too.

**Merging takes the advice in all three.**
## What this cannot do
- **Stop a build that names a wrong card which happens to list its files.** You see only the number and heading.
- **Notice an edited description at once.** It looks again at each review, so also when you approve. Let it finish before you merge.
- **Judge what is inside a file.**
- **Look behind a folder.** `docs/how-to/` allows all in it, and the summary says how many. A whole top folder, such as `tools/`, or a pattern makes the list unusable.
## By hand, after the build merges
One small pull request of yours turns it on, then a trial. Both are at the end.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 350, block 420
first-line: Refs #398 (the build; the trial on GitHub follows)
files: tools/main_check/cards.py, tools/main_check/change.py, tools/main_check/github.py, tools/main_check/rule.py, tools/main_check/settings.py, tools/main_check/README.md, tests/test_main_check.py, tests/test_card_398.py, .clerk/state/398/
```
Size counts source and documents, never tests. My trial version was 297 changed lines of code, and I expect about 35 of README. If it would pass 420, ask for a split; never join lines to fit. In `tests/test_card_398.py` only the marks come off. Any other file: stop and ask. `config.toml` is Ryan's to change, so the build merges switched off. Names of people, accounts and products go in settings, never in code. Structure, and words after the fixed ones, are yours; list anything this card does not say. If main has changed by then, what is written here must be true, wherever the code now sits.
### Two parts
- **For any project:** the files of a change, from git with renames off, against a list. A moved file is one deleted and one added; a mode, a link, a submodule or another letter case is a change to that path. `change.py` gives them already.
- **Only for a project with cards:** which card, and its list. It is a new file, `cards.py`, behind an optional table of the settings, `[cards]`: `card` (a path with `{issue}`), `own` (path patterns with `{issue}`: all that a planning pull request may hold) and `block` (the name of the fenced block with the list). Without that table every answer, record and request is as today. A table that lacks a name, or holds an unknown or empty one, or a `card` without `{issue}`, is a Trouble. Import nothing from `tools/loop/` or `tools/loop_guard/`: `main-check` must work without them.
### The rule, within step 5 of the first card (`git show 51f30a4:work/364/card.md`)
Steps 1 to 4 stay, so `refused:`, `could not judge:` and `nothing posted:` come first and say nothing of cards. Then, for each open pull request of this commit:
1. **Opened by someone in `people`:** not compared. The summary has a line that starts `Not compared with a card`; the title is as today. It does not free another pull request of the same commit.
2. **It changes the card of exactly one issue, and every file fits `own` for that issue:** `only the card of #<n>`. Judge this by the files, never by the description. If main has that card and the new list has an entry that main's lacks, add `, whose list grew`, with one summary line for each: ``- new on the list: `<entry>` ``. If the card is deleted, or has no block or no usable list, add `, whose list cannot be used` in its place. Neither waits.
3. **Otherwise the card is the one issue number in the description's first line:** `#` and up to 9 digits (0 to 9 only, whatever follows them), not starting with 0, and no letter, digit, `/` or `&` before the `#`. The same number twice is one. No other line counts. Read the card from `--main`, never from the change. The reasons in `no card to compare with (<reason>)` are: `the first line names none`, `the first line names more than one`, `#<n> has none`, `#<n> has no list`, `#<n>'s list cannot be used`.
4. **The list** is the one `files:` line of the one block, split at commas. Read `\r\n` as `\n`. A fence starts at the first character of its line, with three or more backticks, and ends at a line of at least as many and nothing else. The block is the fence with the name in `block` after them. Inside any other fence nothing counts. Lines are not stripped; entries are. `cannot be used`: any line, inside a fence or not, that, after any spaces, `>` and list marks (`-`, `*`, `+`, `1.`, `1)`), starts with `<` or `~~~`, or with three backticks that are not its first characters; a line that starts with three backticks and ends in a space of any kind, or has another backtick after its first run; a `\r` without `\n`; a byte order mark. Each can hide a block from a reader, or show one that is not read, often because GitHub ends a fence where we do not. Also two blocks, no `files:` line or two, no closing fence, or any entry that is empty, holds `*`, `?`, `[`, `]` or `\`, starts with `/`, has a part that is empty, `.` or `..`, or is a folder only one deep. One bad entry spoils the list. `has no list` is only for a card with no block and no such line. An entry is an exact path, or a folder that ends in `/`. Nothing is allowed unless listed, task notes included.
5. **Compare.** `card #<n> names every file`, or `OUTSIDE CARD #<n> (1 file)`, `(2 files)`. The summary has ``Compared with card #<n>, as main has it: `<its first line that is not blank>` ``, then ``- outside card #<n>: `<path>` (<how>)`` for each, then ``- on card #<n> by its folder `<folder>`: 3 files``, one line for each folder that let a file in. Quote paths and headings as `quoted` does.
- **The title** is the answer, then the card's words, then `; ` and today's words, if there are any. Several pull requests: their words joined with `; `, each once. The card's lines come before the other files in the summary. `OUTSIDE`, `CARD CHANGED` and `no card` wait and are decided like the other kinds; a pass after a decision keeps their words, and says `<who> decided on the card`, then the other kinds.
- **The record.** `external_id` still starts `jobs passed at <main>`, and now also says which card or cards were compared, before any tick. Points 1 and 2 compare nothing, so they record nothing more and are never `CARD CHANGED`. **An approval** counts only if, going back from it through our checks, one that waited comes before any that recorded other cards. **A tick** counts, and is recorded, only if our newest check on this commit and main before that run recorded the same ones, or there was none; later looks then keep it, while the cards stay the same. If any one check of ours on this commit and main recorded cards, and a card compared now is not among that check's, the words start `CARD CHANGED (<before> before, <now> now)`, with `#<n>` or `no card`, and it waits. This lasts as long as the commit: a later look says it again, a full run too, and only a decision clears it. Closing one of two pull requests changes nothing. So a full run now reads our earlier checks too, but still no reviews. An older record, with no card in it, shows that the jobs passed and nothing else.
- **Could not be read** is a Trouble, so `could not judge:`: git fails, the card's text is missing, the card, on main or in a planning pull request, is no ordinary file, or the card's lines pass the length a check can hold. A card that is not there at all is `#<n> has none`.
### Known, and how
- **The 20 pull requests merged up to #403,** run through my trial version on 24 December: 3 `names every file` (#397, #402, #403), 4 `only the card` (#380, #383, #392, #396), 4 of Ryan's own, 9 `no card`. Only #366 would newly wait. The ruleset's "up to date" setting makes sure that main's newest card is the one compared; this rests on it.
- **Naming the wrong card:** #402 as #364 gives `OUTSIDE CARD #364 (15 files)`, and #403 as #368 gives 7. A build changes its own `tests/test_card_<n>.py`, which no other card lists.
- **Other ways to learn the card, each worse:** the branch's name, or the task notes, are the build's own words too, and nobody reads them; any card that lists all the files hides which was used; the loop's start record ties this to the loop, and any agent can write one. All tests run on Windows. One passes today and has no mark: `test_n5_a_project_whose_settings_name_no_cards_*`.
### The README says
What each title means, the settings, all of "What this cannot do", that a first tick counts before any file or card was named (as today), and Ryan's steps:
1. **Turn it on,** in one pull request of yours. Add these four lines at the end of `tools/main_check/config.toml`: `[cards]`, `card = "work/{issue}/card.md"`, `own = ["work/{issue}/card.md", "tests/test_card_{issue}.py"]`, `block = "loop-build"`. Run `main-check` by hand on it, with the tick. *Undo:* revert it.
2. **Try it.** Ask an agent for two pull requests whose first line is `Refs #398 (a trial)`. One adds a line to `.clerk/state/398/progress.md`: `passes: card #398 names every file; …`. The other also changes a word in the main `README.md`: `waiting for a person: OUTSIDE CARD #398 (1 file)`. Then have it change that first line to `Refs #368`, and review it with a comment: `CARD CHANGED (#398 before, #368 now)`. *Undo:* close both unmerged and delete their branches. If you see anything else, do step 1's undo and tell the planner.
