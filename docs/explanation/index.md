---
title: "Explanation"
description: "How the clerk works and why it was built that way."
icon: lucide/lightbulb
---

Background reading on how the clerk works and why it was built that way.

<div class="grid cards" markdown>

-   :lucide-layers:{ .lg .middle } **[How the clerk works](how-it-works.md)**

    ---

    Why the same checks run in agent hooks, git hooks and CI.

-   :lucide-compass:{ .lg .middle } **[Design principles](design-principles.md)**

    ---

    The principles and decisions the clerk's code implements.

-   :lucide-scan-search:{ .lg .middle } **[How the checks work](how-the-checks-work.md)**

    ---

    How the checks read code in many languages with only the standard library.

-   :lucide-shield-alert:{ .lg .middle } **[Runtime guards](runtime-guards.md)**

    ---

    What the agent hooks guard, how they read shell commands, and their limits.

-   :lucide-git-merge:{ .lg .middle } **[Team mode](team-mode.md)**

    ---

    How tasks, worktrees, conflict detection and merge gates work.

-   :lucide-scale:{ .lg .middle } **[Why exceptions work this way](exceptions.md)**

    ---

    Why wrong findings are accepted one at a time, and why red lines never are.

-   :lucide-book-open:{ .lg .middle } **[Evidence behind the defaults](evidence.md)**

    ---

    The research behind each default and how strong it is.

</div>

## Contributing

<div class="grid cards" markdown>

-   :lucide-blocks:{ .lg .middle } **[Architecture](architecture.md)**

    ---

    How the core, adapters, hooks and CI fit together.

-   :lucide-target:{ .lg .middle } **[Product principles](product-principles.md)**

    ---

    What the clerk is for, the principles that settle arguments, and past decisions.

-   :lucide-hammer:{ .lg .middle } **[How this repository builds itself](how-this-repository-builds-itself.md)**

    ---

    How this repository uses the clerk to build itself.

-   :lucide-signature:{ .lg .middle } **[Who decides each gate](who-decides.md)**

    ---

    Who is accountable for a plan, a merge and a release here, and what the record of it shows.

</div>
