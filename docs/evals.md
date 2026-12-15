# Evals: testing the clerk itself

Unit tests check that each function works. Evals check what matters to users: **does the clerk catch slop, and does it stay quiet on good code?**

```sh
python -m evals
```

```
Caught 61 of 61 problems.
Stayed quiet on 27 of 27 clean changes.
Known gaps: 0 (not caught yet; see each case's known_gap note).
```

The numbers grow as cases are added; any miss or false alarm fails the run.

The unit test suite runs every case too, so CI fails if the clerk stops catching something or starts raising a false alarm.

## How a case works

Each file in `evals/cases/` is one realistic change and the rules that must fire. A case passes only if **exactly** those rules fire, so a false alarm fails just like a miss.

| Kind of case | Name starts with | `expect` |
| --- | --- | --- |
| Slop that must be caught | anything | the rules that must fire |
| A good change that must stay quiet | `clean-` | `[]` |
| Slop the clerk cannot catch yet | `gap-` | the rule we would want, plus a `known_gap` note |

Known gaps are reported, not failed. If one starts being caught, the run says so, and you remove its `known_gap` note.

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

Whole-branch checks (as in CI) use `kind = "branch"`: the change is committed on a branch and compared with main. Agent actions use `kind = "hook"` with a `[hook]` table (`tool` and `input`) instead of `[before]` and `[after]`. Use `deleted = [...]` for files the change removes.

Never put real-looking secrets or markers in a case, or this repository's own checks will flag them. Use the placeholders `{FAKE_GITHUB_TOKEN}`, `{FAKE_AWS_KEY}`, `{FAKE_PASSWORD}`, `{PRIVATE_KEY_HEADER}`, `{TODO}` and `{LINES:n}`.

## Turning tester reports into cases

Every report should leave a case behind, so the same problem can never come back unnoticed.

- **Wrong finding:** add a `clean-` case with the code from the report, then fix the check until it passes.
- **Missed problem we can now catch:** add a case expecting the rule, then build or fix the check.
- **Missed problem we cannot catch yet:** add a `gap-` case with a `known_gap` note saying why. The gap list is the backlog for new checks.

## Current known gaps

None. All previously identified gaps now have checks and eval cases.
