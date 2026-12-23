# Card for #332: a loop ends when you merge, not at `ready`
**Outcome.** After `ready`, both sessions stay. A command, `after`, says what happened; the engineer acts. You type nothing.
## Must never happen
- **N1.** Anyone else's word passes for yours, or a stranger's review for the loop's. Only your Request changes counts, never a comment, even yours. `test_n1_*`
- **N2.** It says "not yet" when any read, on any page, failed, was refused or was cut. `test_n2_*`
- **N3.** Your request is lost: older than the newest `ready`, on a later page, or hidden by another event. It stays open until answered or approved. `test_n3_*`, `test_e2_*`
- **N4.** After a merge or a close it says anything else, a stop included; or a reopened one passes for closed. `test_n4_*`
- **N5.** It misses that main moved, even twice, or that the loop's newest review (a bare thread reply is none) is not a readable `ready`. `test_n5_*`, `test_s1_*`
- **N6.** A round starts for any other reason. Each hand-over's block then records the command's answer as `cause:`, and your newest request, once answered or approved, as `answers:`. The reviewer checks both at source. For the build loop
- **N7.** A verdict is changed by editing (unseen until the guard's part is built), or the rule names a product. Wording
## Now, and after: 22 December
Now: sessions ended, or stayed because you told them to.
- **E1.** #338: you ask for changes. After: `asks for changes`, with the link. `test_e1_*`
- **E2.** #343: main moved, then you asked. After: `main has moved`, then both together. `test_e2_*`
- **E3.** #352: `ready` was edited to `changes`. After: `not ready`. `test_e3_*`
- **E4.** #349: you pressed "Update branch". After: `another commit`, handed over. `test_e4_*`
- **E5.** #338: a stop, then your request. After: that stop is over; a newer one ends the wait. `test_e5_*`
## Must stay as it is
- **S1.** Nothing new, or only your approval: `not yet`. It only reads, and quotes nobody. `test_s1_*`
- **S2.** Other wait modes answer as before; your requests have no limit; bringing main in uses no fix round. For the build loop
## Fixed words, which the tests read
`python3 -m tools.loop.wait after` with today's `--issue`, `--since`, `--until`, `--pull`, `--commit` (the one handed over), and `--answered`, the number from `answers:`. It answers that request and older ones; another number answers nothing. Exit codes and first words as today. After `found:`, on one line, all that are true: `asks for changes`, `not ready`, `another commit`, `main has moved`, each with its link or commit; or only `merged` or `closed`.
## Outside it, and what it waits for
This build: the command, both standing files, the block's two fields. It waits for nothing, but relies on a setting: only you can dismiss your request. Later: the guard noticing an edited verdict (after #341); a "started" line.
## Decisions for Ryan
1. **How does a waiting session hear?** The command suits each.
   - (a) It asks every 8 minutes: any agent can, but 8 hours cost 60 looks a session.
   - (b) An event wakes it: free while waiting, worked twice on #338; not every agent can, and a stranger's comment wakes it too.
   - (c) b where the agent can, else a. Advice: c. Once woken, it runs the command first.
2. **How long does it stay?** (a) 3 hours, then a comment, not a stop, says it left. (b) Until you merge. Advice: a when asking, b when woken. If it left or died (no comment), start a new session with the same brief link; the build tries whether the records suffice.
3. **Main moved: what does the engineer run again?** (a) Everything, even for a planning card (#355). (b) Tests, lint and branch check; the rest only if main changed `src/`, `tools/` or `evals/`, and the block says what was carried over. CI runs in full. Advice: b.
4. **Who brings main in?**
   - (a) The session merges, tests, pushes. Your approval probably drops (a setting; not tried): you approve again.
   - (b) The platform's "update branch", tested only afterwards. Your press kept your approval; a session's: not tried. Advice: a.
