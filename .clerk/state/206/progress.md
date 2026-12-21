# 206: a NUL byte hides a source file's lines

- 2026-12-21 12:12 UTC: Environment verified; issues 206, 204, 143, 150, 209 read. Stopped before coding: the extensions the checks know are not one place (quality.CODE_SUFFIXES, code.SUFFIXES + TERRAFORM_SUFFIXES, per-check lists), and .sh is in none, though the issue's evidence names a shell script. Next: Ryan picks CODE_SUFFIXES only, the union of existing lists, or secrets._mostly_text with no extension list. Open question: which one.
