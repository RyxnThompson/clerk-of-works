# Card for #332: a loop ends when you merge, not at `ready`
**Outcome.** After `ready`, both sessions stay. One command, `after`, says what happened, and the engineer acts on it one round higher. You type nothing.
## Must never happen
- **N1.** Someone else's word passes for yours, a stranger's review for the loop's, or a comment, even yours, for a request. Only Request changes from your account counts; you alone can dismiss it. `test_n1_*`
- **N2.** It says "not yet" when a read failed, was refused or was cut short, on any page. `test_n2_*`
- **N3.** Your request is lost: older than the newest `ready`, on a later page, or hidden by another event. It stays open until a round names it, or a newer one, as answered, or you approve. `test_n3_*`, `test_e2_*`
- **N4.** After a merge or a close it says anything else, a stop included; or a reopened one passes for closed. `test_n4_*`
- **N5.** It misses that main moved, even twice, or that the loop's newest review is not a readable `ready`. `test_n5_*`
- **N6.** A verdict is changed by editing; a session acts on whatever woke it, not on the command's answer; or the rule names a product. Wording
## Now, and after: 22 December
Now: both sessions had ended, or stayed only because you told them to.
- **E1.** #338, 17:46: you ask for changes. After: `asks for changes`, with the link. `test_e1_*`
- **E2.** #343: main moved, then you asked. After: `main has moved`, then both together. `test_e2_*`
- **E3.** #352, 22:55: `ready` was edited to `changes`. After: `not ready`. `test_e3_*`
- **E4.** #349, 23:39: you pressed "Update branch". After: `another commit`; the engineer hands it over. `test_e4_*`
- **E5.** #338: a stop at 18:21, then your request. After: that stop is over; a newer one ends the wait. `test_e5_*`
## Must stay as it is
- **S1.** Nothing new, or only your approval: `not yet`. It only reads, and repeats nobody's text. `test_s1_*`
- **S2.** The other wait modes answer as before; your requests have no limit, and bringing main in uses no fix round. For the build loop
## Fixed words, which the tests read
`python3 -m tools.loop.wait after` with today's `--issue`, `--since`, `--until`, `--pull`, `--commit` (the one handed over), and `--answered`: the number in the link of your newest answered request. Exit codes and first words as today. After `found:`, on one line, all that are true: `asks for changes`, `not ready`, `another commit`, `main has moved`, each with its link or commit; or only `merged` or `closed`.
## Outside it, and what it waits for
This build: the command and both standing files. It waits for nothing. Later: the guard noticing an edited verdict (after #341), and a "started" line on each issue.
## Decisions for Ryan
1. **How does a waiting session hear?** The command suits all three.
   - (a) It asks every 8 minutes: any agent can, but 8 hours of your sleep cost 60 looks.
   - (b) An event wakes it: free while waiting, and worked twice on #338, but not every agent can, and a stranger's comment wakes it too.
   - (c) b where the agent can, else a. Advice: c. Waking proves nothing: it runs the command first.
2. **How long does it stay?** (a) 3 hours, then a comment says it left and what is open. (b) Until you merge. Advice: a when asking, b when woken. If it died, no comment comes: start a new session with the same brief link. The records should be enough; the build loop tries it.
3. **Main moved: what does the engineer run again?** (a) Everything, even for a planning card (#355). (b) Tests, lint and branch check always; evals, coverage and mutation only if main changed `src/`, `tools/` or `evals/`. CI still runs in full. Advice: b.
4. **Who brings main in?** Either way a new review follows.
   - (a) The session merges, tests, then pushes. Your approval probably drops (the platform is set so; not tried): you approve again.
   - (b) It uses the platform's "update branch", tested only afterwards. Your own press kept your approval; a session's: not tried. Advice: a.
