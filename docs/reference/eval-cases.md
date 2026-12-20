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

## Keys

| Key           | Meaning                                                                                                                                      |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `description` | One line saying what the change does                                                                                                         |
| `expect`      | The rules that must fire, and no others                                                                                                      |
| `packs`       | Optional. Packs to apply, for example `["uk-public-sector"]`                                                                                 |
| `kind`        | Optional. `"branch"` commits the change on a branch and compares it with main, as CI does. `"hook"` runs an agent action instead of a change |
| `[before]`    | Files committed first, as path = content                                                                                                     |
| `[after]`     | The change being checked, as path = content                                                                                                  |
| `deleted`     | Files the change removes                                                                                                                     |
| `[hook]`      | For `kind = "hook"`: the `tool` and its `input`, used instead of `[before]` and `[after]`                                                    |
| `known_gap`   | For `gap-` cases: why the clerk cannot catch it yet                                                                                          |
| `message`     | For `branch` cases: the branch commit's message (default `"after"`)                                                                          |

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
| `{TODO}`                                                   | The word TODO                   |
| `{LINES:n}`                                                | `n` lines of filler code        |
