# Configuration

`.harness/config.toml` is merged over the built-in defaults in `src/harness/config.py`. Only set what you want to change.

## Severities

Each quality check takes `"block"`, `"warn"` or `"off"` under `[checks]`:

| Check | Default | What it catches |
| --- | --- | --- |
| `change-size` | warn (blocks above `change_block_lines`) | Changes too large to review well |
| `test-weakening` | warn | Net assertions removed while source changed, deleted test files, skipped tests |
| `todo-without-ticket` | warn | A TODO, FIXME, XXX or HACK marker inside a comment without a ticket reference (`ticket_pattern`) |
| `debug-statements` | warn | `print(`, `console.log(`, `debugger`, `breakpoint()` and similar in non-test source, except `paths.debug_allow` |
| `agents-md-size` | warn | `AGENTS.md` longer than `context.agents_md_max_lines` |

Red lines always block and ignore config: `secrets`, `forbidden-files`, `protected-paths`, `hook-bypass`.

## Sections

| Section | Keys |
| --- | --- |
| `[limits]` | `change_warn_lines` (400), `change_block_lines` (800), `change_exclude` (lockfiles, snapshots, minified files) |
| `[context]` | `window_tokens` (200000), `advisory` (0.50), `warning` (0.70), `stop` (0.85), `agents_md_max_lines` (100) |
| `[loops]` | `repeat_limit` (3), `window` (20), `stop_retries` (3) |
| `[paths]` | `protected`, `tests`, `forbidden`, `forbidden_allow`, `high_risk`, `debug_allow` (glob lists; `**` supported). `debug_allow` exempts files whose job is console output, such as CLIs |

## Allowing a false positive

Add `harness:allow-secret` as a comment on the line. Use sparingly: the marker is visible in review.
