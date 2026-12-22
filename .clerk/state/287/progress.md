# 287: harden: a few control bytes keep a source file binary, so #206 can still be evaded

- 2026-12-22 14:33 UTC: Design: new formats.py (signatures + name check), FileChange.unknown = content sha256 set in _inspect/_unhide/_untracked, quality.unknown_binary with its own fingerprint, DIFF_ONLY. Next: write tests/test_unknown_binary.py first, then code, evals, docs, changelog.
- 2026-12-22 14:35 UTC: tests/test_unknown_binary.py written: 19 of 29 fail on main (rest are guards). Loop tools unpacked at /tmp/claude-0/s/809438370472/scratchpad/loop. SINCE=2026-12-22T14:27:52Z. Remaining: formats.py, git.py, quality.py, config.py, rules.py, evals (3 clean cases change, 2+ new), docs, changelog.d/287.security.md, PR, loop.
