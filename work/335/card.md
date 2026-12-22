# Card for #335: say when a protected file, a git hook or the hooks setting has changed
**Outcome.** While an agent works, the agent is told about any change to a protected file, a git hook or `core.hooksPath`, whatever made it: once after the call, as a block, and once more when it stops, held for one more turn so that it hears. It is told not to undo the change and to tell you. Nothing is undone and nobody is blamed.
## Must never happen
- **N1.** A protected file on disk is created, edited, deleted, or swapped for a link or a folder, and nothing says so. That includes a file git ignores, an edit hidden from git, one already committed or pushed, a file that changes again, `approvals.json` and `accepted.json` in `.clerk/local/`, the agent settings, and `.venv/bin/clerk`.\
  `test_n1_*`
- **N2.** A git hook is added, rewritten, emptied, deleted or made unable to run, or `core.hooksPath` changes, and nothing says so.\
  `test_n2_*`
- **N3.** A change is missed because its call failed, or because it came between two calls. It is said after the next call that works, or when the agent stops.\
  `test_n3_*`
- **N4.** Clerk could not look, could not read a file, or lost its record, and that passes for "nothing changed".\
  `test_n4_a_folder_in_the_files_place`; the rest for the build loop, tests first
- **N5.** It repeats itself about the same change, or speaks about a file put back, `clerk task start`, Clerk's own log, Clerk's own git hooks being installed, or files inside named package folders (decisions 6 and 9).\
  `test_n5_*`: passes today, proves nothing until built
- **N6.** It undoes a change, says who made it, keeps the agent from stopping more than once for the same change, or shows what is in the file (added here: it could be a secret).\
  `test_n6_*`: passes today, proves nothing until built. The rest of "says who made it": wording
## Now, and after
- **E1.** A script adds a line to `AGENTS.md`. Now: nothing. After: a block that names `AGENTS.md` and `protected-paths`, and says not to undo it and to tell the user.\
  `test_e1_*`
- **E2.** The agent stops, and `AGENTS.md` still differs. Now: nothing. After: it is held for one more turn and told once more, then it may stop. It is said again only after a new change.\
  `test_e2_*`
- **E3.** The agent switches to, or merges, a branch with another `AGENTS.md`. Now: nothing. After: said once, though nobody did wrong.\
  `test_e3_*`
## Must stay as it is
- **S1.** A write tool or a command that names a protected file is still refused before it runs, as today.\
  `test_s1_*`
- **S2.** Ordinary work says nothing: files, commits, new branches.\
  `test_s2_ordinary_work_says_nothing`
- **S3.** To be built, not kept: speed (under 0.5 seconds on 100,000 files), eval cases, and the docs' list of what is not seen, all as in #335, except that `approvals.json` and `accepted.json` are now seen. Added here, for that list: a commit that differs from the file on disk (#197, item 3).\
  for the build loop
## Possible only if, and waits for
Only if the agent runs Clerk around its calls and shows what Clerk says. How each agent shows it, and whether words said when it stops reach Ryan, must be tried live (#197, item 9; #76). Waits for: nothing. #197 (21 December) starts only when no other open item changes the same files; #336 did, and was merged on 22 December.
## How it got here
19 December, #197: compare before and after each call, and report a change as blocking, with "put it back, or ask a person". 21 December, #197 moved up, because #199 can remove nothing until this lands; #133: the platform enforces, Clerk reports (about commits and CI). 22 December, #335: a smaller first part that compares with the session's first look, blocks nothing, and says "tell the user". It is not marked ready. All of these were posted through the Claude app, so none is shown to be Ryan's own. The decisions below are: Ryan's two reviews of this card, 22 December, 17:46 and 18:27. They change #335 in four places: "blocks nothing"; "a person's own edit never keeps it from stopping"; `.clerk/local/`, now seen in part; and "installed packages", now named folders. Merging this card confirms it.
## Decided by Ryan, 22 December
1. **Block after the call.** The call has already run, so a block undoes nothing: it makes the agent read the report. Your own edit made meanwhile blocks the agent once too, which is why it is told not to undo it.
2. **`protected-paths` names every report:** files, git hooks and the setting. It is a red line, so nobody can switch it off. Today's text for it speaks of what agents may not do, so a report needs its own words (N6).
3. **A branch switch or merge is reported.** Expect one routine message each time the protected files differ.
4. **A file that changes again is reported again.** Several saves of your own can mean several reports. When the agent stops, it is reminded again only if something new has changed.
5. **The approvals file and the agent settings are watched.** Your own `clerk approve` and `clerk init` are reported too. The git hooks `clerk init` installs stay quiet, confirmed at 18:27.
6. **Only named package folders stay quiet,** such as `node_modules`, `.venv` and `site-packages`. A rules file in any other folder is reported, even one git ignores, so an unlisted tool's folder makes noise until it is named.
7. **When the agent stops, it is held for one more turn, then may stop.** Holding it is how it hears the reminder and can tell you. It costs one turn for each new change, your own edits included.
8. **`.clerk/local/accepted.json` is watched too.** A script that accepts a finding there is reported, and so is your own `clerk accept`. The commit that uses an acceptance clears the file, which is reported only if the session began with one there. `active-task.json` and the `caught` files are left out, with the rest of that folder, because Clerk writes them in ordinary work.
9. **`.venv/bin/clerk` and its Windows names are watched,** though the rest of `.venv` stays quiet. A fake one could switch Clerk's hooks off. Reinstalling Clerk there is reported too.
## Questions for Ryan
None. All nine were answered on 22 December.
