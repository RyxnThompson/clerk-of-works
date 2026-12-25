"""Run the loop guard, from the repository root: python3 -m tools.loop_guard.cli --pull 264

When main moves, every open pull request needs a run. `--open` prints their numbers.
LOOP_TURN in the environment is the switch for showing whose turn it is: `on`, or `stuck` to also
tell the owner of a loop that went quiet. Unset, nothing of that is shown.
"""

import argparse
import json
import os
import sys
import urllib.error
from pathlib import Path

from tools.loop_guard import guard, rules
from tools.loop_guard.history import Unreadable


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Label a pull request's fix loop.")
    parser.add_argument("--pull", type=int, default=os.environ.get("PR_NUMBER"))
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--dry-run", action="store_true", help="read only; write nothing")
    parser.add_argument(
        "--open",
        action="store_true",
        help="only print the open pull requests into the default branch, as a JSON list",
    )
    options = parser.parse_args(arguments)
    if not (options.pull or options.open) or not options.repository:
        parser.error("give --pull and --repository, or set PR_NUMBER and GITHUB_REPOSITORY")
    shown = os.environ.get("LOOP_TURN", "")
    if shown not in ("", guard.ON, guard.STUCK):
        parser.error("LOOP_TURN must be on, stuck or unset")
    config_file = Path(__file__).with_name("config.toml")
    config = rules.load_config(config_file.read_text(encoding="utf-8"))
    github = guard.GitHub(options.repository, os.environ.get("GITHUB_TOKEN", ""))
    try:
        if options.open:
            print(json.dumps(github.open_pulls()))
            return 0
        print(guard.run(github, options.pull, config, options.dry_run, shown))
    except (urllib.error.URLError, Unreadable) as error:  # HTTPError is a URLError too
        print(
            f"loop guard could not finish: {error}. Labels and comments on this pull request may "
            "be out of date. A pull request from a fork has a read-only token.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
