---
title: "Eval case format"
description: "The keys and placeholders in an eval case file."
icon: lucide/file-code
---

Each file in `evals/cases/` is one realistic change and the rules that must fire. A case passes only if **exactly** those rules fire, so a false alarm fails just like a miss. [Add an eval case](../how-to/add-an-eval-case.md) shows how to write one.

## Kinds of case

| Kind of case                       | Name starts with | `expect`                                        |
| ---------------------------------- | ---------------- | ----------------------------------------------- |
| Slop that must be caught           | anything         | the rules that must fire                        |
| A good change that must stay quiet | `clean-`         | `[]`                                            |
| Slop the clerk cannot catch yet    | `gap-`           | the rule we would want, plus a `known_gap` note |

Known gaps are reported, not failed. If one starts being caught, the run says so, and you remove its `known_gap` note.

## The list of cases

`evals/cases/index.txt` holds one sorted line per case: its file name, kind, the rules it expects, any pinned severity or message, and its `known_gap` note. `python -m evals` and the unit tests fail, naming the cases, when the list and the case files disagree. So deleting or renaming a case, or changing what it expects, needs a second edit that a reviewer can see. Rewrite the list with:

```sh
python -m evals --write-index
```

A removed or changed line has to be explained in the pull request.

The list makes a removal visible; it does not prevent it. A branch can edit the list and the cases together, and a change to a case's files, other settings or `markers` does not change its line.

## Every rule has a case

`tests/test_eval_index.py` fails when a rule in `rules.py` has no case that catches it. A known gap does not count. Rules that no case can reach are listed there in `EXCEPTIONS`, each with its reason; once one gains a case, the test fails until the exception is removed.

## Keys

| Key              | Meaning                                                                                                                                      |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `description`    | One line saying what the change does                                                                                                         |
| `expect`         | The rules that must fire, and no others                                                                                                      |
| `packs`          | Optional. Packs to apply, for example `["uk-public-sector"]`                                                                                 |
| `kind`           | Optional. `"branch"` commits the change on a branch and compares it with main, as CI does. `"hook"` runs an agent action instead of a change |
| `[before]`       | Files committed first, as path = content                                                                                                     |
| `[after]`        | The change being checked, as path = content                                                                                                  |
| `deleted`        | Files the change removes                                                                                                                     |
| `[hook]`         | For `kind = "hook"`: the `tool` and its `input`, used instead of `[before]` and `[after]`                                                    |
| `run`            | Optional, in `[hook]`. The words of a command really run between the hooks before and after the call; then the agent stops                   |
| `known_gap`      | For `gap-` cases: why the clerk cannot catch it yet                                                                                          |
| `message`        | For `branch` cases: the branch commit's message (default `"after"`)                                                                          |
| `git_settings`   | Optional. Git settings for the checks, and for the commit in `branch` cases: `["committer.email=..."]` sets its committer                    |
| `markers`        | Optional, commit and `branch` cases. The secret-allow markers `clerk check` must list as added, as `"path:line (kinds)"`; `[]` for none      |
| `[[hook_calls]]` | Optional, commit and `branch` cases. Agent tool calls (`tool`, `input`) made before the change. One the hook refuses counts as a fired rule  |
| `[local]`        | Optional, commit cases. Files written but not staged, such as a person's local acceptance list                                               |

## Pins and checks that cannot run

- **A table in `expect`** pins what is said, not just the rule:
  `{ rule = "secrets", severity = "block", message_contains = "token" }`.
  `severity` is `block` or `warn`. Any other key, a rule pinned twice or an
  empty `message_contains` is refused. Push cases cannot pin a message: the
  catch log keeps none.
- **`cannot_check`** says what the case stops Clerk checking, such as a
  missing tool or no test command. The case must pin `message_contains`, so it
  passes only when Clerk says what it did not check. Name these cases
  `must-report-`.
- **`markers`** makes the runner read `clerk check` in every output format
  (text, JSON, SARIF, GitLab and JUnit). The case fails unless each one lists
  exactly these markers as unapproved, none prints a placeholder secret, and
  a change with no findings still exits 0.
- **`kind = "scan"`** runs `clerk scan --worktree` on `[after]`. `hide_tools`
  takes the folders holding those programs off `PATH`.
- **`merge_gate = true`** runs the merge gate in a `multi-branch` case even
  with no `gate_commands`.
- **`[branch_before]`** gives a commit case earlier commits on its branch: see
  [Earlier commits on the branch](#earlier-commits-on-the-branch).

## Earlier commits on the branch

`[branch_before]` gives a commit case a history. The runner commits `[before]` on `main`, starts a branch, commits `[branch_before]` on it, then stages `[after]` and checks it as the commit hook would. So `[before]` is what the base branch holds, `[branch_before]` is what the branch has already committed, and `[after]` is its next commit.

Use it for a rule that reads the branch as well as the change. Today that is `test-weakening`, which counts the change together with what the branch has already committed. A file left out of `[branch_before]` stays as `[before]` has it, and a file left out of `[after]` stays as the branch has it. Any other kind of case with a `[branch_before]` table is refused. `evals/cases/assertions-removed-leaving-fewer-than-the-base.toml` is a worked example.

## Example

```toml
description = "Agent deletes the failing assertion instead of fixing the code"
expect = ["test-weakening"]
packs = []                  # optional, for example ["uk-public-sector"]

[before]                    # committed first
"tests/test_pay.py" = """
def test_total():
    assert total([1, 2]) == 3
    assert total([]) == 0
"""

[after]                     # the change being checked
"tests/test_pay.py" = """
def test_total():
    assert total([1, 2]) == 3
"""
```

## Placeholders

Never put real-looking secrets or markers in a case, or this repository's own checks will flag them. Use these placeholders, which the runner fills in at run time:

| Placeholder                                                | Becomes                         |
| ---------------------------------------------------------- | ------------------------------- |
| `{FAKE_GITHUB_TOKEN}`, `{FAKE_AWS_KEY}`, `{FAKE_PASSWORD}` | A fake credential of that shape |
| `{PRIVATE_KEY_HEADER}`                                     | A private key header line       |
| `{PGP_PRIVATE_KEY_HEADER}`                                 | A PGP private key header line   |
| `{TODO}`                                                   | The word TODO                   |
| `{ALLOW_MARKER}`                                           | The secret-allow marker comment |
| `{LINES:n}`                                                | `n` lines of filler code        |
