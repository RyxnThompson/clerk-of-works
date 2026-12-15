# Evidence behind the defaults

The strength of evidence decides whether a practice is a hard gate, a default or coaching.

| Default | Evidence | Strength |
| --- | --- | --- |
| Warn above 400 changed lines, block above 800 | Cisco code review study: review effectiveness drops beyond 200 to 400 lines ([SmartBear](https://smartbear.com/learn/code-review/best-practices-for-peer-code-review/)); Google favours small changes ([Sadowski et al., 2018](https://research.google/pubs/modern-code-review-a-case-study-at-google/)) | Moderate |
| Diff coverage: warn below 75%, block below 60% of changed lines | Google's coverage guidance treats 60% as acceptable, 75% commendable and 90% exemplary, and favours judging changed code over a project-wide number ([Google Testing Blog, 2020](https://testing.googleblog.com/2020/08/code-coverage-best-practices.html)). Coverage is a floor, not proof of good tests | Moderate (industry practice) |
| Mutation testing on changed lines, survivors shown as warnings, at most 10 mutants | Mutant detection correlates with real fault detection better than coverage does ([Just et al., 2014](https://homes.cs.washington.edu/~rjust/publ/mutants_real_faults_fse_2014.pdf)). Google runs it incrementally on changed lines during code review and shows surviving mutants rather than a score; developers act on most of them ([Petrovic and Ivankovic, 2018](https://research.google/pubs/state-of-mutation-testing-at-google/); [Petrovic et al., 2021](https://www.arxiv.org/pdf/2103.07189)) | Strong |
| Flag removed assertions and skipped tests | Coverage alone is only weakly linked to test effectiveness ([Inozemtseva and Holmes, 2014](https://cs.ubc.ca/~rtholmes/papers/icse_2014_inozemtseva.pdf)); tests that are weakened to pass give false confidence | Strong for the premise |
| Secrets and key files always block | OWASP Top 10:2025 lists software supply chain failures; leaked credentials cannot be un-leaked, only rotated ([OWASP Secrets Management](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet)) | Strong |
| Agents cannot edit harness rules, hooks or CI | NVIDIA AI Red Team recommends blocking agent writes to configuration and hook files ([NVIDIA](https://developer.nvidia.com/blog/practical-security-guidance-for-sandboxing-agentic-workflows-and-managing-execution-risk)) | Moderate |
| Keep `AGENTS.md` under 100 lines | Context files gave no improvement in task success and raised cost by over 20% ([Gloaguen et al., 2026](https://arxiv.org/abs/2602.11988)); OpenAI moved to a short map file ([OpenAI](https://openai.com/blog/harness-engineering)) | Moderate |
| Context warnings at 50/70/85% | Recall falls as context grows ([Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)); agents do not see their own context use | Moderate |
| Loop detection after 3 identical calls | Fingerprinting repeated tool calls catches stuck loops within 3 repetitions ([arXiv 2603.05344](https://arxiv.org/pdf/2603.05344)) | Moderate |
| Stop guard | Agents tend to declare work done early; done should mean checks pass ([Anthropic](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents)) | Moderate |
| Task state per task, in files | Structured handoff artefacts let new sessions resume ([Anthropic](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents)) | Moderate |
| Findings never include secret values | Prevents copying credentials into model context and CI logs | Design rule |
| Do not over-compress output | Aggressive compression cut tool-output tokens by 38.4% but raised cost by 6.8% ([arXiv 2607.12161](https://arxiv.org/pdf/2607.12161)) | Moderate |
