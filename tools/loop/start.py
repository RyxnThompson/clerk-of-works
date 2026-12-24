"""Ask the owner of a loop something on GitHub, and read their answer.

It reads and writes GitHub through `gh`, and writes only with `--post`. Starting a merged card's
build comes next, in this same command. The card says what each answer means, and what must never
happen: work/368/card.md. Run it with: python3 -m tools.loop.start ask --help
"""

import argparse
import re
import sys

from tools.loop import ask, story, wait

EXITS = {"asked:": 0, "answer:": 0, "would ask:": 3, "no answer yet:": 3}
EXITS |= dict.fromkeys(("stop:", "already asking:", "no longer asked:"), 4)
EXITS |= {"could not read:": wait.COULD_NOT_READ}
ODD = (LookupError, TypeError, ValueError, AttributeError, RecursionError)


def _number(text: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,17}", text):
        raise ValueError("not a number of GitHub's")
    return int(text)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.loop.start",
        description="Ask the owner of a loop, on GitHub.",
        epilog="Exit codes: 0 yes, 3 not yet or not posted, 4 no, 6 could not read.",
    )
    parser.add_argument("--repo", default="clerk-of-works-org/clerk-of-works")
    forms, made = parser.add_subparsers(required=True), {}
    for name, run, number, about in (
        ("ask", ask.ask, "number", "ask the owner on this pull request, or issue if none"),
        ("answer", ask.answer, "comment", "the owner's answer to this question"),
    ):
        made[name] = forms.add_parser(name, help=about, description=about)
        made[name].set_defaults(run=run)
        made[name].add_argument(number, type=_number)
        made[name].add_argument("--post", action="store_true", help="write to GitHub")
    for name in ("--question", "--advice", "--if-no-answer"):
        made["ask"].add_argument(name, required=True)
    made["ask"].add_argument("--option", action="append", required=True, help="two to four times")
    return parser


def main(arguments: list[str] | None = None) -> int:
    parser = _parser()
    options = parser.parse_args(arguments)
    if not 2 <= len(getattr(options, "option", "ab")) <= 4:
        parser.error("give two to four options")
    desk = ask.Desk(options.repo)
    try:
        word, text = options.run(desk, options)
    except (wait.ReadError, *ODD) as error:
        kept = "; ".join(f"{what} ({why})" for what, why in desk.records.failed.items())
        ours = str(error) if isinstance(error, wait.ReadError) else story.ODD_SHAPE
        word, text = "could not read:", kept or ours
    sys.stdout.write(f"{word} {text}\n")
    return EXITS[word]


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
