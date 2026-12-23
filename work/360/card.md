# Card for #360: a change cannot alter the tests it is judged by
**Outcome.** One Clerk command, `clerk judge`, takes an approved commit and a test file, and says of a build: `passes`, `refused` or `could not judge`. It uses the approved tests and keeps the build away from the process that decides. Until #364 nothing requires it, and it stops no pull request.
## Must never happen
- **N1.** A build with nothing built passes by changing how tests are judged, or by printing what looks like a pass. `test_n1_*`
- **N2.** A program of the build changes, stops or stands in for the process that decides, its answer or the approved copy; reads that process; gets your tokens; reaches the network; or outlives its test. `test_n2_*`
- **N3.** A test that was skipped, hidden or never ran counts as passed. `test_n3_*`
- **N4.** "Could not judge" reads as a pass, or as a failed build: no isolation, out of time, approved tests that cannot be loaded, or not on main. `test_n4_*`
- **N5.** A build changes the approved test file, or its card, unnoticed. It may only take marks off; anything else is refused, and the file named. `test_n5_*`
- **N6.** Tests that load the build's code, or start it in a way that cannot be isolated, are judged. They are turned away by name, as `could not judge`: the fault is not the build's. The command looks as it reads them, and again as they run. Running the build's text with a disguised `exec` it cannot find: whoever reviews a card looks for that. `test_n6_*`, `test_n2_a_program_started_*`
- **N7.** It claims that no build can cheat. **Two kinds still pass:** one that recognises the tests' own data and answers only that, and one that forges what its own test's temporary folder holds. Every pass says so, and that a test which passed before the build shows nothing. The answer is the reviewer's own cases. `test_n7_*` for the first; the reviewer tries the second
- **N8.** It uses administrator rights unasked. GitHub's machines allow isolation only through `sudo` (seen on #377). Without the option the answer there is `could not judge`, and says how to allow it. With it, `sudo` only sets isolation up, never asks for a password, and the answer says so: neither tests nor build run as administrator. `test_n8_*`, `test_e1_*`
## Now, and after: tried on 23 December with a throwaway version
- **E1.** #373 and #358, the real builds of #332 and #347. Now: believed on their own copy of the tests. After: `passes`, 20 of 20 each. `test_e1_*`; the reviewer runs both
- **E2.** #352, the build of #335. After: `could not judge`: its tests load `clerk_of_works`. This replaces "#335 passes" in the issue. `test_n6_*`; the reviewer runs it
- **E3.** Nothing built, and seven lines in `tests/__init__.py`, or in the package; or a program that finds the judge, writes its result and kills it. Now: the first two pass every test; the third beat our rough version. After: `refused`. `test_n1_code_*`, `test_n2_a_program_that_*`
- **E4.** A build changes a shared test helper. After: the approved one is used. The answer names it and says: have the new helper approved first (here, in a new card). `test_e4_*`
- **E5.** What stays in the loop's tools: `tools.loop.judge` finds an issue's test file, refuses a changed `work/<n>/`, and passes on Clerk's answer. Clerk knows of no cards. `test_e5_*`, `test_n5_the_loop_*`
## Must stay as it is
- **S1.** It only reads your repository, and judges the commit, not unsaved work. `test_s1_*`
- **S2.** Every other command, the tests and CI run as today. The reviewer checks that nothing changed in `.github/`, `.mise/` or `tests/__init__.py`
## Outside it
- Making it required, and running it from main on the platform: #364, which must ask for `sudo`. Tests not written with Python's `unittest`: `could not judge`.
- **Its own build.** This card's tests need isolation, and there is none inside isolation: `could not judge`. CI and the reviewer judge that build. The reviewer runs it
- **Time.** #347 took 1 to 3 minutes here. The limit is 15, and can be set.
## Decided by Ryan, 23 December
1. **The approved copy is the exact version:** the commit his merge of the card made, not main as it stands. A later version, or a fix to a helper, needs his approval again. The answer names the commit; the reviewer checks it is his, and the newest.
2. **Where the judge cannot be kept out of reach** (Mac, Windows, some servers): `could not judge`. There is no "not isolated" answer.
3. **Approved cards whose tests load the build** (#335): left as they are.
4. **Administrator rights:** only when the person who runs the command asks, with an option (N8).

## For the engineer
**Files the build may change:** in `src/clerk_of_works/`, `cli.py` and a new `judge.py` (or `judge_*.py`); `tools/loop/judge.py`, `engineer.md` and `reviewer.md`; `tests/test_judge.py` and `tests/test_loop_judge.py`; the marks in `tests/test_card_360.py`; `docs/reference/commands.md`, `docs/reference/code-map.md`, one new page in `docs/how-to/` with its lines in `index.md` there and in `zensical.toml`; `changelog.d/360.added.md`. Anything else: stop and ask. No existing test changes its answer. `tests/__init__.py` stays: it loads the package for every test file, and the judge gives it the approved copy.
### Fixed words, which the tests read
- `clerk -C <path> judge --approved <commit> --tests <file>`, with `--build <commit>` (default `HEAD`), `--base <ref>` (default `origin/main`) `--limit <seconds>` (default 900, for the whole run) and `--allow-sudo`. **No setting is read from the checkout:** a build can edit `[team] base`. Run an installed Clerk from main, never the build's.
- `python3 -m tools.loop.judge --issue <n> --approved <commit> --build <commit> --checkout <path>`, from main's unpacked tools, and `--allow-sudo`, which it passes on. The file is `tests/test_card_<n>.py`. It runs `clerk_of_works` with its own Python; the first line and exit code are Clerk's, or its own `refused:` that names the changed file of `work/<n>/`. No card in the approved commit: `could not judge:`.
- The first line of the output is the answer, and starts with `passes:` (exit 0), `refused:` (3) or `could not judge:` (6). Any other exit, a crash or a mistyped option included, is no answer.
- That first line also names, for `passes:`, both commits by at least seven characters, and `<x> of <x>`; for a changed test file, the file (for failed tests, later lines name each); for `could not judge:`, the test that was skipped, did not run or ran out of time, or the file that loads the build, starts it another way or cannot be loaded, or says `isolat…` and, on Linux without the option, `--allow-sudo`.
- `Not used:` starts one line when the build's tests' folder differs. It names each changed or added file that stands for a module the approved test file imports from there, in turn, counts the rest as `<x> other`, and says what to do. `Not shown:` starts one line of every pass, and gives N7's three points. `Isolated with sudo` starts a line where that was the way.
- Nothing a build wrote, a file's name included, may start a line with one of the three answers. The tests look at both outputs.
### What Clerk's command must do
- **Order:** find both commits; the approved one is in `--base`; compare the test file; read the imports; isolate; run. What comes before isolating works on every system.
- **Compare** the test file, content and mode. Only lines that are nothing but `@unittest.expectedFailure` may be missing. Marks still on are no reason to refuse: the command takes them off itself.
- **Imports:** the test file, and each file of its top folder (here `tests/`) that it imports, in turn, may import only Python's own modules and that folder, at any depth. `importlib`, `runpy` and `__import__` count as loading the build. The folder's own `__init__.py` is not read.
- **Other ways to start or run the build** are turned away by the same reading, before anything runs: `os.system`, `os.spawn*`, `os.exec*`, `os.fork*`, `os.posix_spawn*`, `pty`, `multiprocessing`, `ProcessPoolExecutor`, `ctypes`, and `exec` and `eval`. `os.popen` uses `subprocess`, so either answer will do.
- **And as they happen,** under any name: Python reports `os.system`, `os.exec`, `os.fork`, `os.forkpty`, `os.posix_spawn`, `os.spawn`, `pty.spawn` and `ctypes.dlopen` to an audit hook (`sys.addaudithook`). Outside a `subprocess` call, any of them is stopped and the answer is `could not judge:`, naming the test file, even if the test hides the error. `exec` and `eval` of the build's text, and `_posixsubprocess`, are found only by reading.
- **The process that decides:** the build's files without its own top folder, and in its place the approved commit's, whole: nothing the build added there is left. A package it loads comes from the approved commit's `src/`, or its root where there is no `src/`. Nothing of the build is on its path, and **nothing installed is either:** `.venv` links the package to the working folder, so without `-S` the build gets in.
- **Count:** every `test*` function in the file, in a class or not, by reading it, must have run and passed. A test that fails gives `refused:`, even if another was skipped.
- **The build's programs:** everything the tests start through `subprocess`. **Variables:** only `PATH`, `HOME` (an empty folder), `LANG`, `TMPDIR` and `PYTHONPATH` (the build's `src/`, or its root), and what the test itself sets, by `env=` or by changing `os.environ`, unchanged. Setting isolation up must not use the test's `PATH`: #347's holds only a stand-in for `gh`. Standard input is empty, no other file is open, and what a test does not capture is thrown away.
### Isolation
- **Tried:** the whole command as root and as an ordinary user. Through `sudo` only the isolation, by `test_isolation_can_be_set_up_here`, which is not marked: it fails on GitHub's machines if isolation, or ending an isolated program, stops working.
- **Through `sudo`,** the process that decides stays the ordinary user, and `setpriv` hands each program back to that user: a root program without capabilities cannot write to that user's folders. That user cannot end the `sudo` process, only the program under it, and then both end.
- `setsid`; `unshare` for mounts, processes, network and IPC; `setpriv` with no new privileges and no capabilities. Plain first, then with a user namespace, then, only with `--allow-sudo`, `sudo -n`, found on `PATH`. Without the option `sudo` is never run, not even to see whether it would work.
- **Every mount read-only, one by one.** `mount -o remount,bind,ro=recursive /` left 17 of 24 writable here, `/proc/sys` and the control groups among them, and a root program can use those to leave.
- Hide `/run`, `/tmp`, `/var/tmp` and all of `/dev` but `null`, `zero`, `full`, `random` and `urandom`: a socket such as Docker's works on a read-only mount.
- Give each test its own temporary folder, the only one its programs can write to. End what is left when the test, or the limit, ends.
### You may decide alone, and must list in the pull request
How the code is split; the wording after the fixed words; what is kept for finding a fault; what else is hidden. Stop and ask about a fourth answer, another option, or any other way to pass that N7 does not name.
### Documentation
The how-to page, for any Clerk user, names no card and no loop. `engineer.md`: run the loop's command before a hand-over. `reviewer.md`: run it on the commit under review, check the approved commit, then try cases of your own. Each must say truthfully: what a pass shows, N7's two kinds, that `could not judge` is no pass, that it needs Linux and `unittest`, when it needs `--allow-sudo` and what that allows, and that nothing requires it until #364.
