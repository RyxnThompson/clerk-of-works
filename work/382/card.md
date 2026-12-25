# Card for #382: the three slowest test files take a fifth of the time
**Outcome.** The whole test run takes about 4½ minutes in place of 8, on the same machine, with every test, case and answer as it was. Every build, review and `main-check` waits for that run.

Start: when merged
Merge: Ryan
## Where the time goes
These files run our tools as real programs, against a pretend `gh`. Each of about 11,000 calls to it starts a new Python: over 80% of the work. Almost nothing waits on purpose.
- **The whole run, 4 cores:** 481 s now. In my trial 262, 263 and 279 s.
- **Alone:** `test_card_362.py` 229 s, then 48. `test_card_368.py` 221, then 47. `test_loop_start.py` 174, then 21.
## The way chosen
One Python stays ready for each test file, and answers each call from a fresh copy of itself. The tools still run as real programs. On one part, 40 s today:

| Way | Takes | What it could hide |
| --- | --- | --- |
| **Python stays ready** | 8 s | a call that sees another's world; something left running |
| Python loads less | 18 s | nothing new |
| Cases side by side | 15 s | cases that disturb each other |
| File split in three | 27 s | a case lost in the move |

The last two only spread the work, and a full run already keeps every core busy.
## Must never happen
- **N1.** A test, case or check is lost, or an approved test changes. Only how two files start their `gh` changes. `test_n1_*`
- **N2.** Two runs meet, or a test passes only when it runs alone. `test_n2_*`
- **N3.** Something is left running or behind, even after a kill. `test_n3_*`
- **N4.** A call gets another answer than today. `test_n4_*`
- **N5.** Honest work fails for being slow. `test_n5_*`
## Decision for Ryan
**A later test file takes over 90 seconds. What happens?** (a) The run names it, and nothing fails. **Advice: a.** (b) `main-check` waits for you: firmer, but a slow machine would stop honest work. **Merging takes the advice.** `test_card_347.py` will be named from the first day, at about 100 s.
## Not in this
A time limit for a file that hangs. The same change to `test_card_347.py`, which would suit it.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 40, block 80
first-line: Refs #382 (the three slowest test files; a time limit for a file that hangs follows)
files: tests/warm_gh.py, tests/test_warm_gh.py, tests/test_card_362.py, tests/test_card_368.py, tests/test_card_382.py, tests/test_run_tests.py, tools/run_tests.py, tools/loop/engineer.md, .clerk/state/382/
```
Size counts source and documents, never tests: about 10 lines in my trial. `tests/warm_gh.py` was 145 lines and is not counted. The limit asks for a split, never for joining lines to fit. Any other file: stop and ask. Names of people, accounts and products go in settings. Names and structure are yours, but for the words below; list anything this card does not say.
### What may change in the approved tests
- **`test_card_362.py`:** in `_run`, only the statements that write `gh` (they set `here`, `words` or `code`, or call `stand_in.write_text`); its last two lines, which ran the file as that `gh`, may go; `import shlex` may go; `from tests import warm_gh` comes; the words at the top may change where they say how the `gh` runs. **`test_card_368.py`:** the same in `CardTests.folder` (`here`, `code`, `script`, and the `write_text` of `gh`), its imports and its words at the top. **`test_loop_start.py`:** nothing. It gains because it uses `folder`, and it changes the text `sys.exit(it.gh(` in the `gh` it finds, so that text must stand there exactly once. **`test_card_382.py`:** the marks.
- **No test's text and no expected answer changes.** Show it: `python3 tests/test_card_382.py <the merge base>` names everything else that is lost, new or changed, and exits 1. It prints the statements that write `gh`, before and now. Paste it all; the reviewer reads those statements, and the diff of `test_card_382.py` itself, by eye. If another card has changed one of these files by then, main's version is the one to keep.
### The Python that stays ready
- **One for each test process and test file,** never shared by two test processes, started once at the first call though eight threads ask together. `warm_gh.py` starts it with `-I -S`; it imports the test file once and holds no world. For each call it forks, and the fork runs the same code as today with that call's arguments, input, output and errors. So no change in memory reaches another call: `test_loop_start.py` changes the stand-in for some worlds. The fork has a process number of its own; folder and environment are the test process's, which neither stand-in reads.
- **`gh` stays a small `sh` script.** It must work with nothing else on the path (`test_card_362.py` leaves nothing), so give `mkfifo` and `cat` by full path. It reads its input only when an argument is `--input`. It passes on every argument whole, and the exit code.
- **A call ends with its caller.** Today, killing `gh` kills the work; in my first trial the fork went on and posted. So a fork watches the script's process, and when that is gone it removes the call's files and ends. Not the script's own `rm`: a session's can be one that refuses. There, files stayed, process numbers came round again, and 15 tests failed, but only in a full run.
- **The end:** it holds one end of a pipe whose other end only the test process has, as `_end_with` in `run_tests.py` does, so it also ends after a kill. It then lets go every call that still waits, removes its folder and ends its own process group. A call that waits on a pipe nobody opens waits for ever: my first trial left one.
- **If it dies early,** a call fails at once, and the next world that is made raises an error: a test that expects a failed read must not pass for this. `tests/test_warm_gh.py` is for this and anything else you find.
- **Imports:** `tests/__init__.py` loads `clerk_of_works`, so the ready Python needs the repository, its `src` and its `tests` on its path. It runs on Linux and Mac only, but `warm_gh.py` must import on Windows.
### The budget
- `BUDGET = 90` in `tools/run_tests.py`, in seconds, for one file as that run timed it, others beside it. If any file is over, one line on stderr starts `Over the budget` and names each with its seconds, not only the first three. The verdict and exit code stay. No such line otherwise. `test_run_tests.py`: add tests, change none.
- `engineer.md`, in step 5, says in one line with `Over the budget` and `90 seconds` what it means: make the set-up cheaper or say why not, and never leave out a case for it.
### Show that it still catches faults
Plant each, one at a time, in a copy, and run the named tests on the merge base and on your build. The same tests and cases must fail. All ten did in my trial.
- **`story.py`,** `test_card_362.py`: `at < end` as `<=` (`test_n1_an_approval_in_the_second_*`); `entry[0] < approval.at` as `<=` (`test_n7_an_approval_moved_*`); `Records.fail` remembers nothing (`test_n3_each_read_*`). **`wait.py`:** `get_all` stops after one page (`test_n3_the_second_page_*`).
- **`start.py`,** `test_card_368.py`: `standing` without `since` (`test_n1_pr_377_*`); `changed` compares the merge with itself, not main (`test_n1_card_and_tests_*`); the first record is not checked (`test_n2_two_runs_*`); an unconfirmed start says `start:` (`test_n3_whatever_*`); `still` ignores an edited record (`test_n7_*`). `test_loop_start.py`: `files` ignores the mode (`test_n1_a_file_with_another_mode_*`).
### Tests and evidence
- **As many cases as before,** counted in the trial and on main: `test_card_362.py` 184 runs of the tool and 4,891 calls, `test_card_368.py` 239 and 3,444, `test_loop_start.py` 197 and 2,593.
- 8 tests, 2 marked: `test_e1_*` and `test_n5_*`. The other six pass today and guard. `test_n1_*` and `test_n5_*` run on Windows. 20 wrong versions each failed at least one.
- Also paste, from one machine: the whole run before and after with `python tools/run_tests.py`, and its count of tests; and the three files, each alone. Run the whole suite three times: one failure that comes and goes is a fault here, never chance.
