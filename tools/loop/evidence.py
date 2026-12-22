"""Measure the current commit and write a pull request's evidence, so that no number is typed.

Each step is one call and keeps its result inside the repository's git folder. The text is put
together from what was kept. It posts nothing. The steps themselves are in evidence_steps.py.
Run it with: python3 -m tools.loop.evidence --help
"""

import argparse
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

from tools.loop import evidence_steps as steps

from clerk_of_works import git

LIMIT = 540  # seconds for a step, so that it ends before a tool call does
CACHES = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
CODE = ("src", "tests", "tools", "evals")
NOTES = "?? .clerk/state/"  # `clerk task` writes notes here for every engineer; no test reads them
FILL = "<fill in>"
FIELDS = (
    "role", "issue", "pr", "round", "brief", "model-start", "model", "session", "guard", "base",
    "head", "started", "finished", "gates", "fails-on-main", "catches", "acted-on",
    "false-blocks", "decisions", "escalate", "follow-ups", "tokens",
)  # fmt: skip
GIVEN = ("issue", "pr", "round", "brief")
REFUSED, INTERRUPTED = 2, 130
NOT_PROOF = "This was measured on the author's machine and is not proof."
HELP = f"""\
Commit first. Run the steps one at a time, each in its own call, then `text`. Together they take
longer than the 10 minutes a tool call may last; each one is stopped after {LIMIT} seconds.
A step that passed is not run again for the same commit and merge base, except catches.
A step exits 0 only if it passed, and `text` only if every step did."""


class Refused(Exception):
    """The branch cannot be measured as it is."""


def find_branch(checkout: Path) -> steps.Branch:
    """The commit to measure. Refuses anything the tests could see that the commit lacks."""
    root = Path(git.run(checkout, "rev-parse", "--show-toplevel").strip())
    status = git.run(root, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
    if changed := [entry for entry in status if entry and not entry.startswith(NOTES)]:
        raise Refused(f"uncommitted changes, commit them first: {', '.join(changed)}")
    options = ("-z", "--others", "--ignored", "--exclude-standard", "--", *CODE)
    ignored = git.run(root, "ls-files", *options).split("\0")
    if hidden := [name for name in ignored if name and not CACHES & set(Path(name).parts)]:
        raise Refused(f"ignored files that the commit does not hold: {', '.join(hidden)}")
    commit = git.head(root)
    base = git.merge_base(root, "origin/main", "HEAD")
    if commit == base:
        raise Refused("this branch has no commit that origin/main lacks")
    return steps.Branch(root, commit, base)


# region Kept results


def _file(branch: steps.Branch, name: str) -> Path:
    folder = Path(git.run(branch.root, "rev-parse", "--absolute-git-dir").strip())
    return folder / "loop-evidence" / f"{branch.commit}-{branch.base}" / f"{name}.json"


def _keep(branch: steps.Branch, name: str, record: dict) -> dict:
    file = _file(branch, name)
    file.parent.mkdir(parents=True, exist_ok=True)
    fresh = file.with_suffix(".new")
    fresh.write_text(json.dumps(record), encoding="utf-8")
    fresh.replace(file)
    return record


def _kept(branch: steps.Branch, name: str) -> dict:
    with contextlib.suppress(OSError, ValueError):
        return json.loads(_file(branch, name).read_text(encoding="utf-8"))
    return _record("did not run")


def _record(result: str, seconds: float = 0, outcome: steps.Outcome | None = None) -> dict:
    outcome = outcome or steps.Outcome(False, "", "")
    return {"result": result, "seconds": round(seconds), **asdict(outcome)}


# endregion
# region One step


def run_step(branch: steps.Branch, name: str, limit: float) -> dict:
    """Run a step and keep its result, or return the pass that is already kept."""
    before = _kept(branch, name)
    if before["passed"] and name != "catches":  # catches grow without a new commit
        return before
    _keep(branch, name, _record("interrupted"))  # stands if this process is stopped
    started = time.monotonic()
    outcome = _measure(replace(branch, deadline=started + limit), name)
    result = "pass" if outcome.passed else "FAIL"
    return _keep(branch, name, _record(result, time.monotonic() - started, outcome))


def _measure(branch: steps.Branch, name: str) -> steps.Outcome:
    try:
        outcome = steps.STEPS[name](branch)
        now = find_branch(branch.root)
    except subprocess.TimeoutExpired as error:
        output = steps.kept(f"{error.stdout or ''}\n{error.stderr or ''}")
        return steps.Outcome(False, name, output, "it ran out of time and was stopped")
    except Refused as error:
        return steps.Outcome(False, name, "", f"the checkout changed during the step: {error}")
    except (steps.StepFailed, git.GitError, OSError, ValueError) as error:
        return steps.Outcome(False, name, "", str(error))
    if (now.commit, now.base) != (branch.commit, branch.base):
        return steps.Outcome(False, name, "", "the commit or its merge base changed meanwhile")
    return outcome


# endregion
# region The text


def _said(record: dict) -> str:
    return record["result"] + (f": {record['why']}" if record["why"] else "")


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _fenced(text: str) -> str:
    """Longer than any fence inside, so that nothing in the output can end it."""
    longest = max((len(run) for run in re.findall(r"`{3,}", text)), default=2)
    fence = "`" * (longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def write_text(branch: steps.Branch, given: dict[str, str]) -> tuple[str, bool]:
    """The evidence for a pull request, and whether every step passed."""
    records = {name: _kept(branch, name) for name in steps.STEPS}
    parts = [
        f"Measured commit `{branch.commit}` against its merge base with `origin/main`, "
        f"`{branch.base}`. {NOT_PROOF}",
        _table(records),
    ]
    for name, record in records.items():
        if record["output"]:
            parts.append(f"**{name}**: {_said(record)}\n\n{_fenced(record['output'])}")
    parts.append(
        "Coverage runs the whole suite, so its test run is the test result. "
        "`catches` holds only what Clerk logged on this machine, not in CI."
    )
    parts.append(_block(branch, records, given))
    return "\n\n".join(parts) + "\n", all(record["passed"] for record in records.values())


def _table(records: dict[str, dict]) -> str:
    rows = ["| Step | Command | Result | Time |", "| --- | --- | --- | --- |"]
    for name, record in records.items():
        ran = record["result"] in ("pass", "FAIL")
        cells = (name, record["command"], _said(record), f"{record['seconds']} s" if ran else "")
        rows.append(f"| {' | '.join(_cell(cell) for cell in cells)} |")
    return "\n".join(rows)


def _block(branch: steps.Branch, records: dict[str, dict], given: dict[str, str]) -> str:
    facts: dict[str, str] = {}
    for record in records.values():
        facts |= record["facts"]
    gates = {"test": facts.get("test", FILL)}
    for name in ("lint", "check-branch", "evals", "coverage"):
        gates[name] = {"pass": "pass", "FAIL": "fail"}.get(records[name]["result"], FILL)
    fields = dict.fromkeys(FIELDS, FILL)
    fields |= {"role": "engineer", "base": branch.base, "head": "pending", **given}
    fields["gates"] = " ".join(f"{name}={result}" for name, result in gates.items())
    fields |= {name: facts[name] for name in ("fails-on-main", "catches") if name in facts}
    lines = [f"{name}: {value}" for name, value in fields.items()]
    return "\n".join(["```loop-report", *lines, "```"])


# endregion
# region Arguments


def _whole(text: str) -> str:
    if not re.fullmatch(r"0|[1-9][0-9]{0,8}", text):
        raise ValueError("not a whole number")
    return text


def _link(text: str) -> str:
    if not re.fullmatch(r"https://\S+", text):
        raise ValueError("not a link")
    return text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.loop.evidence",
        description=__doc__.partition("\n")[0],
        epilog=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--checkout", type=Path, default=Path(), help="default: this folder")
    calls = parser.add_subparsers(dest="call", required=True, metavar="step")
    for name in steps.STEPS:
        step = calls.add_parser(name, parents=[shared], help=f"run and keep the {name} step")
        step.add_argument("--limit", type=float, default=LIMIT, help="seconds, default %(default)s")
    text = calls.add_parser("text", parents=[shared], help="write the text from what was kept")
    for name in ("issue", "round"):
        text.add_argument(f"--{name}", type=_whole, required=True)
    text.add_argument("--pr", type=_whole, help="left to fill in if not given")
    text.add_argument("--brief", type=_link, required=True, help="the Brief: link")
    return parser


def main(arguments: list[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    try:
        branch = find_branch(options.checkout)
        if options.call == "text":
            given = {name: getattr(options, name) or FILL for name in GIVEN}
            text, passed = write_text(branch, given)
        else:
            record = run_step(branch, options.call, options.limit)
            text, passed = (
                f"{record['output']}\n{options.call}: {_said(record)}\n",
                record["passed"],
            )
    except (Refused, git.GitError, OSError) as error:
        sys.stderr.write(f"evidence: refused: {error}\n")
        return REFUSED
    except KeyboardInterrupt:
        sys.stderr.write(f"evidence: {options.call} was interrupted, so it has no result\n")
        return INTERRUPTED
    sys.stdout.write(text.lstrip("\n"))
    return 0 if passed else 1


# endregion

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # stop children, then clean up
    with open(os.devnull) as nothing:
        os.dup2(nothing.fileno(), 0)  # every child process gets closed input
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
