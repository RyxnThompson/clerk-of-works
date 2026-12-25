# Card for #169: one long line no longer hangs the secret scan
**Outcome.** Today one long line of letters, such as a data dump, can hang `git commit` for minutes or hours. After, the secret scan reads a line of a million characters in under a second, and finds exactly the secrets it finds today.

Start: when merged
Merge: Ryan
## Must never happen
- **N1.** Clerk misses a secret that it reports today, or reports one where it reports none today. `test_n1_*`
- **N2.** One long line hangs the secret scan, and with it `git commit`. What else can hang is under "Not covered". `test_n2_*`
- **N3.** A long line is scanned in part and passes. There is no length cap and no time budget. `test_n3_*`
- **N4.** Hiding secrets in Clerk's own messages hangs, or hides less than today. It hides exactly the same. `test_n4_*`
## Now, and after
| `clerk check --staged`, one line | Now | After |
| --- | --- | --- |
| 40,000 letters, `.txt` | 30 s | under 1 s |
| 1,000,000 letters, `.txt` | not finished in 100 s | 0.4 s |
| 1,000,000 characters, `.js` | not finished in 100 s | 4 to 7 s |
## How, and how I know the answers are the same
- **Four patterns, three that search and one that hides, start again at every letter of a long line.** They will start once for each unbroken stretch. The patterns themselves do not change.
- **This is not the issue's suggestion.** That one misses real passwords, such as `--password = "…"` and `1password = "…"`.
- **A trial version and main agreed on 993,704 lines,** 206,033 of them with a finding: 900,000 random ones, and every line of this repository. That does not show every possible line. The random ones are short; the tests hold the long ones.
## Not covered, and decisions
- **The seconds in `.js`** and most other code files: the code reader, not the secret scan.
- **Some long lines of code still hang the check,** in the code reader, as today: a `.py` line of many short strings (1,000,000 characters: over a minute), and a `.js`, `.java` or `.go` line with tens of thousands of open `{`. That needs an issue of its own.
- **Nothing to decide** but the card itself.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 110, block 150
first-line: Closes #169
files: src/clerk_of_works/checks/secrets.py, src/clerk_of_works/findings.py, changelog.d/169.fixed.md, tests/test_card_169.py, .clerk/state/169/
```
Size counts source, the fragment and task notes, never tests. My trial changed 59 lines. In `tests/test_card_169.py` only the four marks and `until_built` go. Any other file: stop and ask. Take nothing of #134. No eval case: evals do not time anything, and the tests hold the answers. Names are yours.
- **What is slow,** timed at three lengths, on 69 short texts repeated to fill a line, each also with 12 other texts put in front: `_ASSIGNMENT` (letters, digits after a letter, `a.`), "credentials in URL" and `findings._URL_USER` (`a.`, `a+`, `a-`), and "JSON web token" (`eyJ-`), which the issue does not name. The other patterns kept in step with the length. Change none of them.
- **The rule.** Each slow pattern keeps its text, letter for letter. A small class in `findings.py`, which `secrets.py` already imports from, holds the pattern, its `run` (the characters its beginning can stretch over) and its `start` (what it can begin with). It tries the pattern only at the first `start` in each stretch of `run`. If it fails there, it fails at every later start in that stretch, since all of them need the same thing after it.

  | Pattern | `run` | `start` |
  | --- | --- | --- |
  | `_ASSIGNMENT` | `[\w.-]` | `[A-Za-z_]` |
  | URL, `_URL_USER` (both with `re.I`) | `[a-z0-9+.-]` | `\b[a-z]` |
  | JSON web token | `[A-Za-z0-9_-]` | `\beyJ` |

  Copy these as they stand: a dot more in a `run`, or a `\b` or `re.I` less, misses secrets.
- **The search.** Find the place with `(?<!RUN)RUN*?(?=START)`, same flags, then `pattern.match(text, place)`, which still sees what stands before. Go on from the match's end, or, if there was none, from one character after the place where the pattern was tried. Give the class `finditer`, `search` and `sub` (with `match.expand`), so that `mask`, `_strong_kinds` and `tools/agent_review/verdict.py` need no change. The type of `PATTERNS` then names both kinds.
- **Traps, each tried.** The whole run as the key swallows the next quote and misses `9='password='…'`. A plain look-behind on the URL misses `-https://…` and reports `_https://…`. One regex that also takes in what stands before finds the word `test` there and calls a real secret a sample; it also needs 370 MB for 5,000,000 dashes, where main needs none. **Never `*+`, `++`, `?+` or `(?>`:** on Python 3.11.3 and 3.11.4 they made it miss about a third of all secrets, and CI has only 3.11.18.
- **Before you hand over,** compare with main again: its two files from `git show`, at least 200,000 random lines with at least 10,000 findings, and every line of this repository, for `scan_line` with and without `docs`, `_strong_kinds` and `mask`. Put quotes, dots, accents, `ſ`, the Kelvin sign and sample words next to secrets. One difference: stop. Do it on Python 3.11.18, and on an early 3.11 if you can get one.
- **The fragment** says that a long line no longer hangs the check, and that the same secrets are found.
- **Outside, for the follow-up:** `code.mask` reads a file one character at a time, and four times in one check, which grows in step with the length. Two others grow with its square. `_BraceReader.read` searches back over all open blocks at each `{`: 20,000 of them take 1.7 s, 10,000 take 0.4 s. `_mask_python` builds the whole line again for each string in it: `"a",` repeated takes 3 s at 200,000 characters and 10 s at 400,000.
- **Until this is built** the four marked tests take 15 s each, their time limit. After, the file takes about 3 s.
