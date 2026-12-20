## What this changes

<!-- One or two sentences. Link the issue it fixes, for example: Fixes #12 -->

## Evidence

<!-- The real scenario you ran and what it printed, not only "tests pass". For example:
the `git push` through the installed hook, Ctrl+C during a run, the launcher with a minimal PATH,
`clerk --help` before and after a refactor. Paste the commands and their output.

Every number, timing or table in this PR must come from output pasted here, rerun on the
final commit. Derived figures (averages, percentages) show the arithmetic. -->

## How it was checked

- [ ] Self-review done (`.agents/skills/self-review/SKILL.md`), ideally by a fresh reviewer that didn't write the change
- [ ] `mise run test` passes
- [ ] `mise run lint` passes
- [ ] `mise run check:branch` passes, run after committing, with no new warnings in code I changed
- [ ] `mise run evals` passes
- [ ] A new or changed rule has tests, eval cases (one it catches, one it stays quiet on) and an entry in `rules.py` and `docs/reference/checks.md`
- [ ] A new default has its evidence in `docs/explanation/evidence.md`
- [ ] If users will notice the change, a fragment in `changelog.d/<issue>.<added|changed|fixed|security>.md` describes the final behaviour. No fragment for internal-only changes (tests, evals, scripts, docs, refactors with no output change)
- [ ] Hooks, installs or team features: checked against the real tool (a real `git push` through the hooks, real pre-commit, two clones of a shared remote, a minimal `PATH`), not only unit tests
- [ ] `Closes #N` only for issues this PR fully resolves; `Refs #N` for the rest

## Delivery record

<!-- For forecasting the next piece of work from this one. One line each. "unknown" is a valid
answer; a guess is not. Do not retype times: GitHub records when the issue and pull request were
opened, reviewed and merged. This section is the author's own report, so treat it as a claim. -->

- Issue:
- Type, risk and complexity, as set on the issue:
- Implemented by (tool and exact model id):
- Reviewed by (tool and exact model id, or a person):
- Agent sessions used to get here:
- Tokens or cost, if the tool reports them (paste its output):
- `Clerk-Caught` lines on this branch, or none:

## AI assistance

<!-- Which tool helped, if any. You are accountable for every line: read and understand it before asking for review. -->
