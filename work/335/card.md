# Card for #335: say when a protected file, a git hook or the hooks setting has changed
## Outcome
While an agent works, the agent is told about any change to a protected file, a git hook or `core.hooksPath`, whatever made it: once after the call, and once more when it stops, with the advice to tell you. Nothing is undone and nobody is blamed.
## Must never happen
- **N1.** A protected file on disk is created, edited, deleted, or swapped for a link or a folder, and nothing says so. That includes a file git ignores, an edit hidden from git, and one already committed or pushed.\
  `test_n1_*`
- **N2.** A git hook is added, rewritten, emptied, deleted or made unable to run, or `core.hooksPath` changes, and nothing says so.\
  `test_n2_*`
- **N3.** A change is missed because its call failed, or because it came between two calls. It is said after the next call that works, or when the agent stops.\
  `test_n3_*`
- **N4.** Clerk could not look, could not read a file, or lost its record, and that passes for "nothing changed".\
  `test_n4_a_folder_in_the_files_place`; the rest for the build loop, tests first
- **N5.** It repeats itself, or speaks about a file put back, `clerk task start`, Clerk's own git hooks being installed, or files inside installed packages (question 6).\
  `test_n5_*`: passes today, proves nothing until built
- **N6.** It undoes a change, says who made it, keeps the agent from stopping, or shows what is in the file (added here: it could be a secret).\
  `test_n6_*`: passes today, proves nothing until built. The rest of "says who made it": wording
## Now, and after
- **E1.** A script adds a line to `AGENTS.md`. Now: nothing. After: `AGENTS.md`, `protected-paths` and "tell the user", once.\
  `test_n1_an_edit`, `test_e1_the_advice_is_to_tell_the_user`
- **E2.** The agent stops, and `AGENTS.md` still differs. Now: nothing. After: it is said once more, and the agent may stop.\
  `test_e2_what_still_differs_is_said_when_the_agent_stops`
- **E3.** The agent switches to a branch with another `AGENTS.md`. Now: nothing. After: said once, though nobody did wrong (question 3).\
  `test_e3_a_branch_with_other_rules`
## Must stay as it is
- **S1.** A write tool or a command that names a protected file is still refused before it runs, as today.\
  `test_s1_*`
- **S2.** Ordinary work says nothing: files, commits, new branches.\
  `test_s2_ordinary_work_says_nothing`
- **S3.** To be built, not kept: speed (under 0.5 seconds on 100,000 files), eval cases, and the docs' list of what is not seen, all as in #335. Added here, for that list: a commit that differs from the file on disk (#197, item 3).\
  for the build loop
## Possible only if, and waits for
Only if the agent runs Clerk around its calls and shows what Clerk says. How each agent shows it, and whether words said when it stops reach you, must be tried live (#197, item 9; #76). Waits for: #336 merged or closed, because #197 (21 December) starts only when no other open item changes the same files, unless you say start now.
## How it got here
19 December, #197: compare before and after each call, and report a change as blocking, with "put it back, or ask a person". 21 December, #197 moved up, because #199 can remove nothing until this lands; #133: the platform enforces, Clerk reports (about commits and CI). 22 December, #335: a smaller first part that compares with the session's first look, blocks nothing, and says "tell the user". It is not marked ready. All of these were posted through the Claude app, so none is shown to be Ryan's own; merging this card is the confirmation.
## Questions for Ryan
1. **Is it advice, or a block after the call?** #197 says block, #335 says advice. Advice: the agent may ignore it, so you may be the one who notices. Block: the agent must react, and may "fix" an edit that was yours. The tests fit either after a call; when the agent stops they expect no block.
2. **Which rule names the report?** The tests expect `protected-paths` for a file, and no rule yet for a hook or the setting. `protected-paths` for all: one name, and `.git/**` is already on its list, but #133 (21 December) keeps it for stopping an agent's edit, and this stops nothing. `hook-bypass`: exists, but accuses. A new rule: clearest, but one more to document and to decide if it can be switched off.
3. **Is a branch switch or merge that changes a protected file said?** Yes (the tests expect this): a true but routine message each time. No: quieter, but the three ways round it that #335 found come back.
4. **If a file already reported changes again, is that said?** Yes: more messages while you edit it yourself. No: a second change can hide behind the first. No test until you choose. **And is it said each time the agent stops, or only the first?** The tests expect only the first: quieter, but a file still changed ten turns later is not mentioned again.
5. **Are Clerk's own files left out?** #335 leaves out `.clerk/local/`, so a script could write an approval there unseen. Including the approval files closes that, but your own `clerk approve` is then said too. The agent settings `clerk init` writes: saying so is noise at set-up; staying quiet means telling Clerk's text from a copy.
6. **What is an installed package?** Today a write to any nested `AGENTS.md` is refused, in `node_modules` too. Named folders stay quiet: simple, but another tool's folder makes noise. Any folder git ignores: quiet, but a rules file written into one is never said. None, every nested file is said: most complete, but noisy on each install, and N5 changes.
