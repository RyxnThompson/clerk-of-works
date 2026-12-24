# Card for #134: a password without quotes no longer gets in
**Outcome.** Today a real `password: …` in a YAML or settings file is committed unseen. After, it is blocked, as it already is with quotes. **Commits that pass today will be blocked, in every project that uses Clerk. Only named files can be let off.**

Start: when merged
Merge: Ryan
## Must never happen
- **N1.** Something caught today is missed. `test_n1_*`
- **N2.** Clerk blocks the name of a secret, or the place it is kept, so people wave it through. `test_n2_*`
- **N3.** A value is shown. `test_e5_*`
- **N4.** This makes a long line slow. `test_n4_*`
## What you will see
- **E1.** Blocked without quotes: YAML, `.properties`, `.ini`, `.cfg`, `.conf`, `.cnf`, `.env`, `prod.env`, `.npmrc`, `.pypirc`, Dockerfiles, shell scripts, and samples of these. `DB_PASS` and `passphrase` count too.
- **E2.** A real password in a URL is blocked though `test` or `example` is beside it. `example.com` stays quiet.
- **E3.** A PGP or PuTTY private key is blocked in any file.
- **E4.** Login files are blocked by name. An `.npmrc` with no token is fine.
## How it tells a secret from its name
| Way tried, without quotes | Caught, of 20 secrets | Blocked wrongly, of 40 honest lines |
| --- | --- | --- |
| Today's test for quoted values | 19 | 35 |
| The same, less a list of known references | 16 | 14 |
| A letter and a digit | 14 | 12 |
| More randomness | 10 | 22 |
| **Not only words and short numbers (chosen)** | **16** | **0** |

I tuned the last way on these lines. On a fresh reviewer's, it first caught 22 of 25 and wrongly blocked 2 of 43. **In 36,471 settings files from 123 public packages it blocks 132, or 3.6 in 1,000,** nearly all passwords in test data. Today's rules block 17.7.
## Decisions for Ryan
1. **A value of letters only: `blue-horse-battery` or `my-app-db-credentials`?** Clerk cannot tell. (a) Quiet. A pass phrase gets through, as today, and so do random letters all in one case, such as a Google app password. **Advice: a.** (b) Warn: about 6 files in 1,000, nearly all names. (c) Block: the same 6 stop.
2. **Which files by name?** (a) `.netrc`, `.pypirc`, `.pgpass`, `.git-credentials`, `.htpasswd`, `kubeconfig`, `*.ppk`, `*.kdbx`, and the AWS and Docker login files. Harmless copies stop too. **Advice: a.** (b) Also `*.env`, `*.tfvars`, `*.jks`: more harmless ones stop.
3. **Quotes?** (a) Quoted values stay exactly as they are: a name in quotes is still blocked, a quoted `DB_PASS` still passes. **Advice: a.** (b) One answer with and without quotes: fewer false blocks, but a quoted pass phrase, caught today, gets through.

**Merging takes the advice.**
## Left out
- **Still missed:** decision 1's; a value on the next line (Kubernetes `value:`, YAML `|`); `Password=…;` inside a longer value; XML; `Bearer …`; `--password=…`; a space in place of `=`; phrases with spaces; under 8 characters.
- **The way out of a false block** is the comment on the line in YAML and scripts. Elsewhere it can change the value, so a person lists the file, which turns the whole secret check off for it.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 300, block 400
first-line: Closes #134
files: src/clerk_of_works/checks/secrets.py, src/clerk_of_works/config.py, src/clerk_of_works/rules.py, src/clerk_of_works/cli.py, evals/cases/secret-unquoted-settings.toml, evals/cases/clean-unquoted-secret-references.toml, evals/cases/secret-url-beside-a-sample-word.toml, evals/cases/clean-url-sample-password.toml, evals/cases/secret-pgp-private-key.toml, evals/cases/clean-pgp-public-key.toml, evals/cases/login-file-committed.toml, evals/cases/clean-npmrc-without-token.toml, evals/cases/index.txt, evals/runner.py, docs/reference/eval-cases.md, docs/how-to/handle-a-wrong-finding.md, docs/reference/checks.md, docs/explanation/evidence.md, changelog.d/134.security.md, tests/test_card_134.py, tests/test_checks.py, .clerk/state/134/
```
Size counts source and documents, never tests or evals. In `tests/test_card_134.py` only the seven marks come off. Any other file: stop and ask. My trial version was 100 lines in `secrets.py` and 12 in `config.py`; with it, today's evals and secret tests all passed. Names and structure are yours.
### What must be true, whichever of #134 and #169 is built first
- **All that is new needs the file's name.** `scan_text(path, lines)` finds it. `scan_line`, with no name, answers as it does today for every line, `docs=True` included, and so do its other callers (the catch log, `agent_review`). `PATTERNS` and `findings.mask` do not change: no finding holds a value, and `mask` knows no quoted passwords either. Run today's rules first, unchanged; the new ones only add, one finding a line. What is quiet below is quiet for the new rules only: a password at a `.invalid` host is caught today and stays caught.
- **The hook needs nothing:** it calls `scan_text` with the path, as commit and CI do, for text and for files read as raw text. Real binary data keeps today's formats only. The allow comment, `secrets_allow` and `forbidden_allow` work as now. The list of allow comments names a PGP, PuTTY or URL kind on the line as it names today's; an unquoted value there is `no pattern detected`, like a quoted one.
- **Fixed words:** `possible <kind> (value withheld)`, a block. `<kind>` is `hard-coded <word>`, with today's word for the key, `hard-coded password` for the new keys and `hard-coded token` for `_auth`; `credentials in URL`; `private key`, for PGP and PuTTY too.
- **Time in step with the line's length.** Start a key only where no letter, digit, `_`, `.`, `$` or `-` comes before it, cap its length and the spaces around `:` and `=`, and never read the rest of the line again for each key. The test compares a settings file with a `.txt`, so #169 may be built or not.
### E1: which files, and which part of the line
- **Kinds,** by name, in any case: `.yml .yaml .properties .ini .cfg .conf .cnf .env .envrc .npmrc .pypirc .sh .bash .zsh`, `.env.*`, `Dockerfile`, `Dockerfile.*`, `Containerfile`, `Containerfile.*`, `*.dockerfile`; and each with one or more of `.example .sample .template .dist .local .j2 .tpl .tmpl .erb` after it. TOML, `.tfvars` and JSON need quotes, so they stay as today. `.env`, `.env.*` and `.pypirc` are forbidden by name, so for them this matters only for an allowed sample or a file a person let in. `.envrc` counts as a script below.
- **The key** is the first on the line, after spaces, a comment sign (`#`, `;`), `- `, `export`, `//host/:` and an opening quote; in YAML, also any key after `{` or `,` on a line with a `{`; in scripts and Dockerfiles, also any `KEY=` after a space, so `ENV A=1 DB_PASSWORD=…`, a line carried on with `\`, and `local` count. It names a secret by today's rule for keys, or ends in `pass` as a word of its own (`DB_PASS`, `smtp.pass`, `dbPass`, never `bypass` or `compass`) or in `passphrase`; a key that is only `pass` counts; in `.npmrc` and its samples, `_auth` too. Other names (`credentials`, `auth`, `secret_key_base`) stay out, as today.
- **The value** starts right after `:` or `=` and spaces, and not with a quote. It ends at a space and `#`, or the end of the line; inside braces also at any of `, { } [ ]`; in scripts and Dockerfiles at a space, `;`, `&` or `|`. Then drop `,`, `;` and quotes from its end. A `#` with no space before it belongs to it.
### E1: when it is quiet
- **Today's tests for a value in quotes:** under 8 characters, a space in it (then all of it is quiet, whatever comes first), a password hash, a sample word, a variable's name, a plain URL, too little randomness.
- **A lookup:** a name, with or without `@` before it, followed by `(…)` or `[…]`, closed, with anything after it, as in `ENC(…)`, `ENC[…]`, `getSecret()`; a start of `[`, `{`, `%(`, `#{`, `arn:`, `vault:`, `ssm:`, `secretsmanager:`, `env:`, `file:` or `projects/`; `%…%` or `@…@` around it, or `^…$`; `$` and a name in capitals; a sealed secret (`Ag`, then A to D, 300 characters or more).
- **A file:** a start of `~/`, `./`, `../`, or `/run/`, `/etc/`, `/home/`, `/root/`, `/var/`, `/opt/`, `/mnt/`, `/usr/`, `/tmp/`, `/secrets/`; or a `/` in it and an ending such as `.pem` (a dot, then 2 to 5 small letters or digits, a letter first). Base64 that starts with `/` is still caught.
- **Only words and short numbers.** Drop one `$ * & ! @` at the start, or `~` before `/`, and any `()`. Split at `- _ . / : |`, and at `#` if there is a `/`. Each part is a word, a number, or an odd part of up to 3 letters and digits (`k8s`). There may be several odd parts, but fewer than words. A word is letters of any language, with up to 2 digits after it if there is more than one part. Four or more English letters are a word only if the pieces its capitals cut it into average 3 or more, so `getSecretFromVault` is and random letters of mixed case are not. A run of capitals is one piece (`DB_PASSWORD`). A run in one case is a word at any length: that is decision 1, and a test holds it. A number has up to 3 digits, or any length if there are three parts or more, or a `/` or `:`. So `Summer-2024` is blocked.
- **A label:** it holds a letter beyond a to z, as itself or as `\uXXXX`, and no digit, or more than half of it is such letters.
- **Blocked, and I left it so:** a value of digits only, a time stamp, a `sha256:` digest, a name with a generated end (`db-creds-7t5d2m9k4c`). Rare in the files I read.
### E2, E3 and E4
- **E2, in every file, documents too:** look for the sample word in the password only. Today's quiet cases stay: filler passwords, and user and password the same on a local host. Quiet too: user and password the same on any host with no dot (`postgres:postgres@db`, in CI files), a password of capitals and `_` only, the hosts `example.com`, `.net` and `.org`, any name under them, and any name ending `.example` or `.invalid`. Not `.test`.
- **E3, in every file:** the PGP private key header, and a line that starts with PuTTY's `PuTTY-User-Key-File-`, a number and `:`.
- **E4:** add to `paths.forbidden` `.netrc`, `_netrc`, `.pypirc`, `.pgpass`, `.git-credentials`, `.htpasswd`, `kubeconfig`, `*.ppk`, `*.kdbx`, `**/.aws/credentials`, `**/.docker/config.json`, `**/.kube/config`. A project that has one is stopped only when it next changes it, but `clerk check --all` reports it at once. `*.keystore`, `*.jks` and `*.ovpn` stay out.
### Tests, evals and pages
- **Evals:** each kind has one caught and one quiet, as named in `files:`. The unquoted pair holds a YAML, a `.properties` and an `.env` file. Build on `{FAKE_PASSWORD}`. The PGP header needs a placeholder of its own in `runner.py`, or Clerk blocks the case file; `eval-cases.md` lists it.
- **Five tests pass today and carry no mark:** all of `StaysAsToday`. I ran false versions against them: any long value is a secret, the file's ending does not matter, a sample word anywhere clears the line, a reference is a secret, quoted values no longer count, a slow pattern, `*.env` forbidden by name, `bypass` as a key, today's rule quiet for `.invalid`. Each failed at least one.
- **`handle-a-wrong-finding.md`** says which way out fits. The comment on the line, in YAML and scripts: it excuses that line only. In `.env`, `.properties`, `.ini` and Dockerfiles it can become part of the value, and JSON has none: reword a sample first (`change-me`), or move the value out; else `secrets_allow`, by a person, turns the secret check off for the whole file, real key formats too. `forbidden_allow` lets a named file in, and its lines are still read.
- **The changelog and `checks.md` say plainly** that commits which pass today will be blocked, in which files, and the way out. `evidence.md` gets the figures above; the 3.6 in 1,000 is for E1's kinds. `rules.py` names login files under `forbidden-files`. Its text for `secrets`, and the help `cli.py` prints after a block, tell people to add the comment: both must say YAML, scripts and code, and `secrets_allow` elsewhere.
