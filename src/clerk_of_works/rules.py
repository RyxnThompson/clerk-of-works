"""Plain-English explanations for `clerk explain <rule>`.

Every block should teach: what the rule is, why it exists and how to fix it.
"""

from __future__ import annotations

RULES: dict[str, dict[str, str]] = {
    "secrets": {
        "what": "A line looks like a password, token, key or credentials in a URL. In YAML, "
        "settings files, Dockerfiles and shell scripts a value counts without quotes too.",
        "why": "Anything committed to git stays in its history. A leaked secret has to be "
        "treated as compromised, even if you delete it later.",
        "fix": "Remove it and load it from a secret manager or environment variable instead. "
        "If it was real, rotate it now. For a genuine false positive in YAML, a script or code, "
        "a person adds the comment `clerk:allow-secret` to that line. Elsewhere a comment can "
        "become part of the value: reword a sample (`change-me`), or a person lists the file in "
        "[paths] secrets_allow, which turns the secret check off for all of it.",
    },
    "forbidden-files": {
        "what": "A file type that usually holds secrets or state, such as .env, a private key, "
        "Terraform state, or a login file (.netrc, .pypirc, .pgpass, .git-credentials, "
        ".htpasswd, kubeconfig, *.ppk, *.kdbx, and those of AWS and Docker).",
        "why": "These files are a common source of leaked credentials and should never be in git.",
        "fix": "Unstage it, add it to .gitignore, and commit a .env.example with placeholder "
        "values instead.",
    },
    "protected-paths": {
        "what": "An attempt to change the clerk rules, agent hooks and settings, agent "
        "instruction files (AGENTS.md, CLAUDE.md, steering), MCP servers or CI config. Or a "
        "report, after a tool call or when the agent stops, that one of them, a git hook or "
        "core.hooksPath is not as it was when the session began, whatever changed it.",
        "why": "If an agent could edit its own guardrails, the guardrails would mean nothing. A "
        "report accuses nobody: a merge or your own edit causes one too.",
        "fix": "A person makes this change and gets it reviewed, like any other change to "
        "team rules. After a report, check that you expected the change.",
    },
    "hook-bypass": {
        "what": "An agent running a people-only command such as `clerk accept`, or typing "
        "a Clerk-Accepted line in a `git commit` or `git merge` command. A line it writes to "
        "a file or in an editor is not blocked. A command that skips or redirects git hooks "
        "is not blocked before it runs: `unchecked-commit` reports the commit it makes. A "
        "force push is not blocked either: the hosting platform's branch rule refuses it, if "
        "you have turned it on.",
        "why": "Bypassing a failing check hides the problem instead of fixing it.",
        "fix": "Fix what the check found.",
    },
    "protected-change": {
        "what": "A change adds, edits, deletes, moves or replaces a file that decides how work "
        "is checked or what agents are told: the clerk's settings, agent rules and hooks, CI "
        "config, the list of code owners, and any other path in [paths] protected or reported. "
        "protected-paths is another rule: it stops an agent editing one in its session.",
        "why": "Such a change can weaken the checks that judge it, so a person should know of "
        "it. It is only a report: it fails no check and refuses no push, whatever the settings "
        "or an acceptance say. A branch that edits the job that runs the clerk can hide this "
        "report. An edit to the file a link points to is not named either.",
        "fix": "A person reviews the change before it is merged. To enforce that, have the "
        "platform that hosts the repository require an approval from the owner of these files.",
    },
    "policy-change": {
        "what": "A branch changes the clerk config (.clerk/config.toml), adds git attributes "
        "(binary, -diff) that stop git showing a file's changed lines, or commits the local "
        "list of accepted findings (.clerk/local/accepted.json).",
        "why": "A branch is judged by its base branch's policy, so it cannot relax the rules "
        "for itself. The change is still reported, for the person who reviews the branch. It "
        "fails no check and refuses no push, whatever the settings or an acceptance say.",
        "fix": "A person reviews the change before it is merged: the merge is what accepts it. "
        "Remove attributes that were added only to quieten the clerk.",
    },
    "unchecked-commit": {
        "what": "A commit in the branch has no Clerk-Checked line, which the clerk's commit "
        "hook adds to every commit it sees. A commit that changes no files, or whose committer "
        "address is in [provenance] platform_committers (GitHub's web editor by default), is "
        "named in a note instead.",
        "why": "Agent hosts and fresh clones often run without the clerk's git hooks, and "
        "nothing else says so. Then the local checks were probably skipped for that commit. "
        "It is a signal, not a control: anyone can type the line or set a committer address.",
        "fix": "Install the clerk's git hooks (`clerk init` or `mise run hooks`) and make the "
        "commit again: an acceptance does not clear this, and is shown as a claim. Keep commit "
        "messages when squash merging, or the mark is lost. Turn on with [provenance] "
        "require_checked.",
    },
    "change-size": {
        "what": "More changed lines than the team's limit (default: warn above 400, block above "
        "800). Test files are not counted by default, and the finding gives source and test "
        "lines separately.",
        "why": "Studies of code review show reviewers find far fewer problems once a change "
        "goes beyond 200 to 400 lines. A limit that counts tests is cheapest to meet by "
        "writing fewer of them, so by default it never rewards writing fewer tests.",
        "fix": "Split the work into smaller steps that each make sense on their own. Keep the "
        'tests. Lockfiles and snapshots do not count. Set [limits] change_count = "all" to '
        "count test files too.",
    },
    "test-weakening": {
        "what": "Assertions removed while source code changed, a test file deleted, or a test "
        "skipped. The count is net, against the branch's base, at commit and in CI alike: "
        "the tests are left with fewer assertions than the base has.",
        "why": "AI agents sometimes make tests pass by weakening them. That gives false "
        "confidence.",
        "fix": "Keep the test and fix the code. Change a test only when the requirement "
        "really changed, and say so in the commit.",
    },
    "todo-without-ticket": {
        "what": "A TODO, FIXME, XXX or HACK comment with no ticket reference.",
        "why": "Untracked TODOs pile up and are never done.",
        "fix": "Link a ticket (for example ABC-123 or #42), or do the work now.",
    },
    "untested-change": {
        "what": "A change adds [limits] untested_lines (20) or more lines of code outside "
        "tests and changes no test file. Folders under [paths] tests_optional, such as "
        "migrations, scripts and examples, do not count.",
        "why": "AI agents write code faster than tests, and code nobody tested is where "
        "regressions hide. A test written with the change is the cheapest one to write.",
        "fix": "Add or update a test that would fail without the change. If existing tests "
        "already cover it, say which in the commit message.",
    },
    "commented-out-code": {
        "what": "Two or more added comment lines in a row that read as code: calls, "
        "assignments, keyword statements, or lines ending in ; { or }.",
        "why": "Agents often comment code out instead of deleting or fixing it. It confuses "
        "readers, rots, and nobody dares remove it. Version control already keeps old code.",
        "fix": "Delete it, or fix it and switch it back on. Examples in comments are fine "
        "when introduced by a line ending in a colon, such as `Example:`.",
    },
    "debug-statements": {
        "what": "Debug output left in source code: print(), console.log(), debugger, "
        "breakpoint(), System.out.println, fmt.Println, var_dump and similar, in any common "
        "language. Text inside strings and comments does not count.",
        "why": "Leftover debug output leaks data into logs and clutters the code.",
        "fix": "Remove it or use your logger. Files whose job is printing, such as a CLI, can "
        "be listed under paths.debug_allow in .clerk/config.toml.",
    },
    "not-checked": {
        "what": "The clerk could not read something it judges by. A changed path: git reported "
        "a status the clerk does not know, a git command failed, or an object could not be read. "
        "Or .clerk/config.toml: the file cannot be read, or a setting in it cannot be used "
        "(a wrong value, a misspelt name, a name in the wrong place), so the default stands in "
        "for that part. A name the clerk does not know at all only warns.",
        "why": "A pass must mean the change was read, and judged by the rules the project asked "
        "for. What nobody read is said, and blocks, rather than counted as checked.",
        "fix": "Make the change readable to git, or have a person correct the config, and check "
        "again. For a setting from a newer release, update the clerk. No setting lowers this "
        "finding and no acceptance clears it.",
    },
    "binary-text": {
        "what": "A text file has a NUL byte in its first 8000 bytes (a stray one in source, "
        "or UTF-16 that is mostly ASCII), so git and code review show it as a binary file "
        "with no lines.",
        "why": "A reviewer cannot read what they are not shown. The clerk reads such a file "
        "as text, so the other checks still see its lines, and says so here.",
        "fix": "Remove the NUL byte, or save the file as UTF-8. Real binary files (images, "
        "compressed archives, compiled code) are not reported.",
    },
    "unknown-binary": {
        "what": "A changed file is not text, and its start matches no binary format the clerk "
        "knows: common images, fonts, PDF, archives, compiled programs and libraries, SQLite, "
        "audio and video. A match does not count when the file's name ends like code or a "
        "script, or its first line is `#!`.",
        "why": "A few control bytes in a comment make git and code review show a source file as "
        "binary, with no lines, and it still runs. Only the secret scan read this file, so the "
        "clerk says so rather than let it pass as checked.",
        "fix": "If it is source, save it as UTF-8 text without the control bytes. If it is real "
        "data, a person can accept the finding, until the file changes again, or mark the path "
        "`binary` in .gitattributes on the main branch.",
    },
    "agents-md-size": {
        "what": "AGENTS.md is longer than the limit (default 100 lines).",
        "why": "Research found long context files make agents slower and more expensive "
        "without making them more successful.",
        "fix": "Keep only what an agent cannot work out from the code. Move detail into "
        "skills that load when needed.",
    },
    "loop-detected": {
        "what": "The agent made the same tool call three times in a row.",
        "why": "Repeating the same action rarely gives a different result and burns time and "
        "tokens.",
        "fix": "Read the error again, change approach, or ask the user.",
    },
    "shared-core": {
        "what": "An agent tried to edit a file many branches depend on, such as a migration, "
        "schema or API contract, without a person's approval.",
        "why": "Parallel changes to shared contracts merge cleanly but break each other. "
        "Contract changes should be deliberate and land on main first.",
        "fix": "A person runs `clerk approve <path>` (globs work) to let agents edit it in "
        "this worktree, then `clerk approve <path> --revoke` afterwards. Set the list in "
        "[paths] shared_core.",
    },
    "lockfile-edit": {
        "what": "An agent tried to write a lockfile such as package-lock.json directly.",
        "why": "Lockfiles are generated. Hand edits and hand-merged conflicts leave installs "
        "that do not match the manifest.",
        "fix": "Change the manifest and run the package manager. On a merge conflict, take "
        "either side and regenerate.",
    },
    "decision-log": {
        "what": "A change removed or rewrote lines in .clerk/decisions.md.",
        "why": "The log is the team's shared memory of why things are the way they are. "
        "Rewriting history hides past reasoning and causes merge conflicts.",
        "fix": "Restore the old lines. To change a decision, add a new one with "
        "`clerk decide` that says it supersedes the old one.",
    },
    "diff-coverage": {
        "what": "Too few of the lines this change adds are run by the tests, measured from "
        "your test tool's coverage report. A changed file the report leaves out, or an "
        "exclusion marker added on a changed line, is reported too.",
        "why": "Untested new code is where defects land. Judging only changed lines keeps old "
        "code from blocking you and stops new gaps hiding in a healthy overall number. "
        "Google's guidance: 60% acceptable, 75% commendable.",
        "fix": "Add tests that run and check the listed lines. Thresholds are in [coverage]. "
        "Coverage shows code ran, not that it was checked, so pair it with real assertions.",
    },
    "mutation": {
        "what": "A small deliberate bug was put into a changed line, for example `<` turned "
        "into `>=`, and every test still passed.",
        "why": "Coverage shows a line ran, not that a test checked its result. Mutation "
        "testing is a far better guide to whether tests catch real faults (Just et al., 2014). "
        "Google shows surviving mutants in code review rather than demanding a score.",
        "fix": "Add or strengthen a test so it fails when that line is wrong. If the mutant "
        "makes no real difference, the code may be simpler than it looks.",
    },
    "dependency-unpinned": {
        "what": "A new dependency has no version limit (none, `*` or `latest`). In Terraform, a "
        "registry module or provider without `version`, or a git module without `?ref=`.",
        "why": "Any future release, including a compromised one, would install without review.",
        "fix": "Give a version range and commit the lockfile so installs are reproducible.",
    },
    "dependency-source": {
        "what": "A new dependency installs from git, a URL or a local path, not a registry. A "
        "Terraform git module pinned with `?ref=` is fine: that is how internal modules are "
        "shared without a private registry.",
        "why": "It skips the registry's versioning and provenance (SLSA), and the code behind "
        "a branch or URL can change without notice.",
        "fix": "Use a published release. If you must, pin to a commit or tag and say why.",
    },
    "lockfile-drift": {
        "what": "A manifest gained dependencies but its lockfile did not change. In Terraform, "
        "providers were added but `.terraform.lock.hcl` was not updated.",
        "why": "Without the lockfile, other machines and CI resolve different versions.",
        "fix": "Run the package manager's install and commit the updated lockfile.",
    },
    "dependency-missing": {
        "what": "`clerk deps` found a new dependency that does not exist on its registry: PyPI, "
        "npm, crates.io, the Go proxy, or the Terraform Registry for modules and providers.",
        "why": "AI tools invent package names: at least 5.2% for commercial models and 21.7% "
        "for open-source models (Spracklen et al., 2025). Attackers register those names.",
        "fix": "Find the real package name. Never install a name you cannot trace.",
    },
    "dependency-new": {
        "what": "`clerk deps` found a new dependency first published very recently.",
        "why": "A squatted, invented or typo name is usually new. Most real, widely used "
        "packages have a history.",
        "fix": "Check it is the package you meant, who publishes it and why it is so new. "
        "Set [deps] min_age_days to tune.",
    },
    "a11y-img-alt": {
        "what": "An <img> tag without an alt attribute.",
        "why": "Screen reader users get no description, or hear the file name. WCAG 2.2 "
        "success criterion 1.1.1, the standard under the Public Sector Bodies Accessibility "
        "Regulations 2018.",
        "fix": 'Describe what the image shows in alt="...". If it is purely decorative, use '
        'alt="" so assistive technology skips it.',
    },
    "a11y-html-lang": {
        "what": "An <html> element without a lang attribute.",
        "why": "Screen readers pick pronunciation from the page language (WCAG 2.2, 3.1.1).",
        "fix": 'Add lang="en", or lang="cy" for Welsh pages.',
    },
    "a11y-positive-tabindex": {
        "what": "A tabindex greater than 0.",
        "why": "It forces a focus order that rarely matches the visual order, which confuses "
        "keyboard and screen reader users (WCAG 2.2, 2.4.3).",
        "fix": "Put elements in a logical order in the page. Use tabindex 0 or -1 only.",
    },
    "tracking-consent": {
        "what": "Code that loads analytics or tracking, such as Google Tag Manager or Hotjar.",
        "why": "Under PECR and UK GDPR, non-essential cookies and similar tracking need the "
        "user's consent before they are set.",
        "fix": "Load the script only after the user accepts analytics cookies, for example "
        "with the GOV.UK Design System cookie banner pattern. Check with your data protection "
        "officer.",
    },
    "insecure-http": {
        "what": "An http:// link to a real host in code or configuration.",
        "why": "Unencrypted traffic can be read or changed in transit. Government Secure by "
        "Design and NCSC guidance expect data in transit to be encrypted.",
        "fix": "Use https://. Local addresses, example domains and XML namespaces are ignored.",
    },
    "swallowed-error": {
        "what": "An error handler that catches everything and does nothing: a bare `except:` "
        "or `except Exception: pass` in Python, an empty untyped or root-type `catch` in C#, "
        "C++, Dart, Java, JavaScript, Kotlin, PHP, Swift or TypeScript, an empty "
        "`if err != nil {}` in Go, or a bare `rescue` or `rescue nil` in Ruby. Not checked "
        "in Rust or Scala, where discarding a result (`let _ =`, `.ok()`) cannot be told "
        "apart from deliberate code without knowing its type.",
        "why": "It makes failures vanish instead of handling them, so bugs surface later as wrong "
        "data or silent outages. Agents often add one to make an error message go away.",
        "fix": "Handle or log the error, or catch only the specific error you expect. If "
        "ignoring it really is safe, add a comment saying why, and the check will accept it.",
    },
    "invented-import": {
        "what": "Code imports a module of this project that does not exist: relative and "
        "own-package imports in Python, JavaScript and TypeScript, Go imports under the "
        "go.mod module, Java, Kotlin and Scala imports under the project's package root, C# "
        "`using` under its namespace root, PHP PSR-4 `use` and `__DIR__` includes, Ruby "
        "`require_relative`, Rust `mod`, C or C++ quoted includes, and Terraform modules "
        "whose `source` is a local folder.",
        "why": "AI tools often call a helper that sounds right but was never written. The code "
        "fails as soon as it runs, and if tests do not cover it, that is in production.",
        "fix": "Check the module name and path. If the module is meant to be new, write it. "
        "Third-party packages are checked by `clerk deps` instead.",
    },
    "security-issue": {
        "what": "`clerk scan` found a likely security flaw in the lines this change adds, "
        "such as injection, unsafe deserialisation or a weak cryptographic choice. The rule "
        "name says which.",
        "why": "These are the flaws OWASP ranks highest, and AI-written code repeats insecure "
        "patterns from its training data. High-severity results block; others warn.",
        "fix": "Fix the flaw the rule describes. If it is a false alarm, add `# nosemgrep` "
        "(or `// nosemgrep`) on the line with a reason, so a reviewer can see why.",
    },
    "security-scan": {
        "what": "The security analysis `clerk scan` runs did not run or did not finish: Semgrep is "
        "missing, cannot start, timed out, stopped with an error or printed no report. In CI "
        "this blocks, whatever the config says; elsewhere it warns. A scan that finished but "
        "lists errors, such as a file it could not read, only warns.",
        "why": "A scan that did not run must never look like a scan that passed.",
        "fix": "Install Semgrep (`pip install semgrep`), allow access to semgrep.dev, or list "
        "local rule files in [security] semgrep_configs.",
    },
    "complexity": {
        "what": "A new or changed function, in any common language, has more independent "
        "paths through it than [limits] complexity allows (10 by default).",
        "why": "Each path needs its own test, and reviewers lose track past about ten. McCabe "
        "proposed 10 as the limit; NIST's structured testing guidance uses the same figure.",
        "fix": "Split the function, return early instead of nesting, or replace long if/else "
        "chains with a lookup. Python scores match ruff's C901.",
    },
    "long-function": {
        "what": "A new or changed function has more lines of code than [limits] "
        "function_lines allows (60 by default). Blank and comment lines do not count.",
        "why": "A long function usually does several jobs, which makes it hard to name, test "
        "and change safely. AI tools tend to add to a function rather than split it.",
        "fix": "Split it into smaller functions that each do one thing. Tests are not judged.",
    },
    "deep-nesting": {
        "what": "A new or changed function has control blocks (if, for, while, try...) nested "
        "deeper than [limits] nesting allows (4 by default).",
        "why": "Each level is another condition a reader must hold in mind. Deep nesting is "
        "one of the strongest signs of code that is hard to understand.",
        "fix": "Return early for the unusual cases, or move inner blocks into functions.",
    },
    "many-parameters": {
        "what": "A new or changed function takes more parameters than [limits] parameters "
        "allows (5 by default). self, this and receivers do not count.",
        "why": "Long parameter lists are easy to call in the wrong order and usually mean the "
        "function does too much or a concept is missing.",
        "fix": "Group parameters that travel together into one object, or split the function.",
    },
    "duplication": {
        "what": "Six or more added lines repeat a block that already exists in the repository.",
        "why": "Copied code means fixing the same bug in several places. AI tools copy more "
        "than people do because they rarely know the existing helper is there.",
        "fix": "Call or extract the existing code. Tests are not judged.",
    },
    "unused-code": {
        "what": "A new definition nothing in the repository refers to: a module-level Python "
        "function or class, or in other languages a definition no other project could call "
        "(unexported Go names, non-exported JavaScript and TypeScript, `private` members, "
        "non-`pub` Rust items, `static` C functions, Ruby methods under `private`), or a "
        "Terraform variable or local nothing in its module uses.",
        "why": "Speculative code is common in AI changes: it has to be reviewed, tested and "
        "maintained, but does nothing.",
        "fix": "Use it or leave it out until it is needed. In Python, public API for other "
        "projects goes in `__all__`; in other languages only private code is judged.",
    },
    "retry-budget": {
        "what": "The same test command has failed many times in a row in one agent session.",
        "why": "After a few failed attempts, an agent usually starts guessing: weakening tests, "
        "adding special cases or rewriting working code. A person is cheaper than that.",
        "fix": "Stop and summarise what was tried. A person can pick a new approach, then start "
        "a fresh session. Tune it with [loops] retry_budget.",
    },
    "scope-fence": {
        "what": "An agent tried to write outside the project, or outside the paths its task "
        "allows (`clerk task start ... --scope`).",
        "why": "Silent scope creep is a common way AI changes go wrong: small edits to unrelated "
        "code that nobody asked for and nobody reviews closely.",
        "fix": "Keep to the task's scope. A person can widen it with `clerk task scope <id> "
        "<paths>`. The system temp folder is always allowed.",
    },
    "ci-step": {
        "what": "The pre-push ci step could not judge a pushed branch, for example because "
        "it could not make a clean copy of the commit.",
        "why": "A push the step did not judge must not pass as if it had: CI may still fail it.",
        "fix": "Retry the push. If it keeps failing, run `git worktree prune` and check disk "
        "space.",
    },
    "merge-gate": {
        "what": "Your branch does not merge cleanly onto the latest main, or the tests or lint "
        "fail once it is merged.",
        "why": "Two branches can each pass alone and still break main together, for example "
        "when one renames a function the other starts calling.",
        "fix": "A failing command has two likely causes. If it is a set-up problem, for example "
        "a wrong tool version on PATH, fix the environment and run it again. Otherwise another "
        "change probably clashes: rebase onto main, run the failing command locally and fix the "
        "clash. Set the commands in [team] gate_commands if the detected ones are wrong.",
    },
    "overlap": {
        "what": "Another unmerged branch changes some of the same files as yours.",
        "why": "Two people unknowingly changing one area is the most common source of painful "
        "merges and silent conflicts.",
        "fix": "Talk to whoever owns the other branch and agree an order, or wait for it to "
        "merge and rebase.",
    },
    "conflict": {
        "what": "Two branches have real merge conflicts (not just overlapping files).",
        "why": "A textual conflict means the branches cannot be merged without manual "
        "resolution. The longer both grow, the harder the resolution.",
        "fix": "Rebase one branch onto the other, or coordinate who merges first.",
    },
    "conflict-unchecked": {
        "what": "git merge-tree could not compare two branches (e.g. a bad ref or error).",
        "why": "Without a merge-tree result, the clerk cannot tell whether the branches "
        "conflict. This is not a conflict, but a gap in coverage.",
        "fix": "Check that both branches exist and share history with the base branch.",
    },
    "shared-core-change": {
        "what": "An active branch changes a shared-core file (proto, schema, migration).",
        "why": "Shared-core files affect many consumers. A change there can silently break "
        "other branches even when the merge is textually clean.",
        "fix": "Coordinate: review the shared-core change before other branches diverge further.",
    },
}


def explain(rule: str) -> str:
    if not rule:
        return "Rules: " + ", ".join(sorted(RULES)) + "\nUsage: clerk explain <rule>"
    entry = RULES.get(rule)
    if entry is None:
        return f"unknown rule '{rule}'. Known rules: {', '.join(sorted(RULES))}"
    return f"{rule}\n\nWhat: {entry['what']}\nWhy:  {entry['why']}\nFix:  {entry['fix']}"
