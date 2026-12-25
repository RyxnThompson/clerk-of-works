# Card for #427: one line of code no longer hangs the check
**Outcome.** Today one short line of code can hang `git commit` for good. After, Clerk reads a line of a million characters in seconds, and reads every line as it does today.

Start: when merged
Merge: Ryan
## Must never happen
- **N1.** Clerk reads some code differently from today. `test_n1_*`
- **N2.** One line hangs the check, other than the kinds under "Not cured". `test_n2_*`
- **N3.** A line is read in part, and passes in silence. There is no length cap and no time limit. `test_n3_*`
## Now, and after
| `clerk check --staged`, one line | Now | After |
| --- | --- | --- |
| 125 characters: strings inside `${` holes | stopped at 60 s | 0.2 s |
| **New:** `function`, a comment of 1,000 characters, no `(` | stopped at 60 s | 0.2 s |
| **New:** 100,000 characters of small functions, as minified code has | 41 s | 0.8 s |
| Holes that close, 2,000 deep | crash | 0.3 s |
| The issue's other lines | 20,000 to 400,000 characters: 14 s to over 60 s | 1,000,000 characters: 2 to 9 s |
## How I know
- **A trial version and main gave the same answers** on 210,000 random short texts in 15 languages, and on this repository's 743 text files, each read as all 15. That does not show every possible text: a reviewer found one difference by thought, now cured and in the tests. Where main never finishes, the tests spell out what its own rule gives.
## Not cured, as today
- **Tens of thousands of characters of an odd shape in front of one `{`,** such as `func<` or `const` repeated: 40,000 can take 13 s, 100,000 can take 32 s.
- **Broken Python, on Python 3.11 only,** such as 10,000 blanks before a `?`: stopped at 60 s. The time goes in Python itself; Python 3.13 takes 0.1 s.
- **A Python sum of 3,000 terms** still crashes the check. That is #288. **Nothing to decide** but the card itself.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 340, block 420
first-line: Closes #427
files: src/clerk_of_works/code.py, changelog.d/427.fixed.md, tests/test_card_427.py, .clerk/state/427/
```
Size counts source, the fragment and task notes, never tests. My trial added 189 lines and removed 93. If yours would pass 420, ask Ryan for a split, short lines first; never join lines to fit. In `tests/test_card_427.py` only the five marks and `until_built` go. Any other file: stop and ask. No eval case: evals time nothing. Names are yours; the tests use only `mask`, `functions` and `private_definitions`.
- **The rule.** Where a string, hole or regex ends depends only on the place where it starts, not on how the reader came there. So an answer kept for a place holds for good. Keep it for one text only.
- **Holes.** When a string meets the first hole on a line, read the rest of that line once, from its end back. Keep for each place: where a hole ends if the place is code in it, and where a `"` or `'` string ends if the place is text in it; 0 if not on this line. `{` is the hole after it, then the hole after that. A hole that ends nowhere is text, from just after its `${`. No recursion, so no depth limit.
- **Regexes.** Mark each place tried, once for inside and once for outside a `[class]`, and stop at a marked one. After a regex that ends, the reader never comes back inside it, so a mark always means "does not end".
- **Python and Rust.** Change each line as a list of characters, joined at the end. Match a Rust character with `pattern.match(text, start)`, not on a slice.
- **`_BraceReader`.** Keep on each open block its function and its count of control blocks. Count code and decisions once for each line, not once for each function. For `_BODY_FOLLOWS`, pass each `function`, `(`, `)` and `{` once, and remember the last whole `function … (…)`, also when a later `function` has no `(…)` yet, and the last `{`.
- **Headers, in `classify`.** A blank is anything that `\s` matches, tabs and line ends too. First make each run of two or more blanks one space, or a line end **and a space** if it holds a line end: `$` also matches before a last line end, so a line end alone changes answers. `_header_start` still needs the header as it was. Let a name start only at the start of a word: `(?<!\w)`. The words before an arrow: the first `(…)` or word followed by the last arrow, or by a `:` with something after it, if only a blank, and no `=` between it and that arrow. Strip each parameter before matching `self`, `this` or `void`.
- **Also.** `_ruby_end` adds up all open blocks at each opener: keep a count. `function\s*\*?\s*` becomes `function\s*(?:\*\s*)?`. For `private`, look only at the words the line starts with: letters, digits, `_` and `@`, each followed by a blank. Among them, try only the first `private` after the last one that holds an `@`. An `@` further on, as in `private void a(@B C c) {`, changes nothing.
- **Traps, each caught by a test.** A cap; only the short lines fixed; an open hole read as closed; a hole that ends at the first `}`; a hole kept from another line; one mark for in and out of a class; a hanging text read as blank; a line end lost among blanks; tabs not taken as blanks; an `@` in the parameters that hides a `private`; an `=` before the arrow overlooked; each shape left slow, one at a time.
- **Never `*+`, `++`, `?+` or `(?>`:** #169 found that early Python 3.11 gives wrong answers with them.
- **Before you hand over,** compare with main again: its `code.py` from `git show`, at least 200,000 random texts in every language, and every file here. Compare printed answers, as two loaded copies of `Function` are never equal. One difference: stop. Time each shape at three lengths, and shapes made to defeat your version.
- **Left out on purpose:** `_keyword_function` (`func<` repeated, or one `func` and then `.<` repeated) and `_NAMED_ARROW` (`const` joined thousands of times): a full fix took about 100 lines more. Also Python 3.11's `tokenize`, which goes over a long run of blanks, or of `\"` in a string that never closes, again from each place in it. Say both in the pull request.
- **The fragment** says that a line of code no longer hangs the check, that the answers are the same, and that some very long lines of odd shapes are still slow.
- **Tests.** Until this is built the file takes about 75 s, mostly its limits; after, about 15 s. All eight run on Windows too.
