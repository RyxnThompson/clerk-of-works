---
title: "How the checks work"
description: "How the checks read code in many languages with only the standard library."
icon: lucide/scan-search
---

How the change checks read code in many languages with only the standard library, and why each behaves as it does. [Checks](../reference/checks.md) lists every rule and its default.

## Code shape

Six checks look at the shape of what a change adds, in every common language, with the standard library only. A small reader (`code.py`) finds functions the way cross-language tools such as lizard do: it blanks strings and comments, then reads brace languages by their `{` blocks, telling functions (a parameter list, a function keyword or an arrow) from control blocks (`if`, `for`, `catch` ...) by keyword, reads Ruby from `def` to its matching `end`, and uses Python's own parser for Python. It was checked against Java, Go, Ruby, Rust, PHP, C#, Kotlin and JavaScript projects (spring-petclinic, gorilla/mux, sinatra, walkdir, Slim, eShopOnWeb, okio, morgan) until every function span it reported was right.

From that, four checks judge each new or changed function outside tests: complexity (1 plus each `if`, loop, `case`, `catch`, `&&` and `||`; for Python, exactly ruff's C901), length in lines of code, depth of nested control blocks, and number of parameters. Nested functions and lambdas count towards the function holding them, as ruff and lizard count them.

Duplication hashes every run of six meaningful lines (ignoring blanks, comments, imports, brackets and runs of near-identical lines) and compares added code with every tracked code file outside tests.

Unused code looks for new definitions that nothing names, using `git grep`: module-level Python functions and classes, and in other languages only definitions no other project could call (unexported Go names, non-exported JavaScript, `private` members, non-`pub` Rust items, `static` C functions and Ruby methods under `private`), skipping any with an annotation or attribute, because frameworks call those by name. It runs only on a whole branch, because "small and often" means a function is often added one commit before its caller.

## Coverage of changed lines

`clerk coverage` reads the report the project's own test tool writes (Cobertura, JaCoCo or LCOV, parsed with the standard library) and measures diff coverage: the share of executable lines the change adds that the tests run. Old code never blocks a change, and a healthy overall number cannot hide an untested new feature.

Report paths are matched on their endings, so absolute, package and source-root paths all work. Code files missing from the report are flagged separately, because a file no test loads is usually not listed at all.

## Mutation testing

`clerk mutate` mutates only the lines a branch adds, one operator flip per line first for breadth, spread across files, capped at `max_mutants`. Comparisons need spaces either side, so generics and arrows are left alone, and strings, docstrings and comments are blanked first (Python through `tokenize`, other languages by line and block-comment masking).

Mutants live in a throwaway detached worktree, so the developer's files are never touched. Each run gets a timeout of three times the clean test run, and a hang counts as caught. Survivors are warnings by default, as at Google. Running it on its own code found two real gaps in this repository's tests.

## Dependencies

Dependency checks read manifests in the diff (package.json, requirements files, pyproject.toml, Cargo.toml, go.mod). Offline checks run on every commit: unpinned versions, git, URL or path sources, and a lockfile that did not change with its manifest.

`clerk deps` is the one online command. It looks each new registry dependency up with the standard library's HTTP client, blocks names that do not exist (the main defence against invented package names) and warns on packages first published within `min_age_days`, since a squatted name is usually new. Registry URLs are configurable for mirrors. A network failure warns rather than blocks.

## Security analysis

`clerk scan` runs Semgrep (OWASP rules by default, telemetry off) rather than a scanner of our own, and turns its results into findings on what a change caused, so existing issues never block new work and `--all` audits everything. High-severity results block. A scan that cannot run, or that stops before it finishes, is reported with the reason, beside any findings it did return. In CI that fails the job, whatever the config says; on a person's or agent's own machine it is a warning.

**Which flaws belong to a change.** One with a new line anywhere in it, or with a line taken out of it. For any other flaw in a changed file, the clerk scans the old version of the file too, under its old name. The flaw is old only if that scan finds the same one at the lines it came from. So a flaw made by deleting a check, or by an edit elsewhere in the file, is reported, and a moved one is not.

**Which files were read.** Semgrep passes over some files without a word, so the clerk names each changed file that could hold code and was not read (`security-scan: not read: ...`), and then never says that no issues were found. It is a warning where someone can cure it: a wrong ending, a script that is not executable, an encoding other than UTF-8, or edited lines that Semgrep cannot parse. It is a notice, which fails nothing, for a link, a submodule, a kind of file Semgrep has no language for, or lines it cannot parse that the change did not edit. Text, settings and pictures are not named, unless Semgrep fails on one: then that is a notice.

**What it does not say.** Code under an ending Semgrep does not know gets only the notice. A language that the loaded rules say little about counts as read. An old flaw that a change to another file made worse is not reported.

It is a separate command, not part of `clerk check`, because it needs an external tool and takes seconds rather than milliseconds. The pipeline templates run both.

## Terraform

Terraform is configuration, not a programming language, so the function rules do not apply: it has no functions. Everything else does, through a small reader (`terraform.py`) that finds modules, provider requirements, variables and locals by brace depth on the masked file. Strings, heredocs and `${...}` templates are masked first, including quotes nested inside templates.

Dependency rules cover registry modules and providers without a version, git modules without `?ref=`, and providers added without updating `.terraform.lock.hcl`. `clerk deps` asks the Terraform Registry whether modules and providers exist, using the registry protocols' version lists, which any registry serves; addresses on other hosts, such as a private registry, are left alone.

A local module `source` must be a folder of Terraform files, and a variable or local must be used as `var.name` or `local.name` in its own module folder. State files and `.terraform/` folders are red-line forbidden files, because state holds secrets in plain text. Infrastructure code is exempt from `untested-change` by default, because most teams do not test it yet; `!**/*.tf` under `[paths] tests_optional` turns that off.

This was checked against terraform-aws-modules' VPC and EKS modules: no false made-up modules, unpinned dependencies or unused variables, and the commented-out code it found was real.

## Standards packs

A pack is a folder in `src/clerk_of_works/packs/` with a `pack.toml` of settings and a `SKILL.md` of guidance. Settings merge between the defaults and the project's config, so a project can always loosen or tighten a pack (red lines excepted).

Pack checks ship switched off and read only added lines, so existing pages never block a change. They are narrow patterns that are right when they fire, not a substitute for axe or manual accessibility testing. Guidance lives in a skill rather than `AGENTS.md`, so it costs tokens only when a task needs it, and it says which duties apply to whom instead of treating everything as mandatory everywhere.
