---
title: "Judge a build by its approved tests"
description: "Check that a build passes the tests you approved, with no way to change them."
icon: lucide/scale
---

When you approve tests before the code is written, the build can still change them, or change how they are run. `clerk judge` runs the approved copy, and keeps the build away from the process that decides. Nothing requires it yet: it is a command you run.

**Judge only on a machine you can throw away, never where your own files are.** The command runs the build's programs. A build can swap a link while a test opens it, and the test then reads or writes your file.

```sh
clerk judge --approved 1a2b3c4 --tests tests/test_invoices.py --build 5d6e7f8
```

`--approved` is the commit in which you approved the tests. It must be on your main branch. `--build` is the commit to judge (default: `HEAD`). Give both by their id, 7 characters or more: a branch or tag is not accepted, because a build can make one with any name.

Run an installed clerk from main, never the build's own. Judge in a full clone that no build could write to: a program that can change the git folder can move your main branch there. The first line names the commit it took as main, so you can compare it. A shallow clone is `could not judge:` until you run `git fetch --unshallow`.

## Read the answer

| First line starts  | Exit code | What it means                                                                                     |
| ------------------ | --------- | ------------------------------------------------------------------------------------------------- |
| `passes:`          | 0         | Every test in the file ran and passed on this build                                               |
| `refused:`         | 3         | A test failed, or the build changed the test file. It may only take `expectedFailure` marks off   |
| `could not judge:` | 6         | Not a pass, and not a failed build. The line says why: a skipped test, no time left, no isolation |

Any other exit code is no answer. A line that starts `Not used:` names what the build changed beside the approved tests. If the build needs its own version of a helper, have that approved first.

## Know what a pass does not show

No command can show that a build does not cheat. These still pass:

- a build that knows the tests' own data and answers only that
- a build that forges what its test's temporary folder holds, or puts a link there while the test uses it. The test could then read or write one of your files
- a test that already passed before the build, which shows nothing
- an approved test that runs the build's text in a disguised way
- an approved test that leaves the check to a program the command does not see as the tests' own. A build can replace the modules that program imports. Examples are text for `python -c`, a script on standard input or named there for `xargs`, one that another tool such as `find` or `flock` starts, and a path that a shell works out from a variable
- a build that could write to your git folder, where it can move the base.

Whether a program can break out through a fault in Linux itself was not tried.

So try cases of your own, and look for the fourth and fifth when you approve tests.

## Write tests it can judge

- Use Python's `unittest`, in a file under `tests/` or `test/` at the top of the repository.
- Import only Python's own modules and files of that folder. Start the build with `subprocess`, never by importing it. Text that is run as code, and a pickle that names a class or function, are turned away too.
- Check results in the test itself. If a program of the tests' own files must check, start it with `python -I`. Without it the answer is `could not judge:`, with the file and line. That is so too if the command first goes to the tests' folder, with `env -C` or with `cd` in `sh -c`.
- Make temporary folders in the test or its `setUp`. A program can write only to the folder of its own test, not to one made in `setUpClass` or as the file loads.
- Expect no network, not even between two programs or between a test and a server it started. Your home folder, the repository and the temporary folders are hidden from programs. Other files on the machine can be read, not changed. What a program leaves running ends with its test.
- Stop a program with `terminate()`, `kill()` or `send_signal()`. A signal sent with `os.kill` does not reach it.

## Run it where isolation needs administrator rights

It needs Linux. On macOS and Windows the answer is `could not judge:`. Some Linux machines, GitHub's among them, allow isolation only to an administrator. There, add `--allow-sudo`: `sudo` then sets the isolation up, never asks for a password, and neither the tests nor the build run with its rights. Without the option `sudo` is never used.

## Stop it early

The whole run may take 900 seconds. Change that with `--limit`. When the time runs out the answer is `could not judge:`.

You can also stop the command with Ctrl+C or SIGTERM, as a cancelled CI job does. The build's programs end with it, and its temporary folder is removed. After SIGKILL the programs end too, but a folder named `clerk-judge-…` stays in your temporary folder. Delete it yourself.
