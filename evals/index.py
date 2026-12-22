"""The committed list of eval cases, ``evals/cases/index.txt`` (#286).

One line per case: what it is and what it expects. ``python -m evals`` and the unit
tests fail when the list and the case files disagree, so deleting a case or changing
what it expects needs a second, visible edit. It does not see a change to a case's
files, settings or ``markers``, and a branch can edit both together.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

CASES = Path(__file__).parent / "cases"
SHOWN = "evals/cases/index.txt"
EXPLAIN = "A removed or changed line has to be explained in the pull request."


def _line(path: Path) -> str:
    """One case, from its TOML as written: placeholders are never filled in here."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        if "description" not in data or "expect" not in data:
            return f"{path.name} incomplete: no description or expect"
        rules, pins = [], {}
        for entry in data["expect"]:
            if isinstance(entry, str):
                rules.append(entry)
                continue
            rules.append(entry["rule"])
            if pin := {key: value for key, value in entry.items() if key != "rule"}:
                pins[entry["rule"]] = pin
        parts = [path.name, data.get("kind", "commit"), f"expect={json.dumps(sorted(rules))}"]
        if pins:
            parts.append(f"pins={json.dumps(pins, sort_keys=True)}")
        if note := data.get("known_gap"):
            parts.append(f"known_gap={json.dumps(note)}")
        return " ".join(parts)
    except (ValueError, KeyError, TypeError):
        return f"{path.name} unreadable"


def build(folder: Path) -> list[str]:
    """The list the case files call for, sorted by name the same way on every platform."""
    return [_line(path) for path in sorted(folder.glob("*.toml"), key=lambda p: p.name)]


def _listed(folder: Path) -> list[str]:
    path = folder / "index.txt"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _by_name(lines: list[str]) -> dict[str, list[str]]:
    named: dict[str, list[str]] = {}
    for line in filter(None, lines):
        head, found, _ = line.partition(".toml ")
        named.setdefault(f"{head}.toml" if found else line, []).append(line)
    return named


def _differences(listed: list[str], wanted: list[str]) -> list[str]:
    old, new = _by_name(listed), _by_name(wanted)
    out = []
    for name in sorted(old.keys() | new.keys()):
        if name not in old:
            out.append(f"case not in the list: {new[name][0]}")
        elif name not in new:
            out += [f"listed, but no such case: {line}" for line in old[name]]
        elif old[name] != new[name]:
            if set(old[name]) == set(new[name]):
                out.append(f"listed more than once: {new[name][0]}")
            else:
                out += [f"differs: listed {line}" for line in old[name]]
                out.append(f"         case is {new[name][0]}")
    return out


def problems(folder: Path | None = None) -> str:
    """Why the list and the case files disagree, or "" when they agree."""
    folder = folder or CASES
    listed, wanted = _listed(folder), build(folder)
    if listed == wanted:
        return ""
    found = _differences(listed, wanted) or ["the lines are out of order, or there is a blank one"]
    return "\n".join(
        [
            f"{SHOWN} does not match evals/cases/:",
            *(f"  {line}" for line in found),
            "If the change to the cases is meant, run `python -m evals --write-index` and "
            f"commit the list. {EXPLAIN}",
        ]
    )


def write(folder: Path | None = None) -> str:
    """Rewrite the list, and say which lines went, changed or arrived."""
    folder = folder or CASES
    old, lines = _by_name(_listed(folder)), build(folder)
    new = _by_name(lines)
    with open(folder / "index.txt", "w", encoding="utf-8", newline="\n") as out:
        out.write("".join(f"{line}\n" for line in lines))
    report = [f"Wrote {SHOWN}: {len(lines)} cases."]
    for name in sorted(old.keys() | new.keys()):
        if name not in new:
            report.append(f"  removed: {old[name][0]}")
        elif name not in old:
            report.append(f"  added: {new[name][0]}")
        elif old[name][0] != new[name][0]:
            report += [f"  changed from: {old[name][0]}", f"            to: {new[name][0]}"]
    return "\n".join([*report, EXPLAIN])
