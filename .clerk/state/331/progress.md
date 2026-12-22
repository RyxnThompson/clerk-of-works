# 331: harden: the working-folder and end-of-session checks read tracked files as commit and CI do (#272 step 2)

- 2026-12-22 14:36 UTC: Design: worktree = temp index copy (mtime kept) + temp object dir with info/alternates, names from diff-files, update-index --stdin halved on failure, then the staged reader. Session commits: rev-list --stdin ^HEAD for ancestry, diff-tree per commit through the same reader, attributes at session start. Next: tests, code, docs.
- 2026-12-22 15:09 UTC: Fresh review found: rewritten session commits lost (fixed by author and author time), folder replaced by link falsely blocked (fixed). Speed on 1000+ modified files is a follow-up. Next: gates, push, PR, CI, review loop.
