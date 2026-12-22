# Card for #335: say when a protected file, a git hook or the hooks setting has changed
**Outcome.** While an agent works, the agent is told about any change to a protected file, a git hook or `core.hooksPath`, whatever made it: once after the call, as a block, and once more when it stops. It is told not to undo the change and to tell you. Nothing is undone and nobody is blamed.
## Must never happen
- **N1.** A protected file on disk is created, edited, deleted, or swapped for a link or a folder, and nothing says so. That includes a file git ignores, an edit hidden from git, one already committed or pushed, a file that changes again, the approvals file, and the agent settings.\
  `test_n1_*`
- **N2.** A git hook is added, rewritten, emptied, deleted or made unable to run, or `core.hooksPath` changes, and nothing says so.\
  `test_n2_*`
- **N3.** A change is missed because its call failed, or because it came between two calls. It is said after the next call that works, or when the agent stops.\
  `test_n3_*`
- **N4.** Clerk could not look, could not read a file, or lost its record, and that passes for "nothing changed".\
  `test_n4_a_folder_in_the_files_place`; the rest for the build loop, tests first
- **N5.** It repeats itself about the same change, or speaks about a file put back, `clerk task start`, Clerk's own git hooks being installed, or files inside named package folders (decision 6).\
  `test_n5_*`: passes today, proves nothing until built
- **N6.** It undoes a change, says who made it, keeps the agent from stopping more than once for the same change (question 1), or shows what is in the file (added here: it could be a secret).\
  `test_n6_*`: passes today, proves nothing until built. The rest of "says who made it": wording
## Now, and after
- **E1.** A script adds a line to `AGENTS.md`. Now: nothing. After: a block that names `AGENTS.md` and `protected-paths`, and says not to undo it and to tell the user.\
  `test_e1_*`
- **E2.** The agent stops, and `AGENTS.md` still differs. Now: nothing. After: it is said once more, then the agent may stop. It is said again only after a new change.\
  `test_e2_*`
- **E3.** The agent switches to, or merges, a branch with another `AGENTS.md`. Now: nothing. After: said once, though nobody did wrong.\
  `test_e3_*`
## Must stay as it is
- **S1.** A write tool or a command that names a protected file is still refused before it runs, as today.\
  `test_s1_*`
- **S2.** Ordinary work says nothing: files, commits, new branches.\
  `test_s2_ordinary_work_says_nothing`
- **S3.** To be built, not kept: speed (under 0.5 seconds on 100,000 files), eval cases, and the docs' list of what is not seen, all as in #335, except that the approvals file is now seen. Added here, for that list: a commit that differs from the file on disk (#197, item 3).\
  for the build loop
## Possible only if, and waits for
Only if the agent runs Clerk around its calls and shows what Clerk says. How each agent shows it, and whether words said when it stops reach Ryan, must be tried live (#197, item 9; #76). Waits for: #336 merged or closed, because #197 (21 December) starts only when no other open item changes the same files, unless Ryan says start now.
## How it got here
19 December, #197: compare before and after each call, and report a change as blocking, with "put it back, or ask a person". 21 December, #197 moved up, because #199 can remove nothing until this lands; #133: the platform enforces, Clerk reports (about commits and CI). 22 December, #335: a smaller first part that compares with the session's first look, blocks nothing, and says "tell the user". It is not marked ready. All of these were posted through the Claude app, so none is shown to be Ryan's own. The decisions below are: Ryan's review of this card, 22 December, 17:46. They change #335 in two places, "blocks nothing" and `.clerk/local/`. Merging this card confirms it.
## Decided by Ryan, 22 December
1. **Block after the call.** The call has already run, so a block undoes nothing: it makes the agent read the report. Your own edit made meanwhile blocks the agent once too, which is why it is told not to undo it. When the agent stops, it is reminded once, then may stop.
2. **`protected-paths` names every report:** files, git hooks and the setting. It is a red line, so nobody can switch it off. Today's text for it speaks of what agents may not do, so a report needs its own words (N6).
3. **A branch switch or merge is reported.** Expect one routine message each time the protected files differ.
4. **A file that changes again is reported again.** Several saves of your own can mean several reports. When the agent stops, it is reminded again only if something new has changed.
5. **The approvals file and the agent settings are watched.** Your own `clerk approve` and `clerk init` are reported too. The rest of `.clerk/local/` is not seen. Git hooks that Clerk installs stay quiet, as #335 says.
6. **Only named package folders stay quiet,** such as `node_modules`, `.venv` and `site-packages`. A rules file in any other folder is reported, even one git ignores, so an unlisted tool's folder makes noise until it is named.
## New questions for Ryan
1. **How does the reminder reach the agent when it stops?** (a) Hold it for one more turn: it hears, and can tell you. The cost is a turn per change, your own included, where #335 says your edit never keeps it from stopping. (b) Show you a message and let it stop: no extra turn, but the agent hears nothing. Advice: (a), since Claude Code's documentation, as far as I could read it, gives no way to tell the agent without holding it. The tests fit either.
2. **Is `.clerk/local/accepted.json` watched too?** It holds what `clerk accept` accepted, and decision 5 names only the approvals file. (a) No: a script can accept a finding there unseen. (b) Yes: your own `clerk accept` is reported too. Advice: (b). No test until you choose.
3. **Is `.venv/bin/clerk` watched, though `.venv` stays quiet?** It is on the protected list because a fake one can switch Clerk's hooks off. (a) No: a fake is never reported. (b) Yes, that program alone (and its Windows names): a report when Clerk is reinstalled there. Advice: (b). No test until you choose.
