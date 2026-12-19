---
title: "Clerk of Works"
description: "What Clerk of Works does and how its documentation is organised."
icon: lucide/house
---

AI coding tools are fast but unreliable: they invent package names, leave secrets in code, delete tests to make things pass, and declare the job done when it is not. Clerk of Works catches those mistakes with deterministic checks that run inside the agent as it works, before each commit and in CI.

It works with any coding agent (Claude Code, GitHub Copilot, Kiro, or anything that uses git). The command is `clerk`.

New to it? Start with [Try it in 10 minutes](tutorials/try-it-in-10-minutes.md).

## How these docs are organised

<div class="grid cards" markdown>

-   :lucide-graduation-cap:{ .lg .middle } **[Tutorials](tutorials/index.md)**

    ---

    Learn by doing, from nothing to a working setup.

-   :lucide-list-todo:{ .lg .middle } **[How-to guides](how-to/index.md)**

    ---

    Get a specific job done: install, set up a project, work in a team, publish findings in CI.

-   :lucide-book-marked:{ .lg .middle } **[Reference](reference/index.md)**

    ---

    Look up a command, a check or a setting.

-   :lucide-lightbulb:{ .lg .middle } **[Explanation](explanation/index.md)**

    ---

    Understand how it works and why it was built that way.

</div>

## Contributing to the clerk

If you are changing the clerk itself, read [Product principles](explanation/product-principles.md) first, then the [review checklist](reference/review-checklist.md). [Architecture](explanation/architecture.md) and the [code map](reference/code-map.md) show where things live. [Add an eval case](how-to/add-an-eval-case.md) and [Extend the clerk](how-to/extend-the-clerk.md) cover the most common changes.
