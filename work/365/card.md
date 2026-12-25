# Card for #365: when only main has moved, run less again
**Outcome.** A round that only brings main in takes about 9 minutes less, on any platform. **It does not end the rounds:** a round takes 32 minutes today, and you still approve again after each. Decision 2 is about ending them.

Start: when merged
Merge: Ryan
## Three ways, measured on 10 rounds of 25 December
| | Saves | Works elsewhere? |
| --- | --- | --- |
| **Run less again** | about 9 minutes, in 8 of the 10 | Yes: our own code |
| **CI alone** | the same, in all 10 | Yes, but nothing says what was not run |
| **GitHub's queue** | the round and your second approval | No. GitHub only, and nobody has tried it here |
## The rule, on any platform
- **Goes in:** a person approved it, and every check passed on exactly what lands, with main's newest in it.
- **Goes back:** a check fails, it clashes, or main changed a file it changes too.
- **Right alone, wrong together,** in different files: only the tests can tell, as today.
- A platform's queue may carry this out. It is never needed: without it we are slower, not less safe.
## Must never happen
- **N1.** Something is kept though more than main was added. `test_n1_*`
- **N2.** A step that never passed, or could not be read, is kept. `test_n2_*`
- **N3.** A change that edits its own CI leaves its tests to that CI. `test_n3_*`
- **N4.** "Left to CI" counts before CI passed. `test_n4_*`
- **N5.** An old result hides where it was measured. `test_n5_*`
- **N6.** The rule needs one platform. `test_n6_*`
## Decisions for Ryan: merging takes the advice in all three
1. **What first?** (a) This: small, and it works everywhere. **Advice: a.** (b) A trial of GitHub's queue: ready, 30 minutes of yours.
2. **What should the next card plan, to end the waiting?** Nothing changes until you approve that card.
   - (a) Your approval also covers the same change with only main added, and our own check proves it. You approve once. But GitHub must then stop dropping approvals, so our check alone guards that. **Advice: a.**
   - (b) GitHub's queue. It ties us to GitHub, and an agent could queue a change: I found no setting that stops it. Today an agent could already merge what you approved.
3. **May the bug-planting result be kept too?** (a) Yes. If main weakened a test elsewhere, nobody notices. **Advice: a.** (b) No: 1 to 5 minutes more each round.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 210, block 270
first-line: Refs #365 (the build: run less again when only main has moved)
files: tools/loop/evidence_carry.py, tools/loop/carry.toml, tools/loop/evidence.py, tools/loop/evidence_compare.py, tools/loop/engineer.md, .gitignore, tests/test_loop_evidence_carry.py, tests/test_card_365.py, .clerk/state/365/
```
Size counts source, settings and documents, never tests. My throwaway version was about 170 lines. If yours would pass the limit, ask Ryan for a split; never join lines to fit. In `tests/test_card_365.py` only the marks come off. In other test files change nothing: all 89 tests of `evidence` and `compare` passed on my version as they are. Any other file: stop and ask. #367 and #398 are open, so this says what must be true, not which line to change. Names are yours, but for the fixed words.
### The command
- **`python3 -m tools.loop.evidence carry --checkout <path> --from <full commit>`** runs no step. For the commit that is checked out it keeps two results, in the place where the steps keep theirs, so that `coverage` and `mutation` then return at once. All other steps take seconds and run as today. So does the push, which runs the whole suite on the mix.
- **Fixed words.** It prints `ci: coverage, test`, then `carried: mutation from <commit>`, and exits 0. Or it exits 2, with nothing on standard output, and says `evidence: refused: nothing is carried, run every step: <why>`. It is all or nothing, and a refusal leaves no result behind.
- **In the text:** the row of `mutation` holds the commit and what was found there. In the block, `gates:` says `test=ci` and `coverage=ci`, never `pass`, and a new field says `carried: mutation from <commit>`. With nothing carried there is no such field, and the text is as today.
### When it may
- **`History.only_main_was_added(<from>, <this commit>)` in `tools/loop_guard/history.py` decides,** with the merge base as main's newest. It is #341's rule (N8): do not write a second one, and do not change it. Give it a `get` that answers from git, in the shape that it reads: `merge_base_commit`, and a tree's `path`, `mode`, `type` and `sha`. Whatever git cannot give is a refusal.
- **The branch changes no file that `defining` names,** by its old path or its new one. Use `matches` from `tools/main_check/settings.py`.
- **Both steps have a result that passed at `--from`.** One that was itself carried is refused, and the refusal names the commit it came from: carry from there. So nothing is kept from a copy of a copy.
### `compare`
- **A gate that says `ci`** matches only if every check that `carry.toml` names for it ended in `success` on the pull request's newest commit, each time it is there. If not, it names the check. Missing, skipped, neutral or unfinished is no pass. Checks that cannot be read are a refusal, exit 2. Ask through `wait.Reader`, the one place that speaks to the platform.
- **A reviewer who ran every step** may meet a block that says `ci` or `carried`. What ran here is worth more, so both pass.
### The other files
- **`carry.toml`** holds every name: `carried = ["mutation"]`; `defining`, which is `.github/**`, `.mise/**`, `mise.toml`, `pyproject.toml` and `uv.lock`; and `[ci]`, with `test` (`test (3.11)`, `test (3.12)`, `test (3.13)`, `windows`) and `coverage` (`clerk`). On another platform only this file changes. `.gitignore` needs a line for it, or git leaves it out.
- **`engineer.md`,** where a round brings main in: after the merge, run `(cd <folder> && python3 -m tools.loop.evidence carry --checkout <path> --from <commit>)`, with the commit that was handed over before, or the one the refusal names. Then do every step as today, whatever it said. Never use it in a fix round.
### Known, and how
- **8 of 10:** I ran my version on the ten rounds, with each round's own commits. In the other two (#424, #421) both sides had changed `engineer.md`. In the eight, the long steps took 340 to 721 seconds, 535 on average.
- **CI runs the same two:** the job `clerk` runs the suite under coverage and judges the changed lines with main's Clerk; `test` and `windows` run it again. A new session has none of the earlier results, as they are in the git folder: then it is refused, and everything runs.
- **The trial of GitHub's queue** (a workflow, a ruleset, six pull requests and what each shows) is in this card's pull request at `4f94f77`, for a card of its own if Ryan wants one.
