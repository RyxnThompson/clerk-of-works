# Card for #374: one settings file says which model does which work
**Outcome.** One line in `tools/loop/roles.toml` changes a role's model, plus the saved task that starts it. Briefs and cards name none, and it may be any maker's.

Start: when merged
Merge: Ryan
## Now, and after
| | Now | After |
| --- | --- | --- |
| Who picks the models | an agent types them into each brief and card | you; a card that names another does not start |
| `gpt-6-codex`, `Gemini 3.1 Pro` | a check calls them malformed | read like any other |
| One model builds and reviews | never starts | only if you allow it, and the pull request says so |
| You change a model mid-loop | undecided | the loop keeps its models |
## Must never happen
- **N1.** One model builds and reviews, or plans and challenges, and the record does not say so. `test_n1_*`
- **N2.** A model that you did not choose does a role, in silence. `test_n2_*`
- **N3.** A model's name starts a build that should wait. `test_n3_*`
- **N4.** A change picks the model that judges it. Only what you merged counts. `test_n4_*`
## Decisions for Ryan
**Merging takes the advice in all three.**
1. **May one model do both roles?** (a) Not until you write `apart = "none"` in the settings (`"maker"` demands two makers). The issue and the pull request then say it. **Advice: a.** (b) Never: someone with one model cannot run the loop.
2. **You change a model while a loop runs?** (a) The loop keeps its models. To replace one, merge a new version of the card. **Advice: a.** (b) It stops: work is lost.
3. **Two parts wait:** models by level of work (an agent would pick the level), and an outside review (nothing can start one). (a) Leave both out. One choice then holds for every job. **Advice: a.** (b) Plan them first: this waits.
## What this cannot do
- **Know which model a session is.** It gives its own name.
- **Read every name.** One with no number, such as `big-model`, is refused: it can change unseen.
- **Change your saved tasks.** Forget one: nothing starts, and with automatic starts on you hear within the hour.
- **Know nicknames.** One model as `x-6` and `x-6-fast`, or one maker as `openai` and `azure`, counts as two, unsaid. Use exact ids.
- **Tell a late change from a wrong model.** Change one during a pasted loop: the guard notes it as not chosen, and blocks nothing.
- **Name no product.** The count of Claude Code's tokens does.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 480, block 580
first-line: Refs #374 (the build; levels of work and an outside review are left)
files: tools/loop/roles.toml, tools/loop/roles.py, tools/loop_guard/roles.py, tools/loop_guard/rules.py, tools/loop_guard/guard.py, tools/loop_guard/README.md, tools/loop/ask.py, tools/loop/start.py, tools/loop/start_watch.py, tools/loop/tokens.py, tools/loop/engineer.md, tools/loop/reviewer.md, tools/loop/planner.md, tools/loop/challenger.md, tools/loop/launchers.md, .gitignore, tests/test_loop_guard_models.py, tests/test_loop_evidence.py, tests/test_card_374.py, .clerk/state/374/
```
Size counts code, settings, documents and task notes, never tests. A new file counts in full. My throwaway version changed 349 lines, and the challenger's cold build 436. In `tests/test_card_374.py` only the marks come off. The tests of #367, #368, #372 and #410 passed on that version unchanged: edit no earlier card's test. Any other file: stop and ask. Names, structure and words are yours but for those in code marks here; list what this card does not say.
**Where I put it, and you may not:** `tools/loop_guard/roles.py` reads and judges the settings, for the guard too; `ask.py`, whose `Desk` all commands share, fetches them at a commit or a time; `.gitignore` lets in `roles.toml`.
### The settings: `tools/loop/roles.toml`
- Two keys and no other: `apart`, which is `"model"`, `"maker"` or `"none"`, and `[roles]` with exactly `planner`, `challenger`, `engineer` and `reviewer`. Ship `apart = "model"`, `anthropic/claude-opus-5-6` for planner and engineer, `anthropic/claude-fable-5-2` for the other two: today's choice. Its comments explain the three words, and say that only a person changes it, that only main counts, that a loop keeps its models, and that the saved task needs the same change.
- Each value is `maker/model`, a readable name (below) without spaces, and more may stand before the maker, such as a host. The maker is the word just before the model's name, in any capitals: `openai` in `a-host/openai/x-6` and in `a-host/eu.openai.x-6`. A missing, extra or odd key or value makes the whole file unusable: `the settings cannot be used`, with the detail in brackets. Never fall back to a default, which would be a model that nobody chose.
- `apart` holds for both pairs, planner with challenger and engineer with reviewer. `model`: `the same model twice` when the two names may be one model. `maker`: that, and `the same maker twice`. `none`: neither.
### Names (`rules.py`)
- `model_of` reads any maker's name without knowing one: no maker's or model's name stays in the code. First drop what is before the last `/`, a `maker.` or `region.maker.` in front of the name, and at its end a date, a host's `-v1:0` (with its colon: `-v3.0` is a version) and `[1m]`, in any capitals, for ids and names alike. Then small letters, with a dash for each space, dot, underscore and colon, and no last `-0`. The name starts with a letter and holds a digit: one with no number, or that ends in `latest`, can become another model unseen, and any word would be a model. Also unreadable: over 100 characters in the whole value, any other sign, nothing before or after a `/`. A few names that are read today, such as `mistral/codestral`, are then not.
- **Two questions, and each errs to the safe side.** "Is this the chosen one?" is yes only for equal names. "May these two be one model?" is also yes when one name stands whole inside the other, at dashes, but not at its start: `opus-5-6` in `claude-opus-5-6` is one model; `gpt-6` and `gpt-6-mini` are two. Ask the second wherever two roles are compared: the settings, an old card's own names, the sentence on one model, and the guard's `name the same model`. "Changed part-way" stays on equal names, so two spellings such as `Opus 5.6` and `claude-opus-5-6` in one block get that note.
- `tests/test_loop_guard_models.py` is no card's test, and changes: the sentence that says which forms are read names no maker; `gpt-6.1`, `openai/gpt 6.1`, `Opus 5.6`, `claude-opus-5.6`, capitals, `Claude Opus 5-6`, and a name with a date or `[1m]` become readable; so do `some-host/opus-5.6` and `…claude-opus-5-6-v1:0`. An id with a broken date is another name, so it gets a note. Text with other brackets, backticks or a sentence's signs stays unreadable, and none of it reaches a comment.
### Which settings count
- **A build: the file in the tree of the card's merge commit,** for both roles and for `still`: `contents/…?ref=<merge>`, never a query by date. A change can reach main later with an older date, as this repository allows merge commits. The commit query below, from that merge, only says whether the file was there. Main as it is now would give both roles one model when you swap the two between their starts.
- **A pasted brief: main's file as at the brief's time;** if the file was not there yet, main's now. Here only a date is known, so such a late change with an older date can be missed: the guard's note is what shows it. **A failed read is `could not read:`, never "not there".** `gh api "commits?sha=…&path=…&until=…&per_page=1"` gives `[]` for a file that was not there (ran on this repository), so no 404 has to be explained. A file deleted later gives a 404 after it: `could not read:` too, which starts nothing.
- **The guard:** the start record's models if the brief is one, else the file in its own checkout, which is main's now. It makes no new kind of request, or the pretend GitHub of #410's tests would not know it.
- **A start record** has a brief id with `-engineer-start-` or `-reviewer-start-` and holds one `loop-start` block. A block in any other brief chooses nothing. Only `still` checks that a record is genuine.
### What each program does
- **`start.py`.** `engineer:` and `reviewer:` on a card say `settings`, and the record gives the names from the file. A card may still name a model: a readable name that is not equal to the settings' is `not the settings' model`, and settings that cannot be used stop it too, never leaving the card's own names to count; an unreadable one is `the card is incomplete`, as today. If the file was not there at the merge, a card that names its models starts as today, and one that says `settings` gets `the settings cannot be used`. `not the card's model` stays for `--model`. When the two may be one model, the record's text says `one model does both roles`. The note of `start watch` gives the reasons and the settings' models, and asks whether the `saved task` is set to the same.
- **`python3 -m tools.loop.roles <role> --brief <comment number> --model <the session's own>`,** new, for all four roles. It only reads. `yes:` (exit 0) with `<role> <model>, <role> <model>` for its pair, and `one model does both roles` if so; `no:` (4) with `not a brief for the <role>` (not by one of the guard's `trusted_authors`, Ryan among them, or another role or none in its id, as in `brief-264-r1`: such an old loop needs a new brief), `not the model chosen for the <role>`, or a reason above; `could not read:` (6).
- **The guard** adds a note, never a label: `model:` in the newest `loop-report` or `loop-review` `is not the one chosen for the <role>`. The block says `engineer` in a plan too, so the role comes from the brief's id: planner or challenger, else engineer or reviewer. If its settings cannot be used, every readable model gets the note; an unreadable one keeps only its own. The note says that the file `may have changed since the loop began`. `name the same model` stays, whatever `apart` says: it is where Ryan looks.
- **`tokens.py`** also knows the settings' models, so that `tokens.toml` is no second place to edit: the part after the last `/`, in small letters, with a dash for every sign but a letter or digit, as a record's key allows no more. A record that names a model which the settings no longer hold must stay readable, so take any readable name there. One line of `tests/test_loop_evidence.py` holds the opposite, `a model that is not listed`: it now expects that such a record is read, and that one whose model's name is unreadable is not. Change nothing else there. Unusable settings never stop a count.
### The role files
- **`engineer.md`, `reviewer.md`:** the brief no longer supplies models, and nothing says that they `must differ`. Step 2 runs `tools.loop.roles` with that file's own role, or in a plan with the plan's, once step 3 has made the folder and before anything is posted. `no:` means do nothing more and tell Ryan. `could not read:` means what exit code 6 means under "How to wait": run it again, try the other repository name, and if neither can read, stop. Never carry on unchecked. If a brief names another model, the answer counts; say so. If it says one model does both, the first lines of the pull request or review say that too. "Claude Code refuses" becomes "your agent tool refuses".
- **`planner.md`, `challenger.md`:** the row "What the brief must supply" says ``your role is `planner` `` (or `challenger`) in that command. Without it every plan would stop at `not a brief for the engineer`. Add no row for step 2 and do not write the command out there: #367's test takes neither. The short brief keeps a `Models:` line, which points to `roles.toml`. A card says `engineer: settings` and `reviewer: settings`. **`launchers.md`:** the session's model is the one that `roles.toml` gives its role.
### Known, and how
Ran, on main `45d9335`, and my version again on `073bdd5`: the names above; the commit query; a change to `roles.toml` already waits for a person, as `main-check` lists `tools/**`; and on my version with two other makers' models in the settings, #368's, #372's, #410's and the guard's tests passed. Read: the guard runs main's copy. Relayed: the saved tasks have their own model. Not shown by any test: that a session obeys the files, or is the model it says. Tests that run `gh` skip Windows, as #368's do.
