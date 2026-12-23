---
title: "Who decides each gate"
description: "Who is accountable for a plan, a merge and a release in this repository, and what the record of it can and cannot show."
icon: lucide/signature
---

Agents plan, build and review changes to this repository. A person decides three things: that a plan may be built, that a change may merge, and that a release may go out. This page says who that person is, what counts as their decision, and how far to trust the record of it.

To read the record of one issue, run this in a clone, with GitHub's `gh` signed in:

```bash
python3 -m tools.loop.story 347
```

It reads GitHub's records, works the answer out again each time, and stores nothing.

## Who is accountable

**The owner that the gate policy names, for all three gates, whoever wrote or merged the change.** The policy is one file, `tools/loop/gates.toml`, read from `main`:

| Gate      | What the owner decides         | What counts as their decision                                                      |
| --------- | ------------------------------ | ---------------------------------------------------------------------------------- |
| `plan`    | This card may be built         | Their approving review of the final commit of the pull request that holds the card |
| `merge`   | This change may go into `main` | Their approving review of the final commit of the pull request, before its merge   |
| `release` | This version may be published  | Their approval of the upload to PyPI, in the release's own workflow run            |

Each gate's value is `person`, and nothing else is accepted: no rule decides a gate. Any other value, a missing gate or an unknown setting is read as `person`, and the story says that it was not accepted.

One owner is one named person, not a second reviewer. GitHub does not let anyone approve their own pull request, so nobody else approved the owner's own work: the story says `missing`, and `merged by its author` if the owner merged it too.

## What counts, and what does not

- **Only the exact version.** A new commit needs a new approval, and "Update branch" makes a new commit.
- **Only the owner's newest verdict.** A later Request changes ends an approval, and so does dismissing the approval.
- **Never a merge,** a label, a comment, or a review by any other account.
- **Never an approval in the second of the merge, or after it.**
- **Every merged change needs its own approval.** For a plan, one approved version of the card is enough. "Card on main now" then says whether `main` holds that version (`as approved`) or another (`changed`).

## What the words mean

- **`yes`:** the records show the owner's approval of that exact version.
- **`missing`:** the records do not show approval under this policy. It does not mean that the work was unauthorised at the time. Today's policy also judges work from before there was a policy.
- **`not shown`:** the owner's account approved, and the records cannot show more. Either agents used that account too then, before 21 December 2026 at 22:19 UTC, or no push record shows which version was approved, as for a branch in another repository.
- **`not read`:** a record could not be read, so there is no answer. The story names the record and exits with code 6. With no policy file on `main`, or one that names no usable owner, every gate is `not read`.

"Changed by a person" is about one thing: whether the owner asked for changes before the merge, or refused the upload.

## What the record rests on

**Which version was approved rests on two times that GitHub stamps itself:** when a commit reached the branch, and when the approval was given. The commit that a review names is not enough, because GitHub changes it when it moves an approval to a newer commit. Dates inside commits are not used, because whoever makes a commit chooses them.

**When a release was approved** is the time its deployment was queued, because the approval itself has no time.

## What it cannot show

- **More than GitHub knows.** The record is only as trustworthy as GitHub's own records. It is not signed, and no copy is kept.
- **Who was at the keyboard.** Whoever can use the owner's account can approve. "Written by" is an account too, not proof of who typed the change.
- **That a gate held.** An administrator can go round one. The story then says `missing`, after the fact: it stops nothing.
- **That the approval was a careful one.** It shows that the owner approved, not what they read.

## Who may change the policy

A merged change to the policy file is judged by the policy that `main` held before it, so it cannot choose its own approver. There are two exceptions:

- The change that first brings the policy file is judged by the policy it brings.
- So is a change that deletes the file and adds another under a new name, once the story reads that name.

That is why the policy file belongs in GitHub's code owners file, with a rule on `main` that requires a code owner's review. The story only reports. Such a rule can stop a merge.
