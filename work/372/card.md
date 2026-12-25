# Card for #372: tokens for each phase
**Outcome.** Each build's pull request shows, in one comment, what its plan, plan review, build and build review used in tokens. No agent takes an extra step for it.

Start: when merged
Merge: Ryan
## What you would see
| Phase | Model | Input | Cache write | Cache read | Output | As of (UTC) |
| --- | --- | --- | --- | --- | --- | --- |
| Plan (#396) | claude-opus-5-6 | 165 | 470,331 | 22,246,117 | 124,071 | 24 Dec 17:27 |
| Plan review (#396) | not recorded | not recorded | not recorded | not recorded | not recorded | not recorded |
| Build | claude-opus-5-6 | 18 | 112,454 | 978,338 | 24,391 | 24 Dec 22:01; part not recorded |

*An example; only the first row's numbers are real.* Cache reads are text read again, cheaply: here 97% of the tokens, 42% of the cost. A card's pull request shows its plan rows only.
## Must never happen
- **N1.** A missing number reads as none, or a known part as the whole. `test_n1_*`
- **N2.** Any text from a session's files leaves the machine. Only counts, times, listed model names and a scrambled session id do. `test_n2_*`
- **N3.** A failed count stops a hand-over or a review. `test_n3_*`
## Decisions for Ryan
1. **Show a price?** (a) No. **Advice: a.** You pay a subscription, and prices change. (b) List prices: easier to compare, but someone must keep them right, and it can look like a bill.
2. **Where?** (a) One comment that updates itself, fed by a small one on the issue for each session. Each can notify you once. **Advice: a.** (b) The description: at the top, but it misses the newest review.
3. **One session does two builds, as #368's did.** (a) The second shows the whole session and says `includes #397`. **Advice: a.** (b) Subtract the first: tidier, but work between them lands on the wrong one.

**Merging takes the advice in all three.**
## What this cannot do
- **It is no bill and no proof.** Each agent counts itself; nothing outside checks it.
- **Numbers are a little low.** Small background calls are not in the files.
- **Your chat with the interface session is not here.** It belongs to no pull request, so it waits for a later card.
- **Only Claude Code can be counted.** Others say `not recorded` until someone adds a reader.
- **The table can miss** that a session ended before its first count, or worked on another issue too.

## For the engineer
```loop-build
engineer: anthropic/claude-opus-5-6
reviewer: anthropic/claude-fable-5-2
size: warn 420, block 520
first-line: Refs #372 (tokens for each phase; the record of each loop follows)
files: tools/loop/tokens.py, tools/loop/tokens_claude_code.py, tools/loop/tokens.toml, tools/loop/evidence.py, tools/loop/engineer.md, tools/loop/reviewer.md, docs/how-to/record-what-the-work-took.md, tests/test_loop_evidence.py, tests/test_card_372.py, .gitignore, .clerk/state/372/
```
Size counts source and documents, never tests. My trial version was 365 lines in the three new files and about 10 elsewhere. If the whole would pass 520, ask Ryan for a split; never join lines to fit. In `tests/test_card_372.py` only the marks change. Any other file: stop and ask. Names of people, accounts, products and models go in settings. Reuse `wait.Reader`, `rules.blocks_in`, `rules.model_of` and `agent_authors`. Structure and other words are yours; list anything this card does not say.
### The command: `python3 -m tools.loop.tokens --issue <n> --pull <n> --phase plan|plan-review|build|build-review [--repo <owner/name>] [--post]`
- **It always exits 0,** wrong arguments and unknown faults included, and gives up on GitHub after 60 seconds. The first line it prints is `recorded: <the record's link>`, `would record:` (no `--post`: it then shows the record and the table, and writes nothing), or `not recorded: <reason>`: `no session`, `no numbers`, `could not read GitHub`, `could not write to GitHub`, or fixed words of yours. No error's own text is shown, nor `gh`'s, and nothing goes to stderr. The limit is `seconds = 60` in `tokens.toml`.
- **In order:** count; read the issue's comments, the pull request's, and when the phase began, every page; write the record, then the table. If any read fails, write nothing. With no number, still write a record that says so, and the table; the first line then gives the count's reason. Writes are `gh api --method POST|PATCH <path> --input -`, on issue comments only.
### The count, for Claude Code (`tokens_claude_code.py`)
- **Files.** `CLAUDE_CODE_SESSION_ID`, only if it has a UUID's form, names the session; without it, `no session`. In `projects/` of `CLAUDE_CONFIG_DIR`, or of `~/.claude`: `*/<id>.jsonl`, and every `.jsonl` at any depth in `*/<id>/`, where sub-agents are. Never another session's, and never the newest file as a guess.
- **Lines.** Only `type: assistant` counts: `message.id`, `message.model`, `timestamp`, and from `message.usage` `input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`, `output_tokens`. One answer has several lines, and may be in two files: count each id once, with the highest of each number. An answer whose four numbers are all 0 is the tool's own message: leave it out. What follows the last line break is still being written: leave it out.
- **`part`,** never a guess and never a stop, when anything is left out: no main file though there are sub-agents' files; a file that cannot be opened; a broken line; an answer with no id, or a time that is missing or cannot be read or converted; a number that is missing, negative or not whole; a `usage.iterations` entry whose `type` is not `message`; a line with `type: system` and `subtype: compact_boundary` (the session was summarised). No answers at all: `no numbers`.
- **Models.** Compare by `rules.model_of` with the list in `tokens.toml`, and print the list's spelling. Any other is `unknown-model`, with its numbers. Never the file's own words.
- **Another maker's agent:** one module per tool, `tokens_<name>.py`, named in `tokens.toml`. Each says whether the session is its own, and gives each answer's model, time and four numbers, and whether anything was left out. None fits: `no session`.
### The record: one comment on the issue for each session, phase and pull request, rewritten in place
- It starts `<!-- loop-tokens -->`, says it is self-reported and not a bill, and has one `loop-tokens` block with, in order: `issue`, `pull`, `phase`, `session` (the first 12 of the id's SHA-256, or `none`), `from` (the first answer's time, or `none`) and `as-of` (both `2026-12-24T21:57Z`), `complete: yes|part|none`, then for each model `<model>: input=1 cache-write=2 cache-read=3 output=4`.
- **A new count of the same session replaces the old, but never goes down.** Keep the highest of each number and the earliest `from`; but `unknown-model` is always the newest count's, as that model may be on the list by now. If any number fell, or `from` got later, files were lost: `part`. Once `part`, always `part`. A count with no numbers leaves an older one that has some as it was.
- **`part` too** if `from` is later than the pull request's opening (for a review phase: than the first `loop-review` there by `agent_authors`): an earlier session began this phase.
- Read only records by `agent_authors`, and only whole ones in exactly this form. One of theirs that cannot be read may belong to any phase, so every row with numbers says `part not recorded`.
### The table: one comment on the pull request, starting `<!-- loop-tokens-table -->`, rewritten each time from the records
- If there are two, as both roles may post their first at once, rewrite both with the same text. The same for two copies of a record, which count once.
- The columns are those above; numbers have commas; one row for each phase and model. `As of` is the newest count, `24 Dec 22:01`, then, each after `; `, `part not recorded` and `includes #<n>`.
- On a build: both `Plan (#<n>)` and `Plan review (#<n>)` for each card's pull request that has any record on this issue (`Plan` and `Plan review` if none has), and `Build` and `Build review` of this pull request only. On a card: `Plan` and `Plan review` of this one. A phase with no numbers has one row, with `not recorded` in every cell. Sessions of one phase are added, but those with the same `from` count once, with the highest of each number: a session carried on under a new id may repeat the old answers. More than one session always says `part not recorded`. `includes #<n>`: a session of this row has a record for that other pull request; `includes Plan` (or another phase's name): for that phase of this one.
- Below it, in your words: each agent counted on its own machine, it is `not a bill`, small background calls are missing, and the owner's own chat is not in it.
### The other files
- **Role files:** once there is a pull request, the count goes before every `tools.loop.wait`, in the same call: `(cd <folder> && { python3 -m tools.loop.tokens … --post; python3 -m tools.loop.wait …; })`. The `;` keeps the wait's exit code, and the braces keep the wait from running in the wrong folder. That covers each hand-over, each review and leaving, with no extra call. Say this once, under "How to wait", with both of the role's phases in backquotes; that it is allowed where the file says to post nothing; never to repeat it, or make a call only for it; and that an event about a tokens comment is no reason to run anything. The engineer's block says `tokens: in the tokens comment`; `evidence.py` writes that line, and `test_loop_evidence.py` expects it. The how-to page says where the numbers are.
### Known, and how
Tried in the planner's own session (Claude Code 2.1.358): a sub-agent has its own file, and its own model; every line of one answer held the same numbers. Comments start no workflow here. Not tried: a summarised session, one carried on elsewhere, and `iterations` of another type (each says `part` when seen), and whether an edited comment wakes a session that watches the pull request. All tests but the role files' skip Windows, as `gh` is a script there. Whichever other change to the loop's tools lands first, what is written here must be true after yours.
