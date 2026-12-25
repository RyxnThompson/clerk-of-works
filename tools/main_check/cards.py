"""Only for a project with cards: which card a pull request is held to, and whether it kept to
that card's list. A card is an approved plan, and its list names the files its build may change.

The settings say where a card is, never this file. Without their table `cards`, nothing here runs.
The rule is work/398/card.md's.
"""

import re
from collections import Counter
from typing import NamedTuple

from tools.main_check.change import Change, File, quoted
from tools.main_check.github import Pull
from tools.main_check.settings import ISSUE, Cards, Settings, matches

NO_CARD = "no card"  # what is recorded when there was none to compare with
_NUMBER = "[1-9][0-9]{0,8}"
_NAMED = re.compile(rf"(?<![^\W_])(?<![/&])#({_NUMBER})(?![0-9])")
# What can hide a block from a reader, or show one that is not read here: after any quote and list
# marks, a tag, a fence of tildes, or a fence that does not start its line.
_HIDES = re.compile(r"(?:\s|>|[-*+]|[0-9]+[.)])*(?:<|~~~|(?!^)```)")


class Compared(NamedTuple):
    """What is said of one pull request and its card."""

    words: str = ""  # for the title
    lines: tuple[str, ...] = ()  # for the summary
    waits: bool = False
    card: str = ""  # for the record: `#<n>`, NO_CARD, or nothing when nothing was compared


def compare(settings: Settings, cards: Cards, change: Change, pull: Pull) -> Compared:
    if pull.author in settings.people:
        return Compared(lines=("Not compared with a card: a person who decides opened it.",))
    files = change.files()
    return _planning(cards, change, files) or _build(cards, change, files, pull.first)


def _planning(cards: Cards, change: Change, files: list[File]) -> Compared | None:
    """The answer for a change to one card and to nothing but what may come with that card."""
    first, *rest = map(re.escape, cards.card.split(ISSUE))
    form = re.compile(first + f"({_NUMBER})" + r"\1".join(rest))
    issues = {found[1] for file in files if (found := form.fullmatch(file.path))}
    if len(issues) != 1:
        return None
    issue = issues.pop()
    own = [pattern.replace(ISSUE, issue) for pattern in cards.own]
    if not all(matches(file.path, own) for file in files):
        return None
    path = cards.card.replace(ISSUE, issue)
    text, before = change.text(change.commit, path), change.text(change.main, path)
    words = f"only the card of #{issue}"
    entries = listed(text or "", cards.block)
    if not entries:
        return Compared(f"{words}, whose list cannot be used")
    old = entries if before is None else listed(before, cards.block) or []
    new = [entry for entry in dict.fromkeys(entries) if entry not in old]
    if new:
        words += ", whose list grew"
    return Compared(words, tuple(f"- new on the list: {quoted(entry)}" for entry in new))


def _build(cards: Cards, change: Change, files: list[File], first: str) -> Compared:
    """Any other change is held to the card that its description's first line names."""
    issues = set(_NAMED.findall(first))
    if len(issues) != 1:
        return _none(f"the first line names {'more than one' if issues else 'none'}")
    name = f"#{issues.copy().pop()}"
    text = change.text(change.main, cards.card.replace(ISSUE, name[1:]))
    if text is None:
        return _none(f"{name} has none")
    entries = listed(text, cards.block)
    if not entries:
        return _none(f"{name}'s list cannot be used" if entries is None else f"{name} has no list")
    heading = next(line for line in text.replace("\r\n", "\n").split("\n") if line.strip())
    lines = [f"Compared with card {name}, as main has it: {quoted(heading)}"]
    outside, by_folder = [], Counter()
    for file in files:
        folder = next((x for x in entries if x.endswith("/") and file.path.startswith(x)), "")
        if file.path not in entries and folder:
            by_folder[folder] += 1
        elif file.path not in entries:
            outside.append(f"- outside card {name}: {quoted(file.path)} ({file.how})")
    lines += outside
    for folder, count in by_folder.items():
        lines.append(f"- on card {name} by its folder {quoted(folder)}: {_files(count)}")
    words = f"card {name} names every file"
    if outside:
        words = f"OUTSIDE CARD {name} ({_files(len(outside))})"
    return Compared(words, tuple(lines), bool(outside), name)


def _none(why: str) -> Compared:
    line = f"No list of files to hold this change to: {why}."
    return Compared(f"no card to compare with ({why})", (line,), True, NO_CARD)


def _files(count: int) -> str:
    return "1 file" if count == 1 else f"{count} files"


def listed(text: str, block: str) -> list[str] | None:
    """The files a card names. None if its list cannot be used, and empty if it has no list."""
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")  # and nowhere else, as GitHub has it: never `splitlines`
    # GitHub shows what stands between two lines of `---` at the top as a table of its values.
    odd = "\r" in text or "\ufeff" in text or text.startswith("---")
    if odd or any(map(_can_hide, lines)):
        return None
    blocks: list[list[str]] = []
    fence, ours, stray = "", False, False
    for line in lines:
        ticks = line[: len(line) - len(line.lstrip("`"))]
        if fence and line == ticks and len(ticks) >= len(fence):
            fence = ""
        elif fence and ours:
            blocks[-1].append(line)
        elif not fence and len(ticks) >= 3:
            fence, ours = ticks, line == ticks + block
            if ours:
                blocks.append([])
        elif not fence and line.startswith("files:"):
            stray = True  # a list, but in no block
    if not blocks:
        return None if stray else []
    found = [line for line in blocks[0] if line.startswith("files:")]
    if len(blocks) > 1 or (fence and ours) or len(found) != 1:
        return None
    entries = [entry.strip() for entry in found[0].removeprefix("files:").split(",")]
    return entries if all(map(_fair, entries)) else None


def _can_hide(line: str) -> bool:
    """Whether GitHub may see a fence, a comment or a tag here where `listed` does not."""
    odd = line.startswith("```") and (line[-1].isspace() or "`" in line.lstrip("`"))
    return odd or _HIDES.match(line) is not None


def _fair(entry: str) -> bool:
    """Whether an entry is one exact path, or a folder more than one deep that ends in `/`."""
    parts = entry.removesuffix("/").split("/")
    plain = not re.search(r"[*?\[\]\\]", entry) and not {"", ".", ".."} & {*parts}
    return plain and (len(parts) > 1 or not entry.endswith("/"))
