# 360: A build must not be able to weaken the plan it is judged by

- 2026-12-23 23:41 UTC: Command, unit tests, docs and changelog built; 22 card marks off, 3 left for the second part. Fresh hostile review running. Next: fix its findings, ask Ryan about size (907 lines against 800) before opening the PR, then the evidence steps on the final commit.
- 2026-12-24 00:01 UTC: Hostile review: files are now laid without git's filters, a link out of a test's folder fails the test, two crashes fixed. Open for Ryan: size, and approved tests that leave the check to a program.
- 2026-12-24 00:04 UTC: Split by Ryan's word: this part compares and reads, runs nothing, never says passes; 4 card marks off. Isolation, the deciding process and all of docs/ follow in the second pull request (local branch full-360, and a bundle sent to Ryan).
- 2026-12-24 00:28 UTC: First part pushed. Mutation found two unguarded options; test added. Next: evidence steps on the last commit, then open the PR.
- 2026-12-24 13:10 UTC: Second part picked up by a new session on claude/360-part-2. Order: finding 1 (stand-ins), python -I, findings 2-4, link race, docs.
- 2026-12-24 13:30 UTC: Finding 1 closed (ids as ids, base by full ref name, grafts and shallow refused); python -I rule at run time; findings 2-4; link checks widened. Two questions to Ryan on the issue. How-to page taken out for size. Next: fresh hostile review, evidence steps, PR.
- 2026-12-24 13:59 UTC: Fresh hostile review done, its findings fixed with a test each. Ryan answered both questions (base: option 1; link: 3 now, 1 before #364). Size is about 14 over 800: asked in the PR. Next: evidence steps on the last commit, then open the PR.
- 2026-12-24 19:37 UTC: Third part started from main 2a10873: folder changes, killed judge, ASCII output, unguarded protections, how-to page.
- 2026-12-24 20:04 UTC: Third part built and reviewed by a fresh hostile reviewer; its findings 1 to 6 fixed with tests, 7 (a race on main when threads share one Popen) left as a follow-up. Next: evidence steps, push, draft pull request.
- 2026-12-24 20:18 UTC: find_children no longer fails when a process ends as /proc is listed (seen under load on 3.11, also on main). Evidence steps run again on this commit.
