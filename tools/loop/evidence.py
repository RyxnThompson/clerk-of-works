"""Measure the current commit and write a pull request's evidence, so that no number is typed.

Each step is one call and keeps its result inside the repository's git folder. The text is put
together from what was kept. It posts nothing. The steps themselves are in evidence_steps.py,
and `compare`, which reads a pull request, is in evidence_compare.py.
What `carry` may keep from an earlier commit is decided in evidence_carry.py.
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
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tools.loop import cli, wait
from tools.loop import evidence_carry as carrying
from tools.loop import evidence_compare as comparison
from tools.loop import evidence_steps as steps

from clerk_of_works import git

CACHES = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
CODE = ("src", "tests", "tools", "evals")
NOTES = "?? .clerk/state/"  # `clerk task` writes notes here for every engineer; no test reads them
FILL = "<fill in>"
REPOSITORY = "clerk-of-works-org/clerk-of-works"
KEPT = 2  # the form of a kept result; one of another form is run again
FIELDS = (
    "role", "issue", "pr", "round", "cause", "answers", "brief", "model-start", "model", "session",
    "guard", "base", "measured", "head", "started", "finished", "gates", "fails-on-main",
    "catches", "acted-on", "false-blocks", "decisions", "escalate", "follow-ups", "tokens",
)  # fmt: skip
GIVEN = ("issue", "pr", "round", "brief")
REFUSED, INTERRUPTED = 2, 130
PASSED = ("pass", "ran")  # "ran": the step has no verdict of its own, so it says what it found
NOT_RUN = (carrying.CI, carrying.CARRIED)  # `carry` kept it: the step did not run on this commit
NOT_PROOF = "This was measured on the author's machine and is not proof."
LONG = " and ".join(f"{s} for {name}" for name, s in steps.LIMITS.items() if s > steps.SHORT)
HELP = f"""\
Commit first. Run the steps one at a time, each in its own call, then `text`. A step is stopped
when its time is up: {steps.SHORT} seconds, but {LONG}.
Those take longer than the 10 minutes a call in the foreground may last: run them in the background.
A step that passed is not run again for the same commit and merge base, except catches.
A step exits 0 only if it passed, and `text` only if every step did.
`compare` runs no step: it says whether a pull request's block matches what was kept.
`carry` runs no step: after a round that only brought main in, it leaves coverage to CI and keeps
the result of mutation from the commit it was measured on."""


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
    fresh.write_text(json.dumps(record | {"version": KEPT}), encoding="utf-8")
    fresh.replace(file)
    return record


def _kept(branch: steps.Branch, name: str) -> dict:
    with contextlib.suppress(OSError, ValueError, RecursionError):  # JSON nested too deeply
        record = json.loads(_file(branch, name).read_text(encoding="utf-8"))
        # An older version called mutants that nothing noticed a plain pass: run that again.
        if _well_formed(record) and (name, _said(record)) != ("mutation", "pass"):
            return record
    return _record("did not run")


def _well_formed(record: object) -> bool:
    """True for a result this version kept, so that nothing else is taken for a pass."""
    shape = _record("")
    if not isinstance(record, dict) or record.get("version") != KEPT:
        return False
    if any(type(record.get(key)) is not type(value) for key, value in shape.items()):
        return False
    return record["passed"] == (record["result"] in (*PASSED, *NOT_RUN)) and all(
        isinstance(value, str) for value in record["facts"].values()
    )


def _record(result: str, seconds: float = 0, outcome: steps.Outcome | None = None) -> dict:
    outcome = outcome or steps.Outcome(False, "", "")
    kept = {name: value for name, value in asdict(outcome).items() if name != "ran_only"}
    return {"result": result, "seconds": round(seconds), **kept}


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
    result = PASSED[outcome.ran_only] if outcome.passed else "FAIL"
    return _keep(branch, name, _record(result, time.monotonic() - started, outcome))


def _measure(branch: steps.Branch, name: str) -> steps.Outcome:
    try:
        outcome = steps.STEPS[name](branch)
        now = find_branch(branch.root)
    except subprocess.TimeoutExpired as error:
        output = steps.kept(f"{error.stdout or ''}\n{error.stderr or ''}")
        why = f"it ran out of time and was stopped{steps.noted(error)}"
        return steps.Outcome(False, name, output, why)
    except Refused as error:
        return steps.Outcome(False, name, "", f"the checkout changed during the step: {error}")
    except (steps.StepFailed, git.GitError, OSError, ValueError) as error:
        return steps.Outcome(False, name, "", str(error))
    if (now.commit, now.base) != (branch.commit, branch.base):
        return steps.Outcome(False, name, "", "the commit or its merge base changed meanwhile")
    return outcome


# endregion
# region Carry


def carry(branch: steps.Branch, source: str) -> str:
    """Keep for this commit what was measured on `source`: everything it may, or nothing."""
    _drop_carried(branch)
    names = carrying.settings()
    if why := carrying.objection(names, branch.root, source, branch.commit, branch.base):
        raise Refused(why)
    there = git.merge_base(branch.root, "origin/main", source)
    earlier = replace(branch, commit=source, base=there)
    kept = {name: _kept(earlier, name) for name in ("coverage", *names.carried)}
    for name, record in kept.items():
        if not record["passed"]:
            raise Refused(f"{name} did not pass on {source}: {_cell(_said(record))}")
        if record["result"] in NOT_RUN:
            raise Refused(
                f"{name} did not run on {source}: carry from {record['facts'].get('source')}"
            )
        now, why = carrying.CARRIED, f"from {source}: {_said(record)}"
        facts = {"carried": names.field(source)}
        if name == "coverage":
            now, why = carrying.CI, f"left to CI, as only main was added since {source}"
            record |= {"command": "", "output": ""}
            facts = {"test": carrying.CI}
        kept[name] = record | {
            "result": now,
            "why": why,
            "facts": record["facts"] | facts | {"source": source},
        }
    try:
        for name, record in kept.items():
            _keep(branch, name, record)
    except BaseException:
        _drop_carried(branch)
        raise
    return f"ci: {', '.join(sorted(names.ci))}\ncarried: {names.field(source)}\n"


def _drop_carried(branch: steps.Branch) -> None:
    for name in steps.STEPS:
        if _kept(branch, name)["result"] in NOT_RUN:
            _file(branch, name).unlink()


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
        if record["output"] or (record["passed"] and not record["why"]):
            output = _fenced(record["output"] or "(no output)")
            parts.append(f"**{name}**: {_said(record)}\n\n{output}")
    parts.append(
        "Coverage runs the whole suite, so its test run is the test result. "
        "`catches` holds only what Clerk logged on this machine, not in CI."
    )
    parts.append(_block(branch, records, given))
    return "\n\n".join(parts) + "\n", all(record["passed"] for record in records.values())


def _table(records: dict[str, dict]) -> str:
    rows = ["| Step | Command | Result | Time |", "| --- | --- | --- | --- |"]
    for name, record in records.items():
        ran = record["result"] in (*PASSED, "FAIL")
        cells = (name, record["command"], _said(record), f"{record['seconds']} s" if ran else "")
        rows.append(f"| {' | '.join(_cell(cell) for cell in cells)} |")
    return "\n".join(rows)


def _measured(records: dict[str, dict]) -> tuple[dict[str, str], dict[str, str]]:
    """Each gate, as far as it was measured, and the other facts the kept results hold."""
    facts: dict[str, str] = {}
    for step, record in records.items():
        trusted = step == "base" and record["passed"]
        facts |= {k: v for k, v in record["facts"].items() if k != "fails-on-main" or trusted}
    gates = {"test": facts.get("test", FILL)}
    for name in ("lint", "check-branch", "evals", "coverage"):
        gates[name] = {"pass": "pass", "FAIL": "fail", "ci": "ci"}.get(
            records[name]["result"], FILL
        )
    return gates, facts


def _block(branch: steps.Branch, records: dict[str, dict], given: dict[str, str]) -> str:
    gates, facts = _measured(records)
    fields = dict.fromkeys(FIELDS, FILL)
    fields |= {"role": "engineer", "base": branch.base, "head": "pending", **given}
    fields["measured"] = branch.commit
    fields["tokens"] = "in the tokens comment"  # tokens.py counts them
    fields["gates"] = " ".join(f"{name}={result}" for name, result in gates.items())
    fields |= {
        name: facts[name] for name in ("fails-on-main", "catches", "carried") if name in facts
    }
    lines = [f"{name}: {value}" for name, value in fields.items()]
    return "\n".join(["```loop-report", *lines, "```"])


# endregion
# region Compare


def compare(branch: steps.Branch, repository: str, pull: str) -> tuple[str, bool]:
    """Hold a pull request's block against what was kept for this commit."""
    records = {name: _kept(branch, name) for name in steps.STEPS}
    gates, facts = _measured(records)
    here = comparison.Measured(
        root=branch.root,
        commit=branch.commit,
        base=branch.base,
        gates=gates,
        fails_on_main=facts.get("fails-on-main", ""),
        carried=facts.get("carried", ""),
        said={name: _said(record) for name, record in records.items()},
    )
    clock = lambda: datetime.now(UTC)  # noqa: E731
    reader = wait.Reader(repository, clock() + timedelta(seconds=wait.CALL), clock)
    return comparison.compare(reader, pull, here)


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
        limit = steps.LIMITS[name]
        step.add_argument("--limit", type=float, default=limit, help="seconds, default %(default)s")
    kept = calls.add_parser("carry", parents=[shared], help="keep what only main's move left true")
    kept.add_argument("--from", dest="source", required=True, metavar="commit",
                      help="the newest commit on which every step ran, as a full id")  # fmt: skip
    text = calls.add_parser("text", parents=[shared], help="write the text from what was kept")
    for name in ("issue", "round"):
        text.add_argument(f"--{name}", type=_whole, required=True)
    text.add_argument("--pr", type=_whole, help="left to fill in if not given")
    text.add_argument("--brief", type=_link, required=True, help="the Brief: link")
    against = calls.add_parser(
        "compare",
        parents=[shared],
        help="say whether a pull request's block still matches",
        description=comparison.HELP,
    )
    against.add_argument("--pull", type=_whole, required=True)
    against.add_argument("--repo", type=cli._repository, default=REPOSITORY)
    return parser


@contextlib.contextmanager
def _index_left_alone() -> Iterator[None]:
    """Stop `git status` from rewriting the index to remember new file times."""
    before = os.environ.get("GIT_OPTIONAL_LOCKS")
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        yield
    finally:
        if before is None:
            del os.environ["GIT_OPTIONAL_LOCKS"]
        else:
            os.environ["GIT_OPTIONAL_LOCKS"] = before


def main(arguments: list[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    quiet = _index_left_alone() if options.call == "compare" else contextlib.nullcontext()
    try:
        with quiet:
            branch = find_branch(options.checkout)
            if options.call == "text":
                given = {name: getattr(options, name) or FILL for name in GIVEN}
                text, passed = write_text(branch, given)
            elif options.call == "carry":
                text, passed = carry(branch, options.source), True
            elif options.call == "compare":
                text, passed = compare(branch, options.repo, options.pull)
            else:
                record = run_step(branch, options.call, options.limit)
                text, passed = (
                    f"{record['output']}\n{options.call}: {_said(record)}\n",
                    record["passed"],
                )
    except (Refused, comparison.Refused, carrying.CannotCarry, git.GitError, OSError) as error:
        nothing = carrying.NOTHING if options.call == "carry" else ""
        sys.stderr.write(f"evidence: refused: {nothing}{error}\n")
        return REFUSED
    except KeyboardInterrupt as error:
        said = f"{options.call} was interrupted, so it has no result{steps.noted(error)}"
        sys.stderr.write(f"evidence: {said}\n")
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
