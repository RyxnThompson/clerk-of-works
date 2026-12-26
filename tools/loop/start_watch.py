"""Tell the owner, on the issue, when a merged card needs them.

loop-watch.yml runs it every half hour, as the workflow's own account, so it does not depend on
the sessions it watches. Each thing is told once. The card says what: work/368/card.md.
"""

import argparse
import re
from datetime import UTC, datetime, timedelta

from tools.loop import ask, story, wait
from tools.loop.ask import Desk, when
from tools.loop.start import NOT_READ, ROLES, START_LINE, Card
from tools.loop_guard import rules, turn

WEEK, QUIET = timedelta(days=7), timedelta(hours=4)
NEVER, LOST = "nothing started", "no pull request"
STOPPED, TURN = "the loop stopped", "your turn"
Kind = tuple[str, str, str]  # which, what tells this one from the next of its kind, and the words


def watch(desk: Desk, options: argparse.Namespace) -> tuple[str, str]:
    if not desk.settings()[0]:
        return "nothing to tell:", "there is no switch"
    since, told, failed = desk.switch()[1], [], []
    pulls = _recent(desk)
    for issue, number in sorted(_newest_cards(desk, pulls, since, failed).items()):
        try:  # one card that cannot be read must not hide what is true of the others
            told += _look(desk, issue, number, pulls, options.post)
        except NOT_READ as error:
            failed.append(f"#{issue} ({error})")
    words = ", ".join(told)
    if failed:
        raise wait.ReadError(", ".join(failed) + (f"; told: {words}" if told else ""))
    if not told:
        return "nothing to tell:", "every card is as it should be"
    return ("told:" if options.post else "would tell:"), words


def _recent(desk: Desk) -> list[dict]:
    """The pull requests that changed in the last week, so all that were merged in it."""
    found: list[dict] = []
    start, page = datetime.now(UTC) - WEEK, 1
    while True:
        path = f"pulls?state=all&sort=updated&direction=desc&per_page={wait.PAGE}&page={page}"
        some = desk.records.page("the pull requests", path)
        found += some
        if len(some) < wait.PAGE or story.moment(some[-1]["updated_at"]) < start:
            return found
        page += 1


def _newest_cards(
    desk: Desk, pulls: list[dict], since: datetime | None, failed: list[str]
) -> dict[int, int]:
    """Each issue's newest card merged into main in the last week, and since the owner turned the
    switch on: the number of its pull request."""
    if since is None:
        return {}
    since, found = max(since, datetime.now(UTC) - WEEK), {}
    merged = [one for one in pulls if one["merged_at"] and one["base"]["ref"] == "main"]
    for pull in sorted(merged, key=lambda one: story.moment(one["merged_at"])):
        if story.moment(pull["merged_at"]) < since:
            continue
        number = pull["number"]
        try:
            files = desk.records.every(f"the files of PR #{number}", f"pulls/{number}/files")
        except wait.ReadError as error:
            failed.append(f"PR #{number} ({error})")
            continue
        for file in files:
            card = re.fullmatch(r"work/([1-9][0-9]{0,8})/card\.md", file["filename"])
            if card and file["status"] != "removed":
                found[int(card[1])] = number
    return found


def _look(desk: Desk, issue: int, number: int, pulls: list[dict], post: bool) -> list[str]:
    """What is told now of one card."""
    card = Card(desk, number, issue)
    # Wherever it stands and however it is written: one that starts nothing by mistake is told.
    starts = START_LINE.findall(card.text)
    if all(line.lower() == "by hand" for line in starts):
        return []
    thread = desk.records.one(f"issue #{issue}", f"issues/{issue}")
    comments = desk.comments(issue)
    before, holds, told = ask.notes(desk, comments), _kinds(card, comments, pulls), []
    is_open = thread["state"] == "open"
    for kind, key, words in holds:
        mark = f"{ask.NOTE}{kind} {key} -->"
        # Closing the issue ends the rest. That nothing ever started is still told, once.
        if mark in before or not (is_open or kind == NEVER):
            continue
        told.append(f"{kind} (#{issue})")
        if post:
            desk.assign(issue)
            desk.comment(issue, f"{mark}\n**{kind[0].upper()}{kind[1:]}.** {words}\n")
    over = before and not told and not (holds and is_open)
    over = over and any(map(desk.is_owner, thread["assignees"]))
    if post and over and not ask.waiting(desk, comments):
        desk.assign(issue, "DELETE")
    return told


def _kinds(card: Card, comments: list[dict], pulls: list[dict]) -> list[Kind]:
    """Everything that is so now, told before or not."""
    now, found = datetime.now(UTC), []
    records = {role: card.started(role, comments)[:1] for role in ROLES}
    missing = [role for role in ROLES if not records[role]]
    wait_for = timedelta(minutes=card.desk.settings()[1])
    if missing and now - story.moment(card.pull["merged_at"]) >= wait_for:
        found.append((NEVER, card.merge, _why(card, " and no ".join(missing))))
    if not records["engineer"]:
        return found
    record = records["engineer"][0]
    link, begun = record["html_url"], when(record)[0]
    builds = []
    for pull in filter(card.desk.by_loop, pulls):
        reports = rules.blocks_in(pull["body"] or "", "loop-report")
        builds += [pull] if any(one.get("brief") == link for one in reports) else []
    if not builds and now - begun >= QUIET:
        words = f"4 hours after {link} no pull request names it. Look at that session."
        found.append((LOST, str(record["id"]), words))
    for one in comments:
        ended = one["body"] or ""
        ended = ended.startswith((wait.STOP, f"BUILD ENDED {record['id']}:"))
        if ended and card.desk.by_loop(one) and when(one)[0] >= begun:
            words = f"{one['html_url']} says why. To start again, merge a new version of the card."
            found.append((STOPPED, str(one["id"]), words))
    ready = card.desk.config.labels["ready"]
    for pull in builds:
        labels = [label["name"] for label in pull["labels"]] if pull["state"] == "open" else []
        if ready in labels and not _is_told(card.desk, pull["number"]):
            words = f"{pull['html_url']} is ready for you to read and merge."
            found.append((TURN, f"{pull['number']} {pull['head']['sha']}", words))
    return found


def _is_told(desk: Desk, number: int) -> bool:
    """Whether the guard shows on the pull request that it is the owner's turn. It told them."""
    bodies = [
        one["body"] or ""
        for one in desk.comments(number)
        if (one["user"] or {}).get("login") == desk.config.comment_author
    ]
    lines = [body.splitlines() for body in bodies if body.startswith(rules.MARKER)]
    return any(line.startswith(turn.HIS) for body in lines for line in body)


def _why(card: Card, missing: str) -> str:
    """Why a card did not start, in this file's words and no one else's."""
    try:
        reasons = card.reasons()
        reasons += card.reasons_to_wait() if reasons != ["not only a card"] else []
        models = card.models[0] if card.pull["merged"] and card.block else {}
    except NOT_READ:
        reasons, models = ["GitHub's records of it could not all be read"], {}
    why = "; ".join(reasons) or "no rule stands in the way, so no session came"
    names = " and ".join(f"{role} {name}" for role, name in models.items())
    names = f" The models are {names}. Is each one's saved task set to the same?" if names else ""
    if "another build is open" in why:
        names += " Close that build's pull request first."
    return (
        f"PR #{card.pull['number']} was merged as {card.merge}, and has no {missing} record. "
        f"Why: {why}.{names} `tools/loop/launchers.md` says how to start one by hand."
    )
