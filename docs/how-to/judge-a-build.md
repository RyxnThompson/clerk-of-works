---
title: "Judge a build by its approved tests"
description: "Check that a build passes the tests you approved, with no way to change how it is judged."
icon: lucide/scale
---

When tests are approved before the code is written, the build can still change them, or change how they are run. `clerk judge` runs the approved copy, and keeps the build away from the process that decides. Nothing requires it yet: it is a command you run.

```sh
clerk judge --approved 1a2b3c4 --tests tests/test_invoices.py --build my-branch
```

`--approved` is the commit in which you approved the tests. It must be on your main branch. Run an installed clerk from main, never the build's own.

## Read the answer

| First line starts  | Exit code | What it means                                                                                      |
| ------------------ | --------- | -------------------------------------------------------------------------------------------------- |
| `passes:`          | 0         | Every test in the file ran and passed on this build                                                |
| `refused:`         | 3         | A test failed, or the build changed the test file. It may only take `expectedFailure` marks off    |
| `could not judge:` | 6         | Not a pass, and not a failed build. The line says why: a skipped test, no time left, no isolation  |

Any other exit code is no answer. A line that starts `Not used:` names what the build changed beside the approved tests. If the build needs its own version of a helper, have that approved first.

## Know what a pass does not show

No command can show that a build does not cheat. These still pass:

- a build that knows the tests' own data and answers only that
- a build that forges what its test's temporary folder holds
- a test that already passed before the build, which shows nothing
- an approved test that runs the build's text in a disguised way
- an approved test that leaves the check to a program it starts: a build can replace the modules that program imports.

So try cases of your own, and look for the last two when you approve tests.

## Write tests it can judge

- Use Python's `unittest`, in a file under `tests/` or `test/` at the top of the repository.
- Import only Python's own modules and files of that folder. Start the build with `subprocess`, never by importing it.
- Check results in the test itself. If a program of your own must check, start it with `python -I`.
- Make temporary folders in the test or its `setUp`. A program can write only to the folder of its own test.
- Expect no network, not even between two programs, and no other files of yours. What a program leaves running ends with it.
- Stop a program with `terminate()`, `kill()` or `send_signal()`. A signal sent with `os.kill` does not reach it.

## Run it where isolation needs administrator rights

It needs Linux. On macOS and Windows the answer is `could not judge:`. Some Linux machines, GitHub's among them, allow isolation only to an administrator. There, add `--allow-sudo`: `sudo` then sets the isolation up, never asks for a password, and neither the tests nor the build run with its rights. Without the option `sudo` is never used.

The whole run may take 900 seconds. Change that with `--limit`.
