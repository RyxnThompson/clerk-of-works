# Security policy

The clerk guards other people's code, so a flaw in it matters. Thank you for reporting one responsibly.

## Reporting a vulnerability

Please do not open a public issue for a security problem.

- Use GitHub's private vulnerability reporting: the **Security** tab, then **Report a vulnerability**.
- If that is not available, contact the maintainer privately through their GitHub profile and ask for a secure way to send details.

Include what you found, how to reproduce it, and the impact you expect. A proof of concept helps, but please do not include real secrets or personal data.

## What to expect

- An acknowledgement, aiming for within 5 working days.
- An assessment and a plan, kept private until a fix is available.
- Credit in the changelog when the fix is released, if you would like it.

## Supported versions

The clerk is pre-release. Only the latest release and `main` receive security fixes.

## Scope

Examples of what counts:

- a way for an agent, file or payload to bypass a red line (secrets, forbidden files, protected paths, hook bypass)
- a detected secret's value appearing in any output, including SARIF, Code Quality or JSON
- code execution or file writes outside the repository through hooks, the launcher, the merge gate or mutation testing
- dependency checks that can be tricked into passing an invented package

Known limits, not vulnerabilities: the agent hooks are early feedback, and the commit hook and CI are the boundary. The hooks judge a tool call before it runs, so they cannot refuse a change between check and write (a swapped symlink, another process). They read commands, not running programs, so they cannot refuse a file written by a script, or a protected path built at run time. A protected file or git hook changed in any of these ways is reported after the call and when the agent stops, with [limits](docs/explanation/runtime-guards.md#changes-to-protected-files-and-git-hooks); any other file is not seen until commit and CI. At commit and in CI a change to a protected file is reported, not refused: Clerk names the file, and your platform's code-owner review enforces a person's approval, if it is turned on. A branch that edits the job that runs Clerk can hide that report, a typed `Clerk-Checked` line is believed, and an edit to the file a link points to, or a link outside the folders in the protected patterns, is not named. Reports of a way round the command reader are still welcome. Red lines cannot be accepted with a commit trailer, because CI cannot tell who wrote one; a way to get a red-line finding past CI without a visible exception in the change is in scope.

Hooks fail open by design when the clerk itself errors, so that a clerk bug cannot stop someone's work: git hooks and CI still check every change. A report showing that this design can be abused is in scope.

This policy follows the vulnerability disclosure expectations in the UK [Software Security Code of Practice](https://www.gov.uk/government/publications/software-security-code-of-practice).
