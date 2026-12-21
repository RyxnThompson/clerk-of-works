---
title: "Extend the clerk"
description: "Add a check, an agent adapter, a standards pack or a team finding."
icon: lucide/puzzle
---

Every check is deterministic code, never a model call, and the core uses only Python's standard library so it runs in locked-down environments. Read [Product principles](../explanation/product-principles.md) before adding anything: improving an existing check or output is usually better than adding a command, setting or concept.

## Add a check

1. Write a function in `checks/` that takes the changes and config and returns findings.
2. Register it in `checks/__init__.py`.
3. Give it a default severity in `config.py`. Start new rules as warnings.
4. Add an explanation in `rules.py`, for `clerk explain`.
5. Add a row to [Checks](../reference/checks.md).
6. Add at least one [eval case](add-an-eval-case.md) it catches and one clean change it must stay quiet on.
7. Make it work in every common language, or say in its explanation which it cannot cover and why.
8. If it has a new default or threshold, add its source to [Evidence](../explanation/evidence.md), with an honest note of how strong the evidence is.

## Add an agent

1. Add an adapter in `adapters.py` that writes the agent's hook file and maps its event names.
2. Add the agent's payload shape to `hooks.normalise`.

Adapters only route events to the hook launcher. No rules live in an adapter.

## Add a standards pack

Create a folder in `packs/` with a `pack.toml` of settings, any red lines it adds, and a `SKILL.md` of guidance. Pack checks ship switched off and read only added lines. See [Standards packs](../explanation/how-the-checks-work.md#standards-packs).

## Add a team finding

`conflict` and `shared-core-change` live in `team.py`, not in `checks/`, because they compare branches rather than inspecting changed lines. A new team finding follows the same `Finding` structure, respects `config.severity()`, and warns rather than blocks.

## Before you open a pull request

Go through the [review checklist](../reference/review-checklist.md), then follow [CONTRIBUTING.md](https://github.com/clerk-of-works-org/clerk-of-works/blob/main/CONTRIBUTING.md).
