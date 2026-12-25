"""Hold a pull request's `loop-report` block against what was measured on this machine.

It runs no step and writes nothing. A pull request's description is not to be trusted: a value
from it is shown only when it fits its form, so no text of its own is ever written out. This
file must not import evidence.py, which `python -m` loads a second time.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from tools.loop import evidence_carry as carrying
from tools.loop import wait
from tools.loop_guard import rules

GATES = ("test", "lint", "check-branch", "evals", "coverage")
HELP = (
    "Say which fields of a pull request's block still match what the steps measured here. Run "
    "no step. A match means the author's numbers were measured again on this machine only if "
    "the steps were run here by someone else. Run by the author, it only finds copying mistakes "
    "and old evidence. Exit 0: every compared field matches. 1: one does not. 2: refused."
)
NEVER = (
    "Never compared: `catches`, because it holds what Clerk logged on the author's machine, "
    "and the fields a session types."
)
_SHA = re.compile(r"[0-9a-f]{40}")
_SPLIT = re.compile(
    rf"({wait.WHOLE.pattern})(?: \(({wait.WHOLE.pattern}) fail there, "
    rf"({wait.WHOLE.pattern}) cannot be loaded there\))?"
)

Verdict = tuple[str, bool]  # what to say about a field, and whether the call may still pass
SHOWN = "matches: only main was added since; the result itself was not measured here"
MATCHES: Verdict = ("matches", True)
UNREADABLE: Verdict = ("unreadable", False)


class Refused(Exception):
    """Nothing can be compared. The message holds no text from the pull request."""


@dataclass(frozen=True)
class Measured:
    """What was kept for this folder's commit and merge base."""

    root: Path
    commit: str
    base: str
    gates: dict[str, str]  # as `text` would write them
    fails_on_main: str  # empty if not measured
    carried: str  # as `text` would write it, empty if nothing was carried
    said: dict[str, str]  # each step's result, and why


def compare(reader: wait.Reader, pull: str, here: Measured) -> tuple[str, bool]:
    """One line for each field, and whether the call passes."""
    head, body = _read(reader, pull)
    if head != here.commit:
        raise Refused(f"this folder is at {here.commit}, and the pull request is at {head}")
    blocks = rules.blocks_in(body, "loop-report")
    if len(blocks) != 1:
        raise Refused(f"the description holds {len(blocks)} `loop-report` blocks, not one")
    verdicts = _verdicts(blocks[0], head, here, reader)
    lines = [f"{name}: {said}" for name, (said, _) in verdicts.items()]
    return "\n".join([*lines, NEVER]) + "\n", all(passed for _, passed in verdicts.values())


def _read(reader: wait.Reader, pull: str) -> tuple[str, str]:
    """The pull request's head and description."""
    try:
        answer = reader.get(f"pulls/{pull}")
    except wait.ReadError as error:
        raise Refused(f"GitHub could not be read: {error}") from None
    try:
        head, body = answer["head"]["sha"], answer["body"]
    except (KeyError, TypeError):
        head, body = None, None
    known = isinstance(head, str) and _SHA.fullmatch(head)
    if not known or not isinstance(body, str | None) or "body" not in answer:
        raise Refused("GitHub's answer has no head or description")
    return head, body or ""


def _verdicts(
    block: rules.Fields, head: str, here: Measured, reader: wait.Reader
) -> dict[str, Verdict]:
    said = block.get("head", "")
    current = rules.same_commit(said, head)
    return {
        "head": ("not set yet (pending)", True) if said == "pending" else _commit(said, head),
        "measured": _measured_commit(block, head, current),
        "base": _base(block.get("base", ""), here.base),
        **_gates(block.get("gates", ""), here, reader),
        **_carried(block, here),
        "fails-on-main": _fails_on_main(block.get("fails-on-main", ""), here),
    }


def _commit(said: str, head: str) -> Verdict:
    """A commit id that should be the pull request's current head."""
    if not rules.same_commit(said, said):
        return UNREADABLE
    if rules.same_commit(said, head):
        return MATCHES
    return f"OUT OF DATE: the block says {said}, the pull request is at {head}", False


def _measured_commit(block: rules.Fields, head: str, current: bool) -> Verdict:
    """Blocks written before the field existed pass, if their `head` is the current commit."""
    if "measured" not in block:
        return "not measured: the block has no `measured` field", current
    return _commit(block["measured"], head)


def _base(said: str, base: str) -> Verdict:
    if not rules.same_commit(said, said):
        return UNREADABLE
    if rules.same_commit(said, base):
        return MATCHES
    hint = "fetch origin/main, or the branch was rebased"
    return f"DIFFERENT: the block says {said}, here {base}; {hint}", False


def _gates(line: str, here: Measured, reader: wait.Reader) -> dict[str, Verdict]:
    words = [word.partition("=") for word in line.split()]
    known = all(name in GATES and equals for name, equals, _ in words)
    verdicts = {}
    for gate in GATES:
        values = [value for name, _, value in words if name == gate]
        readable = known and len(values) == 1 and values[0] in ("pass", "fail", carrying.CI)
        verdicts[gate] = _gate(gate, values[0], here) if readable else UNREADABLE
        if readable and values[0] == carrying.CI:
            verdicts[gate] = _left_to_ci(gate, here, reader)
    return verdicts


def _left_to_ci(gate: str, here: Measured, reader: wait.Reader) -> Verdict:
    """What ran here decides. If nothing did, each check that shows the gate must have passed."""
    checks = carrying.settings().ci.get(gate)
    if not checks:
        return UNREADABLE
    why = _plain(here.said["coverage" if gate == "test" else gate])
    if here.gates[gate] == "fail" or why.startswith("FAIL"):
        return f"DIFFERENT: the block leaves it to CI, here fail ({why})", False
    if here.gates[gate] == "pass":
        return MATCHES
    passed = _passed_checks(reader, here.commit)
    if missing := [name for name in checks if not passed.get(name)]:
        return f"NOT PASSED by CI on this commit: {', '.join(missing)}", False
    return "matches: CI passed it on this commit", True


def _passed_checks(reader: wait.Reader, commit: str) -> dict[str, bool]:
    """Each check of a commit, and whether it passed each time it is there. This and `_read` are
    all that asks the platform."""
    passed: dict[str, bool] = {}
    try:
        for run in reader.get_all(f"commits/{commit}/check-runs", "check_runs"):
            good = run["status"] == "completed" and run["conclusion"] == "success"
            passed[run["name"]] = good and passed.get(run["name"], True)
    except wait.ReadError as error:
        raise Refused(f"the checks could not be read: {error}") from None
    except (KeyError, TypeError):
        raise Refused("the answer about the checks has an unexpected shape") from None
    return passed


def _carried(block: rules.Fields, here: Measured) -> dict[str, Verdict]:
    """Checked from git, whoever measured. Not in the answer when there is nothing to check."""
    said = block.get("carried")
    if said is None:
        left = f"={carrying.CI}" in block.get("gates", "")
        why = "DIFFERENT: the block does not say what was carried, and from where"
        return {"carried": (why, False)} if here.carried or left else {}
    names = carrying.settings()
    source = said.rpartition(" ")[2]
    if not carrying.FULL.fullmatch(source) or said != names.field(source):
        return {"carried": UNREADABLE}
    if here.carried and here.carried != said:
        return {"carried": (f"DIFFERENT: the block says {said}, here {here.carried}", False)}
    why = carrying.objection(names, here.root, source, here.commit, here.base)
    return {"carried": (f"DIFFERENT: {_plain(why)}", False) if why else (SHOWN, True)}


def _gate(gate: str, said: str, here: Measured) -> Verdict:
    measured = here.gates[gate]
    # The test result comes from the coverage run.
    why = _plain(here.said["coverage" if gate == "test" else gate])
    if measured not in ("pass", "fail", carrying.CI):
        return f"not measured: {why}", False
    if said != measured:
        because = f" ({why})" if measured == "fail" else ""
        return f"DIFFERENT: the block says {said}, here {measured}{because}", False
    return MATCHES if said == "pass" else (f"both say fail ({why})", False)


def _plain(text: str) -> str:
    """One printable line."""
    return "".join(letter if letter.isprintable() else "?" for letter in " ".join(text.split()))


def _count(text: str) -> tuple[str, ...] | None:
    """The total, then the two parts if given. None for another form or a sum that is wrong."""
    found = _SPLIT.fullmatch(text)
    if not found:
        return None
    total, fail, unloaded = found.groups()
    if fail is None:
        return (total,)
    return (total, fail, unloaded) if int(fail) + int(unloaded) == int(total) else None


def _fails_on_main(said: str, here: Measured) -> Verdict:
    block, measured = _count(said), _count(here.fails_on_main)
    if block is None:
        return UNREADABLE
    if measured is None:
        return f"not measured: {_plain(here.said['base'])}", False
    if block != measured[: len(block)]:
        return f"DIFFERENT: the block says {said}, here {here.fails_on_main}", False
    if len(block) == 1:
        return f"matches (the total; here {here.fails_on_main})", True
    return MATCHES
