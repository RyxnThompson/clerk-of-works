"""The wait command's arguments. Run it with: python3 -m tools.loop.wait --help"""

import argparse
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from tools.loop import wait
from tools.loop_guard import rules


def _utc(text: str) -> datetime:
    when = datetime.fromisoformat(text)
    if len(text) < len("2026-12-22T09:00") or when.utcoffset():
        raise ValueError("not a full UTC time")
    return when.replace(tzinfo=UTC)


def _whole(text: str) -> int:
    if not wait.WHOLE.fullmatch(text):
        raise ValueError("not a whole number")
    return int(text)


def _review(text: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,17}", text):  # GitHub's review ids have ten digits by now
        raise ValueError("not a review's number")
    return int(text)


def _commit(text: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", text):
        raise ValueError("not a full commit id")
    return text


def _repository(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", text):
        raise ValueError("not owner/name")
    return text


def _parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--issue", type=_whole, required=True, help="where a stop is posted")
    shared.add_argument("--since", type=_utc, required=True, help="when the brief was posted, UTC")
    shared.add_argument(
        "--until", type=_utc, required=True, help="UTC, at most 8 minutes ahead; past: read once"
    )
    shared.add_argument("--repo", type=_repository, default="clerk-of-works-org/clerk-of-works")
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.loop.wait",
        description="Wait for one step of an engineer and reviewer loop.",
        epilog="Exit codes: 0 found, 3 not yet, 4 stopped, 5 unreadable, 6 could not read.",
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    ci = modes.add_parser("ci", parents=[shared], help="CI on a commit")
    review = modes.add_parser("review", parents=[shared], help="a review of a commit and round")
    head = modes.add_parser("head", parents=[shared], help="the engineer's next head")
    after = modes.add_parser("after", parents=[shared], help="what happened after `ready`")
    for mode in (ci, review, after):
        mode.add_argument("--commit", type=_commit, required=True, help="the full commit id")
    for mode in (review, after):
        mode.add_argument("--pull", type=_whole, required=True)
    after.add_argument(
        "--answered", type=_review, default=0, help="the number in `answers:`; left out if none"
    )
    for mode in (review, head):
        mode.add_argument("--round", type=_whole, required=True)
    return parser


def main(
    arguments: list[str] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    parser = _parser()
    options = parser.parse_args(arguments)
    now = clock()
    if options.until > now + wait.FURTHEST:
        parser.error("--until is more than 8 minutes ahead")
    if options.since > now:
        parser.error("--since is in the future, so it would hide a stop")
    config_file = Path(rules.__file__).with_name("config.toml")
    config = rules.load_config(config_file.read_text(encoding="utf-8"))
    reader = wait.Reader(options.repo, max(options.until, now) + wait.GRACE, clock)

    def answer() -> wait.Result:
        if options.mode == "ci":
            return wait.check_ci(reader, config, options.commit)
        if options.mode == "review":
            return wait.check_review(reader, config, options.pull, options.commit, options.round)
        return wait.check_head(reader, config, options.issue, options.round)

    def stop() -> str:
        return wait.find_stop(reader, config, options.issue, options.since)

    def after() -> wait.Result:
        over = wait.HandOver(
            options.issue, options.since, options.pull, options.commit, options.answered
        )
        return wait.check_after(reader, config, over)

    if options.mode == "after":
        result = wait.wait_after(options.until, after, clock, sleep)
    else:
        result = wait.wait(options.until, stop, answer, clock, sleep)
    print(result.line, flush=True)
    return result.code
