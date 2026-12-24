# Main check

One check on every pull request into main, `main-check`, that the pull request cannot alter or imitate. Main's own workflow makes it and a GitHub App of its own reports it. It never approves, merges or edits anything. The card is `work/364/card.md`.

**It does nothing until a person does the set-up below.**

`config.toml` holds every name: the check, the app, who decides, which files need a person. `rule.py` is the rule, in the card's order; `change.py` asks git and `github.py` asks GitHub. `main-check.yml` is a draft workflow, which a person copies to `.github/workflows/`.

## What it says

| First line | Exit | GitHub shows | When |
| --- | --- | --- | --- |
| `passes:` | 0 | success | Both jobs passed, and nothing needs a person or a person has decided. |
| `refused:` | 3 | failure | A job failed. An approval does not change that. |
| `waiting for a person:` | 4 | action required | The change touches what defines the checks, Clerk's code or an existing test, or claims an accepted finding. |
| `could not judge:` | 6 | failure | A job did not run to its end, something could not be read, main is not in the branch, or there are too many files to name in one check. |
| `nothing posted:` | 0 | nothing | No check was due. |

Nothing reported at all blocks the merge too, once the check is required: GitHub says "Expected".

**To decide,** approve the pull request after the check has asked. An approval from before that does not count: approve again. On your own pull request, choose Actions, `main-check`, Run workflow, paste its newest commit's full id and tick the box. If a listed person has asked for changes, an approval counts only once that is withdrawn or replaced. A tick counts all the same.

## What to believe

- **Of this kind:** `main-check` alone. Believe it on which files changed, and on main's Clerk (check and security scan) by main's rules.
- **Not of this kind:** `test`, `windows`, `clerk`, `workflows` and `links`. A branch can edit the workflow that makes them. CodeQL has GitHub's own app; nobody has tried to fake it.
- **The tests can be faked, here too.** `main-tests` runs the change's own code, and that code can make them pass. Nothing stops this, and every pass says so.
- **A push while your approval page is open is not stopped.** GitHub stamps the approval with the newest commit. Look at the files the check names before you merge.
- **A branch can write a comment that silences a finding** on that line: Clerk's secret-allow marker, or `nosemgrep` for the security scan. Main's Clerk then passes it, and no person is asked for. Look for them.
- **The `Clerk-Checked` line in a commit can be typed by hand,** so it does not show that Clerk's commit hook ran.
- **`.gitignore` does not ask for a person,** as every new file here edits it. Lint skips what it ignores.
- **Administrators can go round it:** anyone who can edit or bypass the merge rules, and anything signed in as them.
- **It is not a reason to merge without a person.**

## Set it up

For the owner, after this is merged, once and in this order. No key is made, so never paste one anywhere.

1. **Create the app.** In the organisation's Settings, Developer settings, GitHub Apps, New. Make it private, with the webhook off. Repository permissions: Checks, write (to report); Commit statuses, write (GitHub offers an app as a required source only with it; it is never used). Make no private key. Note its App ID, a number, and its client ID. Install it on this repository only. You see it under the repository's Settings, GitHub Apps. *Undo:* delete the app.
2. **Copy the draft,** in one pull request of yours: `main-check.yml` to `.github/workflows/main-check.yml`, and the App ID into `config.toml` as `app`. In the repository's Settings, Secrets and variables, Actions, Variables, add `MAIN_CHECK_CLIENT_ID` with the client ID. It is not secret. Runs of `main-check` fail until step 3. *Undo:* revert the pull request.
3. **Let the workflow in.** The app, Edit, Credentials, Workload federation, New policy: this repository, the file `main-check.yml`, branch `main`, events `workflow_run` and `workflow_dispatch` only. *Undo:* delete the policy.
4. **Try it.** Ask an agent to bring main into its open pull request. You see `main-check`, reported by your app. If it says `waiting for a person:`, approve and it says `passes:`; dismiss your approval and it waits again. Then, on a pull request of your own, run it by hand with its commit and the tick: `passes:`. GitHub needs one pass in the last seven days for step 5. If you see anything else, or GitHub calls the workflow file invalid, stop here: nothing depends on it yet.
5. **Require it.** Settings, Rules, Rulesets, `main-checks`: add `main-check` and choose your app as its source. If the app is not offered, save with "any source", open it again and choose it; merge nothing in between. Check that the bypass list is empty, and tell the planner if not. *Undo:* remove that line. This is also the way out if it ever blocks you wrongly.

Then see it refuse. Ask an agent to open these pull requests; you only look. *Undo, for each:* close it unmerged and delete its branch.

| Step | The pull request | What you should see |
| --- | --- | --- |
| 6 | Edits `ci.yml` to always pass | `waiting for a person:`, with that file named. Approve it, then dismiss your approval: the merge box lists `main-check` as waiting again. If it stays green, GitHub kept the older check, and the build must update one check in place instead |
| 6 | Deletes `ci.yml` and `loop-guard.yml` | "Expected", and merging is blocked |
| 7 | Opened against a side branch, then moved to main | No `main-check` until its next push or a run by hand |
| 8 | Its own workflow reports `main-check` as a job, a check and a status, and tries to edit the app's | The merge box still waits for the app's |
| 9 | Its workflow asks to act as the app | Its sign-in step fails |
| 9 | Adds a TODO with no ticket, and turns that rule off in its own `.clerk/config.toml` | `refused:`, naming `main-clerk` |

If you see anything else in 6 to 9, undo step 5 and tell the planner: the card is wrong.

## Rename or remove it

- **Rename the check:** change `check` in `config.toml`, then the name in the ruleset. Merges wait in between.
- **Rename the workflow file:** change the app's policy (step 3) with it, or the sign-in fails.
- **Remove it:** take the line out of the ruleset first (step 5), then delete the workflow, the app and `MAIN_CHECK_CLIENT_ID`.
