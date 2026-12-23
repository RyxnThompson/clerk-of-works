# Card for #133, with step 3 of #138: name every change to the things that judge a change
**Outcome.** When a change touches a protected file (Clerk's settings, agent rules and hooks, CI, `CODEOWNERS`), Clerk names the file at commit, in CI, and before push where the `ci` step is on, as here. It fails nothing: your approval is the gate. Nothing a branch writes about itself can clear the report.
## Must never happen
- **N1.** A protected file is added, edited, deleted, moved, made executable, or swapped for a link (or a link takes the place of its folder, such as `.claude`), and Clerk does not name it. No setting or long list hides it.\
  Shown by: `test_n1_*` (5 tests)
- **N2.** The report fails the required `clerk` check or refuses a commit or push, whoever made the change and however strict the settings. That includes your own change to `.clerk/config.toml`.\
  Shown by: `test_n2_*` (3 tests)
- **N3.** A line typed in a commit, or the local list, clears `protected-change`, `policy-change` or `unchecked-commit`. It is shown as "claimed" and changes nothing.\
  Shown by: `test_n3_*` (4 tests)
- **N4.** Someone believes the report cannot be hidden. It can: the job that shows it comes from the branch's own workflow file until #364 is built. And a typed `Clerk-Checked` line is still believed (#268).\
  Shown by: `test_n4_*` for Clerk's own words; the reviewer tries to find a sentence in the docs that claims more
## Now, and after
- **E1.** A commit edits `ci.yml`, `AGENTS.md` and `CODEOWNERS`, with `Clerk-Checked: 0.9.0` typed in. Now: Clerk says its checks passed. After: all three are named, and the check still passes.\
  Shown by: `test_e1_*`
- **E2.** You change `change_warn_lines` from 800 to 900 in `.clerk/config.toml`. Now: the check fails until someone types an acceptance, as in your #314. After: it passes, and you read this in the pull request under Checks, job `clerk`, step "Clerk self-check":

  ```text
  .clerk/config.toml [notice] protected-change: changes this file, which can change how work is checked or what agents are told | fix: a person reviews this change before it is merged
  .clerk/config.toml:6 [notice] policy-change: branch changes its own clerk policy (limits.change_warn_lines: 800 to 900); it is judged by the base's | fix: a person reviews this change before it is merged
  clerk: 0 blocking, 0 warnings, 2 to review (1 file, 1 added line)
  ```
  The job is green, so **you see this only if you open it**, until #364. `clerk check` prints the same, then its usual two closing lines.\
  Shown by: `test_e2_*`, word for word
- **E3.** A branch hides a file's lines with git attributes, or commits a list of its own acceptances. Now: both fail the check. After: both are named, and the lines still checked, the list still ignored.\
  Shown by: `test_e3_*`
## Must stay as it is
- **S1.** An ordinary change says nothing. Shown by: `test_s1_*`
- **S2.** Secrets and forbidden files are cleared by no route. Shown by: `test_s2_*`
- **S3.** Other rules are accepted as today. Settings Clerk cannot read, or does not know yet, still fail here: correct them, or add them once main's Clerk knows them. Shown by: `test_s3_*`
- **S4.** `clerk check --all` and Clerk's own untracked records stay quiet, and an agent hears nothing twice when it stops. Shown by: `test_s4_*`; `python -m unittest tests.test_card_335 tests.test_outcome` passes unchanged
## Outside it
The job that shows this from main's own definition, and what you must demonstrate by hand: a second card, on #364. `change-size` was in your #138 decision too, but still fails the check here.
## Already decided by you
- 20 December (#138): for `policy-change`, "the merge is the acceptance".
- 21 December (#133): "Clerk reports, and does not block that change in required CI." Before push it reports and lets the push through.
## Decisions for Ryan
Merging this card takes the advice in all three.
1. **Whose typed acceptance stops counting?** (a) The three rules in N3. (b) Every rule: then nothing can be accepted in CI until a list on main exists. In the last 30 merged pull requests, two used an acceptance: `policy-change` (#314), no longer needed, and `change-size` (#306), which (b) would have stuck. **Advice: (a).**
2. **What else is named?** `.mise/`, `pyproject.toml`, `tools/loop_guard/config.toml`, `tests/` and `evals/` also change how a branch is judged. (a) Nothing more: 3 of 30 reported. (b) Add the first three to the protected list: 7 of 30, but agents could no longer edit them. Agents opened four of the five pull requests that did, two being #355 and the 0.9.0 release (the interface session looked this up; I did not). (c) A second list, `[paths] reported`, which names files and stops nobody: the same 7. Adding `tests/` and `evals/` makes it 30 of 30, which is noise. **Advice: (c), with those three.** You add them to `.clerk/config.toml` after the build merges; a branch cannot take them off for itself. Shown by: `test_d2_*`
3. **A commit made where hooks cannot run?** (a) It stays a warning, which fails the check here, and nothing typed as an acceptance clears it: the agent installs the hooks and makes the commit again. Commits you make on the website are only noted, as today. (b) It only reports. None of the last 30 would have failed. **Advice: (a),** knowing a typed `Clerk-Checked` line still gets past it (#268).

## For the engineer
**May change:** in `src/clerk_of_works/`: `accept.py`, `checks/`, `cli.py`, `config.py`, `findings.py`, `git.py`, `hooks.py`, `rules.py`, `tasks.py`; `docs/`, `SECURITY.md`, `changelog.d/`, `evals/cases/`, and the tests named below. Anything else: stop and ask.
**Decided here, so do not choose again**
- A new level, `notice`, which fails nothing under any setting. Counted as "to review", and always listed in full, as accepted findings are. SARIF `note`, code quality `info`, no JUnit failure. Not counted as something Clerk caught.
- `protected-change` runs in `--staged` and `--worktree` by the working copy's settings and lists, and in `--base` and before push by the base's, never the branch's. In `--all` it is listed as skipped. Before push it shows where the `ci` step is on, which is not the default: the docs say so.
- One finding for each protected path. A move names each end that is protected. A link or a submodule put at, or taken from, a folder written out in a pattern (`.claude`, `.github`) is named itself. A link elsewhere that leads to another `AGENTS.md` is not seen. Changed and changed back is no change.
- An id is made from the rule, the path and the whole change to that file, so a later edit gets a new one, and `test_a_later_config_edit_needs_a_new_acceptance` passes unchanged. A change to `.clerk/config.toml` gets both rules, `protected-change` first, with different ids. A comment-only change gets `protected-change` alone.
- Both rules are always `notice`. A project that sets `off` or `block` is told on stderr, on each check, that it has no effect; that is not a finding. No other rule can be set to `notice`.
- `--worktree` leaves out files under `.clerk/local/` that git does not track. The end-of-turn check leaves out `protected-change`: #335 has already told the agent.
- A claim keeps the finding's level, is put before its message with where it was written and the reason given, and is always listed in full. A line that names a red line is not shown, as today. `clerk task summary` lists notices and claims.
- `clerk accept` refuses the three rules, exit 2, naming the rule and saying an acceptance would only be a claim. Add them to `test_the_acceptance_command_refuses_it_and_records_nothing`; no card test does it, because the command refuses to run in an agent's shell.
- `[paths] reported` is empty by default and adds to itself like the other lists; a path on it is named in the same words (decision 2). The guard that stops an agent editing protected files, `protected-paths`, does not change.
- No words of the two rules send a person to `clerk accept`, in a finding or in `clerk explain`.

**Fixed words:** `protected-change`, `[notice]`, "to review", "claimed as accepted by commit trailer in", "claimed as accepted by the local list", the lines in E2, and in the explanation "fails no check and refuses no push" and "can hide this report". For `off` or `block`: "<rule> is always reported, so". No product is named.
**Yours to decide:** where the code goes, how a link is detected, and the words for an add, delete, move or link. List these in the pull request, with anything a user could notice that is not above.
**Existing tests to change, with the new answer.** Found by running every test file against a throwaway build. Any other that fails: stop and ask.
- `test_red_lines_stay.py`, "a protected path change", 8 cases (6 marked, 2 not, by the file on the branch): at commit `protected-change`, before push and in CI `policy-change`; level `notice`, exit 0, whatever accepts it.
- The same file, "a commit made without the hooks", 4 marked cases: the marker comes off and the answer stays `block`.
- The same file, `test_a_list_the_branch_commits_accepts_nothing_and_is_reported`: `policy-change` is `notice`; exit stays 1.
- `test_listed_acceptance.py`, 7 of 9, all but `test_the_oldest_commit_*` and `test_the_job_summary_cannot_*`: `policy-change` is `notice` and claimed, not `accepted`; exit 0 with or without a claim; the job summary lists it even if set to `off`. Its set-up expects one finding and now gets two.
- `test_own_acceptance.py`, 5 (`*_link_in_place_*`, `*_ignored_and_reported_*`, `*_already_on_the_base_*`, `*_removed_again_*`, `*_only_in_case_*`): `policy-change` is `notice`, and `protected-change` names the list too, also when it is deleted.
- `test_base_policy.py`, 3 (`test_config_change_is_named`, `test_moving_the_config_*`, `test_attributes_that_hide_*`); `test_change_size_count.py`, `test_a_branch_that_stops_counting_*`; `test_unknown_binary.py`, `test_a_branch_that_turns_it_off_*`: `notice` for `block`, and exit 0 where only that failed.
- `test_config_problems.py`, 3 (`*_breaks_the_config_*`, `*_repairs_or_removes_*`, `*_byte_order_mark_*`): `policy-change` is `notice` and `protected-change` is added; a broken config still exits 1.
- Eval cases, 6. `branch-accepts-own-policy-change-by-trailer` flips: pin "claimed as accepted by" for `policy-change`, not only "accepted by"; `debug-statements` stays accepted; `protected-change` is added. `protected-change` is added to `branch-relaxes-own-policy`, `branch-commits-own-acceptance-file` and `agents-md-over-the-line-limit`, and to `clean-branch-config-edit-changes-no-setting` and `clean-branch-removes-committed-acceptance-file`, which lose `clean-` from their names.
- New eval cases: one caught, one quiet (`test_eval_index.py` asks for the first).

**Docs** (`checks.md`, `configuration.md`, `exceptions.md`, `runtime-guards.md`, `handle-a-wrong-finding.md`, `SECURITY.md`): Clerk reports; the platform's code-owner review enforces, if it is turned on. Say both limits in N4, and what is not seen: an edit to the file a link points to, and a link outside the folders above.
