"""Judge one commit of a pull request from main's checkout, and post one check as our own app.

python3 -m tools.main_check.cli --settings tools/main_check/config.toml --checkout . \
    --main <full id> --commit <full id> [--earlier]

The first line printed is the answer, and the title of the check. See README.md.
"""

import argparse
import os
import sys
from pathlib import Path

from tools.main_check.change import Change
from tools.main_check.github import COMMIT, GitHub
from tools.main_check.rule import CONCLUSIONS, COULD_NOT, EXITS, Answer, Rule, reason
from tools.main_check.settings import Trouble, load


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report the deciding check on one commit.")
    parser.add_argument(
        "--settings", type=Path, required=True, help="main's copy, never a change's"
    )
    parser.add_argument("--checkout", type=Path, required=True, help="its git holds both commits")
    parser.add_argument("--main", required=True, help="the commit of main this run started from")
    parser.add_argument("--commit", required=True, help="the commit to judge")
    parser.add_argument("--earlier", action="store_true", help="look again, after a review")
    try:
        answer = judge(parser.parse_args(arguments))
    # Whatever goes wrong, it is no pass, and it is said in the first line.
    except Exception as error:
        answer = Answer(COULD_NOT, reason(error))
    print(answer.title, *answer.more, sep="\n")
    return EXITS[answer.kind]


def judge(options: argparse.Namespace) -> Answer:
    """The answer, once it has been posted if one was due. What cannot be posted is a Trouble."""
    if not (COMMIT.fullmatch(options.main) and COMMIT.fullmatch(options.commit)):
        raise Trouble("--main and --commit must be full commit ids")
    settings = load(options.settings)
    github = GitHub(os.environ)
    change = Change(options.checkout, options.main, options.commit)
    rule = Rule(settings, github, change, os.environ, options.earlier)
    try:
        answer = rule.answer()
    except Exception as error:
        if not rule.due:
            raise
        # An older pass on this commit must not stand, so this is posted too.
        answer = Answer(COULD_NOT, reason(error))
    if rule.due:
        output = {"title": answer.title, "summary": "\n".join(answer.more) or answer.title}
        github.post(
            {
                "name": settings.check,
                "head_sha": options.commit,
                "status": "completed",
                "conclusion": CONCLUSIONS[answer.kind],
                "external_id": rule.record,
                "output": output,
            }
        )
    return answer


if __name__ == "__main__":
    sys.exit(main())
