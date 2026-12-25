---
title: "Show findings in CI and code review"
description: "Show findings in GitHub, GitLab, Azure DevOps and Jenkins."
icon: lucide/git-pull-request
---

The clerk only needs git, so it works the same on any hosting platform. Only the way findings are displayed differs. Start with `clerk init --ci <platform>`, which writes a ready-made pipeline that runs `clerk check` and `clerk scan` on every pull request.

## GitHub

`clerk init --ci github` adds a workflow that runs the checks, a Semgrep scan of changed code and a [zizmor](https://docs.zizmor.sh) check of any workflow file the change touches.

To show findings on the pull request's changed lines, upload SARIF to code scanning. Code scanning is free on public repositories; private ones need GitHub Advanced Security.

```yaml
permissions:
  security-events: write
steps:
  # ... checkout and install as usual
  - run: clerk check --base origin/main --format sarif > clerk.sarif || true
  - uses: github/codeql-action/upload-sarif@536ab0cf61cdc964bbc218ac93b5274e7c297b2c # v4.39.7
    with:
      sarif_file: clerk.sarif
```

Keep the plain `clerk check` step as well, so blocking findings still fail the build.

To check every workflow file once, not just changed ones: `pip install zizmor`, then `zizmor .github/workflows`.

## GitLab

`clerk init --ci gitlab` adds a merge request job that writes a Code Quality report (`clerk check --format codequality`), so findings appear in the merge request's Code Quality widget on every GitLab tier. GitLab Ultimate can also ingest SARIF.

This project has not yet run the GitLab template on GitLab. Its tests run the job's check script with `sh -e`, as the runner does, but check the result of your first merge request.

To show diff coverage in the merge request too, add your Cobertura report as `artifacts:reports:coverage_report`.

## Azure DevOps

`clerk init --ci azure` adds a pipeline that publishes SARIF in the `CodeAnalysisLogs` artifact, which the SARIF SAST Scans Tab extension displays. For Azure Repos, make it a build validation policy on `main` so it runs on every pull request.

This project has not yet run the Azure template on Azure Pipelines. Its tests run the check script with bash, as Azure does, but check the result of your first run.

## Jenkins and other CI

Write JUnit XML, which Jenkins (`junit 'clerk.xml'`), GitLab and Azure DevOps display as test results:

```sh
clerk check --base origin/main --format junit > clerk.xml
```

## Make warnings fail pull requests

New projects get `ci_fail_on = "warn"` under `[checks]`: in CI, warnings fail a pull request too, but only for lines the change adds, so existing code never blocks anyone, while local commits stay gentle. The warnings of `clerk scan` count too. Set it to `"block"` if only blocking findings should fail, or set `fail_on = "warn"` to apply it everywhere, including commits and the agent's stop guard. See [What fails a check](../reference/configuration.md#what-fails-a-check) for how the clerk detects CI.

## Run your own linters

The clerk does not replace your linter or type checker. `clerk init --ci` writes your project's detected lint command into the pipeline, ready to switch on once the job installs your tools, and `clerk doctor` warns if none of your pipelines runs a linter or type checker.

## Add the task summary

`clerk task summary` writes task progress, the AI-assisted share and accepted findings as Markdown. It lists what a person should review, such as a change to a protected file, and each accepted finding in full, with what accepted it and the reason given, so a reviewer sees them in one place. A branch that edits the job that runs it [can hide them](../reference/checks.md#changes-to-what-judges-a-change). The pipelines from `clerk init --ci` add it to each run's summary, which gives reviewers and assurance teams the evidence without extra work.
