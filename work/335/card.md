# Card for #335: say when a protected file, a git hook or the hooks setting has changed
## Outcome
While an agent works, you are told once about any change to a protected file, a git hook or `core.hooksPath`, whatever made it. Nothing is undone and nobody is blamed.
## Must never happen
- **N1.** A protected file on disk is edited, deleted or swapped for a link, and nothing says so. That includes a file git ignores, an edit hidden from git, and one already committed or pushed.\
  `test_n1_*` (10 tests)
- **N2.** A git hook is emptied, deleted or made unable to run, or `core.hooksPath` changes, and nothing says so.\
  `test_n2_*` (4 tests)
- **N3.** A change is missed because its call failed, or because it came between two calls. It is said after the next call that works, or at the end.\
  `test_n3_*` (3 tests)
- **N4.** Clerk could not look, could not read a file, or lost its record, and that passes for "nothing changed".\
  for the build loop
- **N5.** It repeats itself, or speaks about a file put back, `clerk task start`, Clerk's own git hooks being installed, or files inside installed packages.\
  `test_n5_*` (5 tests): passes today, proves nothing until built
- **N6.** It undoes a change, says who made it, keeps the agent from stopping, or shows what is in the file (added here: it could be a secret).\
  `test_n6_*` (4 tests): passes today, proves nothing until built. The rest of "says who made it": wording
## Now, and after
- **E1.** A script adds a line to `AGENTS.md`. Now: nothing. After: `AGENTS.md`, `protected-paths` and "tell the user", once.\
  `test_n1_an_edit`, `test_e1_the_advice_is_to_tell_the_user`
- **E2.** The agent stops, and `AGENTS.md` still differs. Now: nothing. After: it is said once more, and the agent may stop.\
  `test_e2_what_still_differs_is_said_at_the_end`
- **E3.** The agent switches to a branch with another `AGENTS.md`. Now: nothing. After: said once, though nobody did wrong (question 3).\
  `test_e3_a_branch_with_other_rules`
## Must stay as it is
- **S1.** A write tool or a command that names a protected file is still refused before it runs, as today.\
  `test_s1_*` (2 tests)
- **S2.** Ordinary work says nothing: files, commits, new branches.\
  `test_s2_ordinary_work_says_nothing`
- **S3.** Calls stay quick: under 0.5 seconds on 100,000 files, measured. Evals run a real command between the two hooks. The docs say what is not seen: a change undone within one call, Clerk's hooks or launcher switched off, files outside the repository, the network, `.clerk/local/`, and (added here) a commit that differs from the file on disk (#197, item 3).\
  for the build loop
## Possible only if, and waits for
Only if the agent runs Clerk around its calls and shows what Clerk says. How each agent shows it, and whether words said at the end reach you, must be tried live (#197, item 9; #76). Waits for: nothing. Pull request #336 edits the same file, so the second to merge must fit the first.
## How it got here
19 December, #197: compare before and after each call, and report a change as blocking, with "put it back, or ask a person". 21 December, #197 moved up, because #199 can remove nothing until this lands; #133: the platform enforces, Clerk reports (about commits and CI). 22 December, #335: a smaller first part that compares with the session's first look, blocks nothing, and says "tell the user". It is not marked ready. All of these were posted through the Claude app, so none is shown to be Ryan's own; merging this card is the confirmation.
## Questions for Ryan
1. **Is it advice, or a block after the call?** #197 says block, #335 says advice. Advice: the agent may ignore it, so you may be the one who notices. Block: the agent must react, and may "fix" an edit that was yours. The tests fit either after a call; at the end they expect no block.
2. **Which rule names a git hook or the setting?** `protected-paths`: one name, and `.git/**` is already on its list, but its text speaks of agents editing. `hook-bypass`: exists, but accuses. A new rule: clearest, but one more to document and to decide if it can be switched off.
3. **Is a branch switch or merge that changes a protected file said?** Yes (the tests expect this): a true but routine message each time. No: quieter, but the three ways round it that #335 found come back.
4. **If a file already reported changes again, is that said?** Yes: more messages while you edit it yourself. No, only at the end: a second change can hide behind the first. No test until you choose.
5. **Are Clerk's own files left out?** #335 leaves out `.clerk/local/`, so a script could write an approval there unseen. Including the approval files closes that, but your own `clerk approve` is then said too. The agent settings `clerk init` writes: saying so is noise at set-up; staying quiet means telling Clerk's text from a copy.
