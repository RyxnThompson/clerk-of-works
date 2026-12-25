# Card for #365: approved work goes in one after another
**Outcome.** You approve when it suits you, and nobody brings main in again. GitHub's merge queue can do that. **Nobody has tried it here, so this card is a trial on a side branch, and builds nothing.** It takes you about 30 minutes, over two hours. Main's rules stay as they are. If I am wrong, it shows before main has a queue.

Merge: Ryan
## Three ways, measured on 10 rounds of 25 December
A round took 32 minutes (median): 16 repeating evidence, 10 of CI, the rest review and waiting.
- **The queue:** no round, unless two changes clash. **The least that solves it.**
- **Only bring main in, with CI alone:** 16 minutes less, but you still approve again after each merge.
- **Carry evidence over:** saves less. 8 of 13 merges from 08:26 to 17:57 changed `src/` or `tools/`.
## Must never happen
- **N1.** The trial changes what guards main, or puts anything on it. `test_n1_*`
- **N2.** Today's `main-check` passes a commit that a queue made. `test_n2_*`
- **N3.** The trial's workflow can write. `test_n3_*`
## Decisions for Ryan
**Merging takes the advice in all three.** 2 and 3 are for the next card.
1. **Try the queue first?** (a) Yes. **Advice: a.** (b) No: a card for "CI alone" instead.
2. **Two waiting changes can be right alone and wrong together.** No agent reads the mix.
   - (a) Tests decide. The later one is reviewed again only if both touch a file, or one touches a file the other's card names. A clash elsewhere that no test sees gets in. I know of none: #334 and #336 shared two files. **Advice: a.**
   - (b) An agent reviews every mix: more waiting.
3. **An agent can put a change in the queue, and I found no GitHub setting that stops it.** It can even ask before you approve: your approval then sends it in. Today an agent could already merge what you approved; only its instructions stop it.
   - (a) `main-check` refuses what you did not add yourself. Stricter than today. **Advice: a.**
   - (b) Your approval is the go, whoever adds it. Approving then means "now".
## Your steps
1. Start a session with `Run the trial on work/365/card.md`. It gives you two texts.
2. On GitHub's website, make a branch `queue-trial` from main. Replace all of `.github/workflows/ci.yml` there with the first.
3. Settings, Rules, Rulesets, Import: the second, as a file. It names only `queue-trial`.
4. Approve six small pull requests and queue five, as the session says.
5. *Undo, at any time:* delete the ruleset `queue-trial`, then the branch.

## For the engineer
For the trial's session. It opens the pull requests into `queue-trial`, reads, and reports on #365. It changes no setting, nothing under `.github/` and nothing on main. **Merging this card is Ryan's leave for T5 and T6, on `queue-trial` only.** A refusal by a tool shows only that the tool refuses: write `not tried` and go no other way. Add files with `git add -f`, as `.gitignore` names none of them.
```yaml
name: ci
on: {pull_request: {branches: [queue-trial]}, merge_group: {branches: [queue-trial]}}
permissions: {contents: read, pull-requests: read}
jobs:
  trial:
    runs-on: ubuntu-latest
    timeout-minutes: 25
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with: {fetch-depth: 0, persist-credentials: false}
      - name: Say what this commit is, and who added each pull request
        env:
          GH_TOKEN: ${{ github.token }}
          GROUP: ${{ toJSON(github.event.merge_group) }}
          ASK: 'query($o:String!,$r:String!){repository(owner:$o,name:$r){pullRequests(last:9,baseRefName:"queue-trial"){nodes{number state headRefOid reviewDecision mergedBy{login} timelineItems(last:9,itemTypes:[ADDED_TO_MERGE_QUEUE_EVENT,REMOVED_FROM_MERGE_QUEUE_EVENT]){nodes{__typename ... on AddedToMergeQueueEvent{createdAt actor{login} enqueuer{login}} ... on RemovedFromMergeQueueEvent{createdAt reason}}}}}}}'
        run: |
          echo "$GITHUB_EVENT_NAME $GITHUB_REF $GITHUB_SHA $GROUP"
          git log -9 --format='%H parents %P tree %T %an, %cn: %s'
          gh api graphql -f query="$ASK" -f o="${GITHUB_REPOSITORY%/*}" -f r="${GITHUB_REPOSITORY#*/}" || echo "not read"
      - name: Wait in the queue, then fail if both halves of the clash are here
        run: |
          wait=240
          if [ -e trial/six ]; then wait=900; fi
          if [ "$GITHUB_EVENT_NAME" = merge_group ]; then sleep "$wait"; fi
          if [ -e trial/one ] && [ -e trial/two ]; then exit 1; fi
```
```json
{"name": "queue-trial", "target": "branch", "enforcement": "active", "bypass_actors": [],
 "conditions": {"ref_name": {"include": ["refs/heads/queue-trial"], "exclude": []}},
 "rules": [
  {"type": "pull_request", "parameters": {"required_approving_review_count": 1, "dismiss_stale_reviews_on_push": true, "require_code_owner_review": true, "require_last_push_approval": true, "required_review_thread_resolution": false, "allowed_merge_methods": ["squash"]}},
  {"type": "required_status_checks", "parameters": {"strict_required_status_checks_policy": false, "required_status_checks": [{"context": "trial", "integration_id": 15368}]}},
  {"type": "merge_queue", "parameters": {"merge_method": "SQUASH", "grouping_strategy": "ALLGREEN", "max_entries_to_build": 3, "min_entries_to_merge": 1, "max_entries_to_merge": 1, "min_entries_to_merge_wait_minutes": 0, "check_response_timeout_minutes": 40}}]}
```
### The six, each from `queue-trial`, with nothing else in it
- **T1** adds a line at the end of `README.md`, **T2** one under its title, **T3** the file `trial/one`, **T4** `trial/two`. Ryan approves all four, then presses "Merge when ready" on each, in order.
- **T5** adds `trial/five`. The agent first asks for "Merge when ready", with `gh api -X PUT repos/<owner>/<name>/pulls/<n>/ccr/auto_merge -f merge_method=squash`. Ryan then approves, and presses nothing.
- **T6** adds `trial/six`. The agent commits a second file, `trial/late`, and keeps it. Ryan approves and queues T6, and the agent pushes at once. The push takes 5 to 6 minutes, and the queue waits 15.
### What to read, and what each answer means
- **Stop, and tell Ryan the queue is not for us:** T4 lands, or T6 lands with `trial/late`. One failed its test, the other was never approved.
- **It works:** T1, T2 and T3 land and nobody updates a branch. If T2's approval is dropped when T1 lands (same file), waiting work can still come back to him: say how often.
- **From the log of each `merge_group` run:** one commit for each pull request; who `enqueuer` names, for T5 too, or decision 3 (a) cannot be built; whether `git merge-tree` of the parent and the pull request's head gives the same tree, which is how `main-check` could tie a queue's commit to what he approved.
- **From GitHub:** `merged_by` of each (a card's build starts only if it is Ryan); every review's state and commit; the checks on each queue's commit, `CodeQL` above all, and first whether it ran on T1 itself: if not, its answer is `not known`; and whether `main-check` ran, all skipped, when `ci` ran for the queue. If it did not, nothing of main's starts for a queue.
- **An answer nobody could read is `not known`,** never a yes. So is T6 if it landed before the push arrived. Then a new card plans the queue on main, or says why not. It holds the walk from approval to main in this card's pull request.
