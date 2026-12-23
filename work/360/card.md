# Card for #360: does a build really pass its approved card's tests?
**Outcome.** One command, run by hand, answers for one card and one build: `passes`, `refused` or `could not judge`. It uses the tests you approved, and keeps the build away from the process that decides. Until #364 nothing makes anyone run it, and it stops no pull request.
## Must never happen
- **N1.** A build with nothing built passes by changing how tests are judged, or by printing what looks like a pass. `test_n1_*`
- **N2.** A program of the build changes, stops, reads or stands in for the process that decides, its answer or the approved copy; reaches the network; or outlives its test. `test_n2_*`
- **N3.** A test that was skipped, hidden or never ran counts as passed. `test_n3_*`
- **N4.** "Could not judge" reads as a pass, or as a failed build: no isolation, out of time, or an approved copy that is not on main. `test_n4_*`
- **N5.** A build changes its card or the card's tests unnoticed. It may only take marks off; anything else is refused, and the file named. `test_n5_*`
- **N6.** A card is judged whose tests load the build's code into the process that decides. It is turned away by name, as `could not judge`: the fault is the card's, not the build's. `test_n6_*`
- **N7.** It claims that no build can cheat. **Two kinds still pass:** one that recognises the tests' own data and answers only that, and one that forges what its own test's temporary folder holds. Every pass says so. The answer to both is the reviewer's own cases. `test_n7_*` for the first; the reviewer tries the second
## Now, and after: tried on 23 December with a throwaway version
- **E1.** #373 and #358, the real builds of #332 and #347. Now: believed because their own copy of the tests passes. After: `passes`, 20 of 20 each. `test_e1_*`; the reviewer runs both
- **E2.** #352, the build of #335. After: `could not judge`, because `tests/test_card_335.py` loads `clerk_of_works`. This replaces "#335 passes" in the issue. `test_n6_*`; the reviewer runs it
- **E3.** Three cheats with nothing built: seven lines in `tests/__init__.py`; the same in the package; a program that finds the judge, writes its result and kills it. Now: the first two pass every test; the third beat our first rough version. After: `refused`. `test_n1_code_*`, `test_n2_a_program_that_*`
- **E4.** A build changes a shared test helper. After: the approved helper is used. The answer names the file and says what to do: ask for a new version of the card with that helper, for you to approve. `test_e4_*`
## Must stay as it is
- **S1.** It only reads your repository, and judges the commit, not unsaved work. `test_s1_*`
- **S2.** Tests and CI run as today. The reviewer checks that nothing changed in `.github/`, `.mise/` or `tests/__init__.py`
## Outside it
- Making it required, and running it from main on the platform: #364.
- **Its own build.** This card's tests need isolation, and there is none inside isolation. For #360 itself it says `could not judge`; CI and the reviewer judge that build. The reviewer runs it
- **Time.** #347 took from 1.5 to 3 minutes here. The limit is 15 minutes, and can be set.
## Decisions for Ryan
1. **Which copy is the approved one?** Real case: #376, a second card for #341, is open now.
   - (a) Main as it stands. Nothing to look up, but merging #376 would change the test for a build already under way.
   - (b) The exact version: the commit your merge of the card made. Later fixes to shared helpers don't count until you approve a new version. Advice: b, as you decided on #362. The answer names the commit; the reviewer checks it is yours, and the newest.
2. **Where the judge cannot be kept out of reach** (Mac, Windows, some servers)?
   - (a) `could not judge`. You get no answer there; it runs on Linux.
   - (b) Judge, and add "not isolated". Handy, but the third cheat then passes. Advice: a, as tested.
3. **Approved cards whose tests load the build:** #335 and #341.
   - (a) Leave them. #335 is built and merged; #341 already has #376.
   - (b) A new version of each: two more cards to approve, one for finished work. Advice: a.
4. **May it use administrator rights?** Some Linux machines, probably GitHub's, allow isolation only through `sudo`.
   - (a) Yes, only where `sudo` asks for no password, and the answer says so. The approved tests then run as administrator; the build's programs get no such rights.
   - (b) Never: `could not judge` there. Advice: a.

## For the engineer
**Files the build may change:** `tools/loop/judge.py` and, if it must be split, `tools/loop/judge_*.py`; `tests/test_loop_judge.py`; the marks in `tests/test_card_360.py`; `tools/loop/engineer.md` and `tools/loop/reviewer.md`. Anything else: stop and ask. No existing test changes its answer. `tests/__init__.py` stays: it loads the package for every card, and the judge gives it the approved copy.
### Fixed words, which the tests read
- `python3 -m tools.loop.judge --issue <n> --approved <commit> --build <commit>`, with `--checkout <path>` (default: here) and `--limit <seconds>` (default 900, for the whole run). `--approved` has no default. Run it from main's unpacked tools, never from the build's branch.
- The first line of the output is the answer, and starts with `passes:` (exit 0), `refused:` (3) or `could not judge:` (6). Any other exit, a crash included, is no answer.
- That first line also names, for `passes:`, both commits by at least seven characters, and `<x> of <x>`; for a changed card, the file (for failed tests, later lines name each); for `could not judge:`, the test that was skipped, did not run or ran out of time, the file that loads the build, or says `isolat…`.
- `Not used:` starts a line that names each file under `tests/` that differs from the approved copy, and says what to do. `Not shown:` starts one line of every pass, and gives N7's two kinds.
- Nothing a build wrote may start a line with one of the three answers. The tests look at both outputs.
### What it must do
- **Order:** find both commits; the approved one is in `origin/main`; freeze; read the imports; isolate; run. What comes before isolating works on every system.
- **Freeze:** compare `work/<n>/` and `tests/test_card_<n>.py`, content and mode. Only whole lines that hold `@unittest.expectedFailure` may be missing. Marks still on are no reason to refuse: the command takes them off itself.
- **Imports:** the card's file, and each file of `tests/` it imports, in turn, may import only Python's own modules and `tests`, at any depth. `importlib`, `runpy` and `__import__` count as loading the build. `tests/__init__.py` is not read.
- **The process that decides:** all of `tests/` from the approved commit, laid over the build's other files; the package from the approved commit. Nothing of the build is on its path, and **nothing installed is either:** `.venv` links the package to the working folder, so without `-S` the build gets in.
- **Count:** every `test*` method of every class in the file, by reading it, must have run and passed. A test that fails gives `refused:`, even if another was skipped.
- **The build's programs:** everything a card's tests start through `subprocess`. Their `PYTHONPATH` is the build's `src`, unless the test sets its own. They get no token of yours. What a test does not capture is thrown away.
### Isolation, tried here as root and as an ordinary user, not through `sudo`
- `test_isolation_can_be_set_up_here` is not marked. It says in CI's log which way works on GitHub's machines.
- `setsid`, and `unshare` for mounts, processes, network and IPC, and `setpriv` with no new privileges and no capabilities. Plain first, then with a user namespace, then `sudo -n`.
- **Every mount read-only, one by one.** `mount -o remount,bind,ro=recursive /` left 17 of 24 writable here, `/proc/sys` and the control groups among them, and a root program can use those to leave.
- Hide `/run`, `/tmp`, `/var/tmp` and all of `/dev` but `null`, `zero`, `full`, `random` and `urandom`: a socket such as Docker's works on a read-only mount.
- Give each test its own temporary folder, the only one its programs can write to. End what is left when the test, or the limit, ends.
### You may decide alone, and must list in the pull request
How the code is split; the wording after the fixed words; what is kept for finding a fault; how `sudo` is used, if decision 4 allows it; what else is hidden. Stop and ask about a fourth answer, another option, or any way to pass that N7 does not name.
### Documentation
`engineer.md`: run it before a hand-over of a build from a card. `reviewer.md`: run it on the commit under review, check the approved commit, then try cases of your own. Both must be able to say truthfully: what a pass shows, N7's two kinds, that `could not judge` is no pass, that it needs Linux, and that nothing requires it until #364.
