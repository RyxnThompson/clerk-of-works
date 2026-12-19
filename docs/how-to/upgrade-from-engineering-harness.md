---
title: "Upgrade from engineering-harness"
description: "Move a project from engineering-harness to Clerk of Works."
icon: lucide/circle-arrow-up
---

Clerk of Works was called engineering-harness up to version 0.3.0. To move a project across:

1. With the old version still installed, run `harness uninstall` to remove its hooks.
2. [Install Clerk of Works](install.md), then run `pip uninstall engineering-harness`.
3. Keep your settings: `git mv .harness .clerk`.
4. Run `clerk init` to put the hooks back.
5. If your pipeline was made with `harness init --ci`, run `clerk init --ci <platform>` to replace it. Rename any `HARNESS_` variables or secrets to start `CLERK_`, and change `harness:allow-secret` comments to `clerk:allow-secret`.

Until you move it, `clerk` warns when it finds a `.harness/` folder.
