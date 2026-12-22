# Agent review

A second, independent reader for a pull request. A person starts it. It sends the change to Claude as text, once, and posts the answer as the `clerk-of-works-reviewer` app: one check that is always neutral, and one comment review. It is advice only. It never approves, requests changes, merges, or runs anything from the change.

Nothing here runs until a person does the set-up below. `review.py` reads and asks, `post.py` checks everything again and posts, and `settings.py` holds the model, addresses and limits. `agent-review.yml` is a draft workflow for a person to copy. Whether this is worth keeping is decided in issue #316.

The verdict is `approve`, `request changes` or `cannot say`, with findings. It is "cannot say", with the reason, when:

- a file has no patch (a rename without edits, an empty file, a very large diff) or only part of one
- a file is not UTF-8 text or cannot be read, a file changed its mode, or a submodule or link changed
- GitHub's list of files may be cut short, or the text passes 400,000 characters
- Claude refuses, fails, is cut off, takes over 10 minutes, or another model answers
- the answer is malformed, too long, contradicts itself, or holds text that looks like a secret

Nothing is posted when the pull request is closed, is not into `main`, comes from a fork, or moved after it was read. The same goes for a re-run and a run off `main`: start a new run instead.

## What it cannot do

- **It runs nothing**, and sees only the title, the description and the changed files. A fault that shows only in another file, or only when the code runs, is missed.
- **It can be misled.** The change may be written to persuade it. Its approval proves nothing, so never make its check a condition for merging.
- **It is not private.** The run's summary and log are as public as the repository, and the change is sent to Anthropic.
- **It cannot vouch for `main`.** Whoever can change this folder or the workflow on `main` can change what it does with its keys.
- **It knows common formats of secret**, not every one, when it searches Claude's answer.

## Set it up

A person does this, in this order. Each environment is closed before its key goes in.

1. In the repository's settings, under Environments, create `agent-review-model`. Allow only the branch `main` to deploy. Turn off "Allow administrators to bypass configured protection rules". Add `RyxnThompson` as required reviewer, with "Prevent self-review" off, so that Ryan can approve his own run.
2. Check that `agent-review-post` also allows only `main`, with no administrator bypass. It already holds the secret `REVIEWER_APP_KEY` and the variable `REVIEWER_APP_CLIENT_ID`.
3. In the Claude Console, create a workspace for this alone, set its spend limit, and create a key in it.
4. Add that key to `agent-review-model` as the environment secret `ANTHROPIC_API_KEY`. Neither key may ever be a repository secret: a workflow on any branch could then read it.
5. Copy `agent-review.yml` to `.github/workflows/agent-review.yml`, in a pull request that a person reviews.

To try it, start with a merged pull request whose findings are known. Under Actions, choose `agent-review`, then "Run workflow" on `main` with its number, and approve the use of `agent-review-model` when GitHub asks. The verdict is in the run's summary. The second job ends with "is not open, so nothing was posted".
