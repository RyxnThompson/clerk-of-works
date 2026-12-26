"""Count what this session used in tokens, and show it on the pull request, phase by phase.

A session can only count itself. It keeps its count in one comment on the issue, and the table on
the pull request is put together from the counts of every session. Only numbers, times, readable
model names and a scrambled session id are ever shown. It always exits 0, so that a failed count
never stops a loop. The card says what each part means: work/372/card.md.
Run it with: python3 -m tools.loop.tokens --help
"""

import argparse
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tools.loop import cli, wait
from tools.loop_guard import guard, roles, rules

RECORD, TABLE = "<!-- loop-tokens -->", "<!-- loop-tokens-table -->"
PHASES = ("plan", "plan-review", "build", "build-review")
KINDS = ("input", "cache-write", "cache-read", "output")
UNKNOWN, MISSING, PART = "unknown-model", "not recorded", "part not recorded"
NO_READ, NO_WRITE = "could not read GitHub", "could not write to GitHub"
ABOUT_RECORD = "Tokens, self-reported: this session counted itself. It is not a bill."
ABOUT_TABLE = """\
Each agent counted itself on its own machine, and nothing outside checks it. This is not a bill. \
The numbers add up every request, so they are higher than the size a session shows. Small \
background calls are missing, and so is the owner's own chat. `includes` means that the same \
session did that work too, and its numbers are in both places."""
HEADINGS = ("Phase", "Model", "Input", "Cache write", "Cache read", "Output", "As of (UTC)")

Numbers = tuple[int, ...]  # one for each of KINDS
Models = dict[str, Numbers]


class Failed(Exception):
    """Why there is no count. The words are ours, never an error's own."""


@dataclass
class Record:
    """One session's count for one phase of one pull request."""

    issue: int
    pull: int
    phase: str
    session: str  # scrambled, or `none`
    start: datetime | None  # the first answer's time
    as_of: datetime
    complete: str  # yes, part, or none when there are no numbers
    models: Models = field(default_factory=dict)


def count(settings: dict, options: argparse.Namespace, now: datetime) -> tuple[Record, str]:
    """This session's own count, and why it has no numbers, if it has none."""
    empty = Record(options.issue, options.pull, options.phase, "none", None, now, "none")
    for name in settings["readers"]:
        found = importlib.import_module(f"tools.loop.{name}").read(os.environ)
        if found is not None:
            break
    else:
        return empty, "no session"
    session, answers, whole = found
    empty = replace(empty, session=hashlib.sha256(session.encode()).hexdigest()[:12])
    if not answers:
        return empty, "no numbers"
    listed = {key: name for name in settings["models"] if (key := rules.model_of(name))}
    listed = _chosen() | listed  # the list's own spelling wins
    models: Models = {}
    for model, _, numbers in answers:
        # A name is text from the session's files: only the list's own spelling is used.
        short = isinstance(model, str) and len(model) <= 100
        name = listed.get(rules.model_of(model), UNKNOWN) if short else UNKNOWN
        _join(models, {name: numbers}, int.__add__)
    start = min(at for _, at, _ in answers)
    return replace(empty, start=start, complete="yes" if whole else "part", models=models), ""


def _chosen() -> dict[str, str]:
    """The settings' models: which each is, and its name as a record's key can hold it. Settings
    that cannot be used stop no count."""
    settings = guard.chosen_models()
    names = settings.models.values() if isinstance(settings, roles.Settings) else ()
    return {
        rules.model_of(name): re.sub("[^a-z0-9]", "-", name.lower().rpartition("/")[2]).strip("-")
        for name in names
    }


def _join(into: Models, more: Models, how: Callable[[int, int], int]) -> None:
    for name, numbers in more.items():
        into[name] = tuple(map(how, into.get(name, (0,) * len(KINDS)), numbers))


def merge(old: Record, new: Record) -> Record:
    """A newer count of the same session. It never goes down: files can be lost."""
    if not new.models:
        return old if old.models else new
    if not old.models:
        return new
    highest = dict(old.models)
    _join(highest, new.models, max)
    fell = highest != new.models
    lost = fell or new.start > old.start or "part" in (old.complete, new.complete)
    highest.pop(UNKNOWN, None)  # it may be on the list by now, so the newer count's stands
    return replace(
        new,
        start=min(old.start, new.start),
        as_of=max(old.as_of, new.as_of),
        complete="part" if lost else "yes",
        models=new.models | highest,
    )


def _stamp(at: datetime | None) -> str:
    return at.replace(tzinfo=None).isoformat(timespec="minutes") + "Z" if at else "none"


def _in_order(models: Models) -> list[tuple[str, Numbers]]:
    return sorted(models.items(), key=lambda item: (item[0] == UNKNOWN, item[0]))


def block(record: Record) -> str:
    models = ""
    for name, numbers in _in_order(record.models):
        given = " ".join(f"{kind}={n}" for kind, n in zip(KINDS, numbers, strict=True))
        models += f"{name}: {given}\n"
    return f"""\
```loop-tokens
issue: {record.issue}
pull: {record.pull}
phase: {record.phase}
session: {record.session}
from: {_stamp(record.start)}
as-of: {_stamp(record.as_of)}
complete: {record.complete}
{models}```"""


def parse(body: str, issue: int, listed: list[str]) -> Record | None:
    """The record in a comment, or None unless it is whole and in exactly the form of `block`."""
    blocks = rules.blocks_in(body, "loop-tokens")
    if len(blocks) != 1:
        return None
    fields = dict(blocks[0])
    try:
        start = fields.pop("from")
        record = Record(
            issue=int(fields.pop("issue")),
            pull=int(fields.pop("pull")),
            phase=fields.pop("phase"),
            session=fields.pop("session"),
            start=None if start == "none" else datetime.fromisoformat(start),
            as_of=datetime.fromisoformat(fields.pop("as-of")),
            complete=fields.pop("complete"),
            models={name: _numbers(text) for name, text in fields.items()},
        )
        # Written again, it must be the same: that settles the order and every spelling.
        same = f"\n{block(record)}\n" in "\n".join(["", *body.splitlines(), ""])
    except (KeyError, ValueError):
        return None
    # The settings may no longer hold a model that they held when this was written.
    named = all(name in (*listed, UNKNOWN) or rules.model_of(name) for name in record.models)
    known = record.phase in PHASES and named
    known = known and re.fullmatch(r"none|[0-9a-f]{12}", record.session)
    whole = record.complete in (("yes", "part") if record.models else ("none",))
    whole = whole and bool(record.start) == bool(record.models)
    whole = whole and not (record.models and record.session == "none")
    return record if same and known and whole and record.issue == issue else None


def _numbers(text: str) -> Numbers:
    numbers = tuple(int(part.rpartition("=")[2]) for part in text.split(" "))
    if not any(numbers) or not all(0 <= number < 10**15 for number in numbers):
        raise ValueError("not a count")
    return numbers


def table(records: list[Record], pull: int, phase: str, unreadable: bool) -> str:
    """The comment for a pull request. A card's shows its plan, a build's also its cards' plans."""
    plans, builds = PHASES[:2], PHASES[2:]
    if phase in plans:
        places = [(_name(one), pull, one) for one in plans]
    else:
        cards = sorted({one.pull for one in records if one.phase in plans})
        places = [(f"{_name(one)} (#{card})", card, one) for card in cards for one in plans]
        places = places or [(_name(one), 0, one) for one in plans]
        places += [(_name(one), pull, one) for one in builds]
    lines = [HEADINGS, ("---",) * len(HEADINGS)]
    for label, number, one in places:
        lines += [(label, *cells) for cells in _rows(records, number, one, unreadable)]
    shown = "\n".join(f"| {' | '.join(line)} |" for line in lines)
    return f"{TABLE}\n**Tokens for each phase**\n\n{shown}\n\n{ABOUT_TABLE}"


def _name(phase: str) -> str:
    return phase.replace("-", " ").capitalize()


def _rows(records: list[Record], pull: int, phase: str, unreadable: bool) -> list[tuple]:
    """One phase's rows, without its name: one for each model."""
    here = [one for one in records if (one.pull, one.phase) == (pull, phase)]
    counted = [one for one in here if one.models]
    if not counted:
        return [(MISSING,) * (len(HEADINGS) - 1)]
    # A session carried on under a new id may repeat the old answers, and starts when they do.
    starts: dict[datetime, Models] = {}
    for one in counted:
        _join(starts.setdefault(one.start, {}), one.models, max)
    total: Models = {}
    for models in starts.values():
        _join(total, models, int.__add__)
    newest = max(one.as_of for one in counted)
    notes = [f"{newest.day} {newest:%b %H:%M}"]
    if unreadable or len(here) > 1 or any(one.complete == "part" for one in here):
        notes.append(PART)
    notes += _also(records, here, pull, phase)
    last = "; ".join(notes)
    return [
        (name, *(f"{number:,}" for number in numbers), last) for name, numbers in _in_order(total)
    ]


def _also(records: list[Record], here: list[Record], pull: int, phase: str) -> list[str]:
    """What else the sessions of this phase did: their numbers cannot be split."""
    sessions = {one.session for one in here} - {"none"}
    others = [one for one in records if one.session in sessions]
    pulls = sorted({one.pull for one in others} - {pull})
    phases = {one.phase for one in others if one.pull == pull} - {phase}
    names = [_name(one) for one in PHASES if one in phases]
    return [f"includes {one}" for one in (*(f"#{number}" for number in pulls), *names)]


def look(
    reader: wait.Reader, new: Record, listed: list[str]
) -> tuple[dict[int, Record | None], list[int], datetime | None]:
    """Every read: the records on the issue by their comment, with None for one that cannot be
    read, the comments that hold the table, and when the phase began."""
    file = Path(rules.__file__).with_name("config.toml")
    agents = rules.load_config(file.read_text(encoding="utf-8")).agent_authors
    try:
        kept = _comments(reader, new.issue, agents, RECORD)
        tables = _comments(reader, new.pull, agents, TABLE)
        began = _began(reader, new, agents)
    except (wait.ReadError, KeyError, TypeError, ValueError, AttributeError):
        raise Failed(NO_READ) from None  # no answer, or one of another shape
    return {made: parse(body, new.issue, listed) for made, body in kept}, list(dict(tables)), began


def settle(
    new: Record, kept: Iterable[Record | None], began: datetime | None
) -> dict[tuple, Record]:
    """Every record that can be read, with this new count in its place."""
    if new.start:
        late = began is not None and new.start > began  # an earlier session began this phase
        start = new.start.replace(second=0, microsecond=0)
        new = replace(new, start=start, complete="part" if late else new.complete)
    records: dict[tuple, Record] = {}
    for one in [*filter(None, kept), new]:  # two copies of a record count once
        records[_key(one)] = merge(records.get(_key(one), one), one)
    return records


def _key(record: Record) -> tuple:
    return record.pull, record.phase, record.session


def _comments(
    reader: wait.Reader, number: int, agents: list[str], marker: str
) -> list[tuple[int, str]]:
    """The loop's own comments that start with this marker: their ids and texts."""
    found = []
    for one in reader.get_all(f"issues/{number}/comments"):
        entry = rules.comment_from_api(one)
        if entry.author in agents and entry.body.startswith(marker):
            found.append((int(one["id"]), entry.body))
    return found


def _began(reader: wait.Reader, record: Record, agents: list[str]) -> datetime | None:
    """When the phase's first session must have been at work already, or None if not known yet."""
    if not record.phase.endswith("review"):
        return datetime.fromisoformat(reader.get(f"pulls/{record.pull}")["created_at"])
    reviews = reader.get_all(f"pulls/{record.pull}/reviews")
    entries = [rules.review_from_api(one) for one in reviews if one["state"] != "PENDING"]
    return min(
        (
            entry.at
            for entry in entries
            if entry.author in agents and rules.blocks_in(entry.body, "loop-review")
        ),
        default=None,
    )


def write(reader: wait.Reader, number: int, comments: list[int], body: str) -> int:
    """Rewrite these comments, or post one on this thread. Returns the first one's id."""
    calls = [("PATCH", f"issues/comments/{one}") for one in comments]
    written = []
    for method, path in calls or [("POST", f"issues/{number}/comments")]:
        left = (reader.give_up_at - reader.clock()).total_seconds()
        if left <= 0:
            raise Failed(NO_WRITE)
        path = f"repos/{reader.repository}/{path}"
        try:
            done = subprocess.run(
                ["gh", "api", "--method", method, path, "--input", "-"],
                input=json.dumps({"body": body}).encode(),
                capture_output=True,
                timeout=min(wait.CALL, left),
                check=True,
            )
            written.append(int(json.loads(done.stdout)["id"]))
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            raise Failed(NO_WRITE) from None
    return written[0]


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise Failed("wrong arguments")


def _parser(repository: str) -> argparse.ArgumentParser:
    parser = _Parser(description=__doc__.partition("\n")[0], allow_abbrev=False)
    parser.add_argument("--issue", type=cli._whole, required=True, help="where the count is kept")
    parser.add_argument("--pull", type=cli._whole, required=True, help="where the table is shown")
    parser.add_argument("--phase", choices=PHASES, required=True, help="this session's work")
    parser.add_argument("--repo", type=cli._repository, default=repository)
    parser.add_argument("--post", action="store_true", help="write it; without this, only show it")
    return parser


def run(arguments: list[str] | None) -> str:
    """Count, read, then write the record before the table. Returns what to print."""
    now = datetime.now(UTC)
    file = Path(__file__).with_name("tokens.toml")
    settings = tomllib.loads(file.read_text(encoding="utf-8"))
    options = _parser(settings["repository"]).parse_args(arguments)
    until = now + timedelta(seconds=settings["seconds"])
    reader = wait.Reader(options.repo, until, lambda: datetime.now(UTC))
    new, why = count(settings, options, now.replace(second=0, microsecond=0))
    kept, tables, began = look(reader, new, settings["models"])
    records = settle(new, kept.values(), began)
    about = f"{RECORD}\n{ABOUT_RECORD}\n\n{block(records[_key(new)])}"
    shown = table(list(records.values()), options.pull, options.phase, None in kept.values())
    if not options.post:
        return f"would record:\n{about}\n\n{shown}"
    mine = [made for made, one in kept.items() if one and _key(one) == _key(new)]
    made = write(reader, options.issue, mine, about)
    write(reader, options.pull, tables, shown)
    if why:
        return f"not recorded: {why}"
    return f"recorded: https://github.com/{options.repo}/issues/{options.issue}#issuecomment-{made}"


def main(arguments: list[str] | None = None) -> int:
    try:
        said = run(arguments)
    except Failed as reason:
        said = f"not recorded: {reason}"
    except (Exception, KeyboardInterrupt):  # whatever went wrong, the loop goes on
        said = "not recorded: something went wrong"
    try:
        sys.stdout.write(f"{said}\n")
        sys.stdout.flush()
    except (OSError, ValueError, AttributeError):  # it is full, closed or not there
        sys.stdout = None  # so that Python does not try again as it ends
    return 0


if __name__ == "__main__":
    sys.exit(main())
