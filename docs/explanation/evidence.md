---
title: "Evidence behind the defaults"
description: "The research behind each default and how strong it is."
icon: lucide/book-open
---

The strength of evidence decides whether a practice is a hard gate, a default or coaching.

## What shaped the design

Across AI labs, Google and practitioner write-ups, the consistent finding is that the environment around a coding agent matters more than which model it uses. These findings set the clerk's overall shape. The table further down covers individual defaults.

| Finding                                                                                                                           | Source                                                                                                                                                                                      | What the clerk does                                                                               |
| --------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| A short map beats a long manual: one large instruction file became non-guidance and went stale                                    | [OpenAI](https://openai.com/blog/harness-engineering); [Gloaguen et al., 2026](https://arxiv.org/abs/2602.11988)                                                                            | A short `AGENTS.md`, with detail in skills and docs loaded when needed                            |
| Recall falls as context grows, so context is a budget                                                                             | [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)                                                                                              | Context warnings, terse findings, no model calls in checks                                        |
| Agents declare work done early and mark their own work generously                                                                 | [Anthropic](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents); [Anthropic](https://www.anthropic.com/engineering/harness-design-long-running-apps)             | Done means the checks pass. No gate relies on a model judging its own work                        |
| Rules in prompts get ignored; rules in hooks run whatever the prompt said                                                         | [Anthropic](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents)                                                                                                  | Guardrails are code in hooks, git hooks and CI, not prose                                         |
| AI amplifies what is already there, and raises throughput and instability together. Small batches and strong version control help | [DORA 2025](https://dora.dev/dora-report-2025/); [DORA AI Capabilities Model](https://cloud.google.com/blog/products/ai-machine-learning/introducing-doras-inaugural-ai-capabilities-model) | The clerk supplies foundations: change-size limits, tests on changed lines, easy rollback         |
| Oversight should match risk: freedom for prototypes, close control for authentication, personal data and secrets                  | [NCSC, the vibe coding spectrum](https://www.ncsc.gov.uk/blogs/the-vibe-coding-spectrum-approach-to-AI-assisted-software-development)                                                       | High-risk paths get extra notes, shared files need a person's approval, red lines never move      |
| Coding agents hold private data, read untrusted content and can send data out, the conditions for leaking it                      | [NVIDIA AI Red Team](https://developer.nvidia.com/blog/practical-security-guidance-for-sandboxing-agentic-workflows-and-managing-execution-risk)                                            | Untrusted content notice, secrets kept out of output, agents blocked from config, hooks and scope |
| AI-assisted code shows more duplication and less refactoring                                                                      | [GitClear, 2025](https://www.gitclear.com/ai_assistant_code_quality_2025_research)                                                                                                          | Duplication, complexity and unused code checks                                                    |
| Evaluate discrete behaviours, not one benchmark score, and watch trends rather than single noisy runs                             | [Google, the anatomy of harness engineering](https://developers.googleblog.com/en/the-anatomy-of-harness-engineering-how-to-evaluate-iterate-and-guard-ai-coding-agents/)                   | The clerk ships its own evals: problems it must catch and clean changes it must stay quiet on     |
| Harnesses encode assumptions about what models cannot do, and those go stale                                                      | [Anthropic](https://www.anthropic.com/engineering/harness-design-long-running-apps)                                                                                                         | Each rule records why it exists (`clerk explain`), so it can be retired when the failure stops    |

## Evidence for each default

| Default                                                                                         | Evidence                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Strength                     |
| ----------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------- |
| Warn above 400 changed lines, block above 800                                                   | Cisco code review study: review effectiveness drops beyond 200 to 400 lines ([SmartBear](https://smartbear.com/learn/code-review/best-practices-for-peer-code-review/)); Google favours small changes ([Sadowski et al., 2018](https://research.google/pubs/modern-code-review-a-case-study-at-google/))                                                                                                                                                                                                                                                                                                                            | Moderate                     |
| Test files are not counted towards the size limits (`change_count = "source"`)                  | A limit that counts tests is cheapest to meet by writing fewer of them: on 21 December 2026, agents building Clerk under a 400-line cap that counted tests cut and deferred tests to fit it (#293, #295). This is one project's observation; the review studies above did not measure tests separately                                                                                                                                                                                                                                                                                                                              | Weak (own observation)       |
| Commits with the committer `noreply@github.com` are noted, not reported (`platform_committers`) | GitHub's web editor cannot run a commit hook. In this repository, commits 166860c and 54b30f6 were web edits with the committer `GitHub <noreply@github.com>` (#305). Anyone can set that address, so they are named in a note                                                                                                                                                                                                                                                                                                                                                                                                      | Weak (own observation)       |
| Diff coverage: warn below 75%, block below 60% of changed lines                                 | Google's coverage guidance treats 60% as acceptable, 75% commendable and 90% exemplary, and favours judging changed code over a project-wide number ([Google Testing Blog, 2020](https://testing.googleblog.com/2020/08/code-coverage-best-practices.html)). Coverage is a floor, not proof of good tests                                                                                                                                                                                                                                                                                                                           | Moderate (industry practice) |
| Mutation testing on changed lines, survivors shown as warnings, at most 10 mutants              | Mutant detection correlates with real fault detection better than coverage does ([Just et al., 2014](https://homes.cs.washington.edu/~rjust/publ/mutants_real_faults_fse_2014.pdf)). Google runs it incrementally on changed lines during code review and shows surviving mutants rather than a score; developers act on most of them ([Petrovic and Ivankovic, 2018](https://research.google/pubs/state-of-mutation-testing-at-google/); [Petrovic et al., 2021](https://www.arxiv.org/pdf/2103.07189))                                                                                                                            | Strong                       |
| New dependencies must exist on their registry (block) and not be brand new (warn under 30 days) | Across 16 code models and 576,000 samples, at least 5.2% of packages suggested by commercial models and 21.7% by open-source models were hallucinated, and repeated names can be registered by attackers ([Spracklen et al., 2025](https://arxiv.org/abs/2406.10279))                                                                                                                                                                                                                                                                                                                                                               | Strong                       |
| uk-public-sector pack: alt text and page language block, consent and http warn                  | Legal duty under the Public Sector Bodies Accessibility Regulations 2018, where WCAG 2.2 AA is the technical standard GDS monitors against ([GOV.UK](https://www.gov.uk/guidance/public-sector-website-and-mobile-application-accessibility-monitoring)); PECR consent for non-essential cookies; Secure by Design, mandatory for central government and arm's length bodies ([security.gov.uk](https://www.security.gov.uk/policy-and-guidance/secure-by-design/))                                                                                                                                                                 | Law and policy               |
| Security analysis of changed code; high-severity findings block                                 | About 40% of programs written with GitHub Copilot in security-relevant scenarios contained vulnerabilities from MITRE's CWE Top 25 ([Pearce et al., 2022](https://arxiv.org/abs/2108.09293)). Static analysis with maintained rule sets is a core practice in NIST SSDF (PW.7)                                                                                                                                                                                                                                                                                                                                                      | Strong                       |
| Code shape (complexity, long-function, deep-nesting, many-parameters) warn                      | McCabe's complexity limit of 10 (McCabe, 1976; [NIST SP 500-235](https://www.nist.gov/publications/structured-testing-software-testing-methodology-using-cyclomatic-complexity-metric)) and common linter defaults (ESLint `max-depth` 4, Pylint `max-args` 5, Sonar method-length) are well-founded, and long functions with many parameters correlate with faults ([Khomh et al., 2012](https://doi.org/10.1007/s10664-011-9171-y)). Fired zero times across 176 commits of this repository (see review below), but low firing does not distinguish "models don't do this" from "the check deters it", so the checks stay at warn | Moderate                     |
| Duplication and unused code warn                                                                | Copy-pasted code rose sharply as AI assistants spread, while moved (reused) code fell (GitClear, 2025, vendor data). Duplicated logic means fixing a bug in several places                                                                                                                                                                                                                                                                                                                                                                                                                                                          | Moderate (vendor data)       |
| Flag removed assertions and skipped tests                                                       | Coverage alone is only weakly linked to test effectiveness ([Inozemtseva and Holmes, 2014](https://cs.ubc.ca/~rtholmes/papers/icse_2014_inozemtseva.pdf)); tests that are weakened to pass give false confidence                                                                                                                                                                                                                                                                                                                                                                                                                    | Strong for the premise       |
| Secrets and key files always block                                                              | OWASP Top 10:2025 lists software supply chain failures; leaked credentials cannot be un-leaked, only rotated ([OWASP Secrets Management](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet))                                                                                                                                                                                                                                                                                                                                                                                                            | Strong                       |
| A branch is judged by its base's config                                                         | GitHub reads a pull request's code owners from the base branch, so a pull request cannot change who must review it ([GitHub](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)). The same holds for the clerk's rules: if a change could edit them, CI would not be an enforcement boundary                                                                                                                                                                                                                                                    | Moderate (industry practice) |
| New projects run the `ci` pre-push step                                                         | From 15 to 20 December 2026, CI's clerk job made real catches on 8 pull requests in this repository, and no quality catch was recorded before push: commits fail only on blocks, so warnings reached CI ([#229](https://github.com/clerk-of-works-org/clerk-of-works/issues/229)). The step takes seconds, plus one test run per push when a coverage command is set                                                                                                                                                                                                                                                                | Weak (one repo, one week)    |
| Agents cannot edit clerk rules, hooks or CI                                                     | NVIDIA AI Red Team recommends blocking agent writes to configuration and hook files ([NVIDIA](https://developer.nvidia.com/blog/practical-security-guidance-for-sandboxing-agentic-workflows-and-managing-execution-risk))                                                                                                                                                                                                                                                                                                                                                                                                          | Moderate                     |
| Keep `AGENTS.md` under 100 lines                                                                | Context files gave no improvement in task success and raised cost by over 20% ([Gloaguen et al., 2026](https://arxiv.org/abs/2602.11988)); OpenAI moved to a short map file ([OpenAI](https://openai.com/blog/harness-engineering))                                                                                                                                                                                                                                                                                                                                                                                                 | Moderate                     |
| Context warnings at 50/70/85%                                                                   | Recall falls as context grows ([Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)); agents do not see their own context use                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Moderate                     |
| Loop detection after 3 identical calls                                                          | Fingerprinting repeated tool calls catches stuck loops within 3 repetitions ([arXiv 2603.05344](https://arxiv.org/pdf/2603.05344))                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Moderate                     |
| Stop guard                                                                                      | Agents tend to declare work done early; done should mean checks pass ([Anthropic](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents))                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Moderate                     |
| Task state per task, in files                                                                   | Structured handoff artefacts let new sessions resume ([Anthropic](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents))                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Moderate                     |
| Findings never include secret values                                                            | Prevents copying credentials into model context and CI logs                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Design rule                  |
| A text file git shows as binary for a NUL byte is read as text, and reported (warn)             | One NUL byte in a comment took a JavaScript file from 2 `debug-statements` warnings to "0 added lines" at commit and in CI, and the file still ran (#206). "Text" is the test the secret scan already used: under 1% undecodable or control characters (#150)                                                                                                                                                                                                                                                                                                                                                                       | Own reproduction             |
| A changed file in no known format that nothing could read is reported (warn)                    | The rule above has a threshold, and 4 control bytes beside the NUL in a short comment put a JavaScript file back over it: no finding at commit or in CI, and the file still ran (#287). So the clerk does not guess: what it cannot read and does not recognise, it says. It is a warning until findings on real pull requests show how often a real data file is reported                                                                                                                                                                                                                                                          | Own reproduction             |
| Do not over-compress output                                                                     | Aggressive compression cut tool-output tokens by 38.4% but raised cost by 6.8% ([arXiv 2607.12161](https://arxiv.org/pdf/2607.12161))                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Moderate                     |

## Blocks on merged history: the replay (#243)

The evals are hand-written, so they cannot say how often a check blocks real
work. The replay can. From the repository root, with full history fetched
(`git fetch --unshallow` in a shallow clone):

```sh
python scripts/measure_firing_rates.py            # merged commits on origin/main
python scripts/measure_firing_rates.py --limit 50 # the most recent 50
```

It judges each merged, non-merge commit, checked out as it was, with today's
checks and `.clerk/config.toml`, as the commit hook would now. It reports
only: it is not part of `mise run evals` or CI, and fails nothing.

How to read it:

- **"Commits it would block"** counts candidates, not false blocks. It is
  not a false-block rate on its own: a merged commit can hold a real problem
  that a later rule now catches. Read each blocked commit; only the ones that
  were fine are false blocks.
- **"Commits it fires on"** counts warnings too. A warning on one commit is
  not a verdict on a branch, so a high count here is noise to weigh, not a
  false block.
- **It judges each commit against its parent,** as the commit hook does. A
  check that compares with the branch base (CI) can differ.
- **It does not see agent-time blocks** or anything fixed before committing,
  so it cannot measure misses. Turn each real false block or miss into an
  eval case instead (see the review checklist).
- **A shallow clone's edge commits are skipped,** not replayed as one huge
  change, and the count says so.

On 20 December 2026, with this repository's strict config, the replay of
origin/main at 160221a printed:

| Check                               | Commits it would block | Commits it fires on (any severity) |
| ----------------------------------- | ---------------------- | ---------------------------------- |
| long-function                       | 21 (10.0%)             | 21 (10.0%)                         |
| many-parameters                     | 5 (2.4%)               | 5 (2.4%)                           |
| debug-statements                    | 3 (1.4%)               | 3 (1.4%)                           |
| secrets                             | 2 (1.0%)               | 2 (1.0%)                           |
| invented-import                     | 1 (0.5%)               | 1 (0.5%)                           |
| untested-change                     | 0 (0.0%)               | 34 (16.3%)                         |
| change-size                         | 0 (0.0%)               | 16 (7.7%)                          |
| (13 checks enabled but never fired) | 0                      | 0                                  |

28 of 209 commits would have been blocked (28 / 209 = 13.4%). No one has read
them yet. `secrets` matches the two early fixtures described below.

## Default review: December 2026 (#105)

Each non-red-line default was reviewed against this repository's commit
history (how often the check fired) and current research. Red lines are out
of scope: they never change.

The table below came from an earlier version of `scripts/measure_firing_rates.py`,
which counted findings of every severity. It replayed each non-merge commit's diff
through the check suite and config of the day against the working tree as it was then.
This measures what the checks would find now, not what the agent saw at the
time (rules and thresholds may have changed since each commit was written).

### Firing rates (176 non-merge commits on main)

Generated by `python scripts/measure_firing_rates.py` on 2026-12-18.

| Check                             | Commits where it fired | Total findings | Decision              |
| --------------------------------- | ---------------------- | -------------- | --------------------- |
| duplication                       | 42 (23.9%)             | 72             | Keep warn             |
| untested-change                   | 34 (19.3%)             | 34             | Keep warn             |
| change-size                       | 12 (6.8%)              | 12             | Keep block            |
| debug-statements                  | 3 (1.7%)               | 11             | Keep warn             |
| secrets                           | 2 (1.1%)               | 2              | Keep block (see note) |
| 15 checks enabled but never fired | 0                      | 0              | Keep (see notes)      |

**Secrets hits.** Both findings are in test fixtures from early commits:
`260e75a` (`tests/test_checks.py:66`, a fake password used to test the
secrets scanner itself) and `b071145` (`tests/test_guards.py:63`, a fake
token testing the secrets-notice function). Neither is a real credential.
They fire because the script replays old diffs through today's rules, and
these test files were written before fixtures were built at runtime via
`tests/helpers.py`. The secrets check stays at block.

**Caveat on zero-fire checks.** A check that fires zero times in committed
code does not prove models avoid the pattern. Shape checks were on at warn
for the whole history, and the agent saw findings in its hooks while working.
Code fixed before committing never appears as a firing. Zero fires may mean
the check is working as a deterrent, the pattern has not occurred, or both.
The same reasoning applies to team, supply-chain and behavioural checks that
never fired: they are kept because a check that never fires costs nothing,
and removing it loses the deterrent without evidence that the deterrent is
unnecessary.

### Research checked

**Package hallucination and slopsquatting.** Spracklen et al. (2025),
"We Have a Package for You! A Comprehensive Analysis of Package Hallucinations
by Code Generating LLMs" (USENIX Security 2025,
[arXiv:2406.10279](https://arxiv.org/abs/2406.10279)): across 576,000 code
samples from 16 models, 5.2% of packages suggested by commercial models and
21.7% by open-source models were hallucinated. 58% of hallucinated names
recurred across runs, making them predictable targets for attackers
("slopsquatting"). The dependency-missing check stays at block.

**AI-assisted code quality.** GitClear (2025) found that code churn projected
to double post-AI, with more duplicated and less refactored code. The
duplication check (fires on 23.9% of commits here) stays at warn.

**Code shape checks.** The thresholds (complexity 10, function lines 60,
nesting 4, parameters 5) are well-evidenced in the literature (McCabe 1976,
NIST SP 500-235, Khomh et al. 2012). They fired zero times across 176
commits. This is a narrow sample (one project, one model family, five days),
so it cannot support a general claim about model behaviour. The checks stay
at warn; revisit after data from a pilot or a different model.

### Outcome

No defaults were changed. All checks stay at their current severity.
The measurement, research and reproducible script are recorded here so
future reviews can build on evidence rather than assumption. The remaining
step from #105 is to measure the acted-on rate for high-firing checks
(duplication, untested-change).

## Secrets without quotes: December 2026 (#134)

A password with no quotes in a YAML or settings file was not caught. The hard part is telling a secret from its name, such as `my-app-db-credentials`. These ways were tried on 20 made-up secrets of the usual shapes and 40 honest lines:

| Way tried, without quotes                      | Caught, of 20 | Blocked wrongly, of 40 |
| ---------------------------------------------- | ------------- | ---------------------- |
| The test for quoted values                     | 19            | 35                     |
| The same, less a list of known references      | 16            | 14                     |
| A letter and a digit                           | 14            | 12                     |
| More randomness                                | 10            | 22                     |
| **Not only words and short numbers (chosen)**  | **16**        | **0**                  |

The chosen way was tuned on these lines, so they flatter it. On a fresh reviewer's lines a trial version first caught 22 of 25 and wrongly blocked 2 of 43.

**What it costs.** In 36,471 settings files from 123 public packages, the trial version blocked 132 (132 / 36,471 = 3.6 in 1,000), nearly all passwords in test data. The rules before it block 647 (17.7 in 1,000). The 3.6 is for values without quotes only, not for URLs, private keys or files forbidden by name.

**What it gives up.** A pass phrase without quotes looks the same as a name, so it gets through, as it did before. Warning about both would fire on about 6 files in 1,000, nearly all names.
