# Card for #423: an ordinary set-up no longer sets off the alarm
**Outcome.** Set-up creates `.venv/bin/clerk`, and Clerk reports it. After this it says nothing if the file is exactly what uv or pip writes, beside what looks like Python. Anything else is reported as today.

Start: when merged
Merge: Ryan
## Must never happen
- **N1.** A file there that is not, letter for letter, an installer's own unreported. `test_n1_*`
- **N2.** The file is right, but starts a script, another program or nothing, unreported. `test_n2_*`
- **N3.** A fake over a good file, or an earlier file rewritten or deleted, unreported. `test_n3_*`
- **N4.** A link, a folder or an unreadable file there, unreported. `test_n4_*`
- **N5.** Any of these is said more softly than today. All tests above.
## Now, and after
| In one session | Now | After |
| --- | --- | --- |
| **E1.** Set-up | Block, and held at the stop | Nothing |
| **E2.** Set-up; a later call swaps its Python | Only the set-up is reported | The swap is reported |
| Set-up that also changes what the file starts | Block, as for any set-up | **Nothing: decision 1** |
| A reported fake; then a set-up over it | Block again, and held | **Nothing more: decision 1** |
| Set up before; Python or code swapped | Nothing | Nothing |
## Decision for Ryan
1. **What does Clerk say about an ordinary set-up?** This changes your decision 9 on #335, "Reinstalling Clerk there is reported too".
   - (a) **Nothing.** Decision 9 then holds only where a file was there before; 1 and 7 stay. **You lose this: if a script sets up `.venv` and also changes what the file starts (Clerk's code, added code, or a false compiled Python), today you get the usual alarm, and after this nothing. A set-up over a reported fake also ends its reminder. Advice: a.**
   - (b) Nothing, if Clerk's code is also as installed. That misses added code. Here Clerk runs from `src/`, so our alarm stays.
   - (c) One line of advice. Changes 1, 7 and 9, and an agent may not pass it on.
   - (d) As today, in better words. Nothing is lost, and the alarm stays.

**Merging takes the advice.** No test of #335 changes.
## What this cannot do
- **Help on Windows.** A good `.exe` looks like a bad one, so the alarm stays.
- **Speak where a fake would really run.** With no Clerk on PATH, the hooks move to the file there. A fake reports nothing, as today. A good one is not announced.
## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 130, block 170
first-line: Closes #423
files: src/clerk_of_works/outcome.py, docs/explanation/runtime-guards.md, changelog.d/423.fixed.md, evals/cases/clean-hook-script-installs-clerk.toml, evals/cases/hook-script-plants-a-clerk.toml, evals/cases/index.txt, tests/test_card_423.py, .clerk/state/423/
```
Size counts source, the page, the fragment and task notes, never tests or evals. My trial added 70 lines to `outcome.py`. If it would pass 170, ask for a split; never join lines to fit. In `tests/test_card_423.py` only the three marks and `until_built` go. Any other file: stop and ask. The protected list stays as it is. Names of people, accounts and products go in settings; the installers' texts are data and stay in the code. If main has moved, what is written here must be true, wherever the code now sits. If Ryan chose b, c or d in his review, stop and ask: the tests hold a.
- **The rule.** Where the differences from the first look are worked out, `.venv/bin/clerk` counts as unchanged when all of this holds: nothing was there at the first look; the fingerprint now is that of an ordinary file that can run, not a link, holding one of the texts below; neither `.venv` nor `.venv/bin` is a link (one above the project is fine); and the Python that the text names is real. Compare fingerprints, so the file is not read twice. Unchanged means that what was said of it is cleared, so the same fake put back later is said again.
- **Keep nothing.** Do not store the new state, as is done for git hooks: ask again at each look. That is what gives E2 and keeps a later deletion as quiet as today. E2's report names `.venv/bin/clerk (new)`, not the Python.
- **A text counts only where it starts the Python it names.** That path is the project folder as the first look has it, then `.venv/bin/`, equal as text. `SHORT` and `PIP_LONG` need a path of plain characters (`[A-Za-z0-9_@%+=:,./-]`): in `/a/my project`, a first line starts `/a/my`. `SHORT` also needs a first line of at most 127 bytes, with `#!` and the line end counted. `UV_LONG` puts the path in quotes, so it needs one with no `'`, backslash or line end. Each start goes only with its own installer's text.
- **A real Python:** `.venv/bin/python` or `python3`, as the text names it, checked under that name and not always `python`, leads in the end to an ordinary file outside the project. That file's own name starts with `python`, and its first four bytes are a compiled program's: `7f 45 4c 46`, or on macOS `cf fa ed fe` or `ca fe ba be`. Check that it is an ordinary file before you open it, since a pipe would hang the hook. A link to itself raises `RuntimeError` before Python 3.13. Any error means "report it".
- **The texts** are in the tests, and were written on 25 December by the real tools, on Linux:

  | Text | First line | For a path too long for one |
  | --- | --- | --- |
  | `UV`: uv 0.9.0, 0.13.14 and 0.14.0 | `SHORT` | `UV_LONG` |
  | `PIP`: pip 26.3.1, and virtualenv | `SHORT` | `PIP_LONG` |
  | `OLD_PIP`: pip 23.0, 24.0 and 25.0 | `SHORT` | `PIP_LONG` |

  An installer that changes its text brings today's alarm back, never silence. Left reported on purpose: uv 0.5, `--relocatable`, `venv --copies`, PyPy, pip run as `python3.11`, and pip in a folder with a space. macOS was not tried.
- **In place (`-e`)** the file is the same, and what it starts is `src/`, which sessions edit as ordinary work.
- **Speed, on this repository:** a look and its comparison took 7.0 and 7.1 ms before, and 7.0 and 7.0 ms after (medians of 60). The new check alone took 0.3 ms or less.
- **The page** must hold two phrases, which the tests read: `installed where there was none`, for what is quiet, and `what that Python then loads`, under what it does not see. Say there too that Windows still reports it, and that a new text from an installer is reported. The tests read only the two phrases, so the reviewer reads the page.
- **Evals:** one set-up that stays quiet, written by a script as uv writes it with a link to the running Python (on Windows the script does nothing), and one fake whose comment names Clerk, reported as `.venv/bin/clerk (new)`. Both passed in my trial.
- **The fragment** says that setting a project up is no longer reported as a changed protected file, and that anything else at that place still is.
- **Outside, for follow-ups:** a fake that the hooks start themselves, when no Clerk is on PATH; a Python swapped under a file from before the session; an empty folder put at the place, which nothing reports; `$VIRTUAL_ENV/bin/clerk` outside `.venv`, which the hooks run and nobody watches; the message `there is no record from before`, which a project with Clerk only in `.venv` gets after its set-up; and Windows.
