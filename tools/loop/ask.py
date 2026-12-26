"""Ask the owner something on GitHub, and read their answer.

One question at a time waits on a thread, and an answer belongs to one question. The forms are in
start.py, which shares the Desk, and the card says what each answer means: work/368/card.md.
"""

import argparse
import base64
import hashlib
import json
import re
import subprocess
import tomllib
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from urllib.parse import quote

from tools.loop import story, wait
from tools.loop_guard import roles, rules

SETTINGS = "tools/loop/start.toml"
LETTERS = "abcd"
NOTE = "<!-- loop-watch "  # what every note by the workflow starts with


class Desk:
    """What every form of the command needs: GitHub, the guard's settings, and who is who."""

    def __init__(self, repository: str):
        now = datetime.now(UTC)
        self.reader = wait.Reader(repository, now + story.LONGEST, lambda: datetime.now(UTC))
        self.records = story.Records(self.reader)
        file = Path(rules.__file__).with_name("config.toml")
        self.config = rules.load_config(file.read_text(encoding="utf-8"))

    def call(self, path: str, method: str = "", data: dict | None = None) -> dict:
        """The two forms of `gh` that the reader has not: the account, and a write."""
        path = f"repos/{self.reader.repository}/issues/{path}" if method else path
        words = ["--method", method, path, "--input", "-"] if method else [path]
        body = json.dumps(data).encode()
        try:
            done = subprocess.run(
                ["gh", "api", *words], input=body, capture_output=True, timeout=wait.CALL
            )
            answer = json.loads(done.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise wait.ReadError(f"gh failed: {path}") from None
        if done.returncode or not isinstance(answer, dict):
            raise wait.ReadError(f"gh failed: {path}")
        return answer

    @cached_property
    def owner(self) -> str:
        return story.Story(self.records, self.config, 0).gates.policy().owner

    def is_owner(self, user: dict | None) -> bool:
        return story.same_account(user, self.owner)

    def by_loop(self, item: dict) -> bool:
        return (item["user"] or {}).get("login") in self.config.agent_authors

    def is_loop(self) -> bool:
        return self.call("user")["login"] in self.config.agent_authors

    def comments(self, number: int) -> list[dict]:
        """The thread's, oldest first."""
        path = f"issues/{number}/comments"
        return sorted(self.records.every(f"the comments on #{number}", path), key=when)

    def comment(self, number: int, body: str) -> dict:
        made = self.call(f"{number}/comments", "POST", {"body": body})
        return {"id": int(made["id"]), "html_url": str(made["html_url"])}

    def assign(self, number: int, method: str = "POST") -> None:
        """Assign the owner, or take them off with DELETE."""
        made = self.call(f"{number}/assignees", method, {"assignees": [self.owner]})
        # GitHub answers as if all were well when it will not assign someone.
        named = made.get("assignees")
        if method == "POST" and named is not None and not any(map(self.is_owner, named)):
            raise wait.ReadError(f"{self.owner} could not be assigned to #{number}")

    def text(self, path: str, ref: str) -> tuple[str, str]:
        """A file's id and its text."""
        file = self.records.one(f"{path} at {ref[:7]}", f"contents/{quote(path)}?ref={ref}")
        if file["encoding"] != "base64":
            raise self.records.fail(path, "GitHub gave no text")
        return file["sha"], base64.b64decode(file["content"]).decode()

    def roles_in(self, merge: str) -> roles.Settings | None:
        """The models chosen in the tree of this commit of main, or None from before the file."""
        return roles.load(self.text(roles.FILE, merge)[1]) if self._had_roles(merge) else None

    def roles_as_of(self, moment: str) -> roles.Settings:
        """Main's as it was then, or as it is now if the file came later."""
        commit = self._had_roles("main", moment) or self._had_roles("main")
        if not commit:
            raise roles.Unusable("there is no file")
        return roles.load(self.text(roles.FILE, commit)[1])

    def _had_roles(self, ref: str, until: str = "") -> str:
        """The newest commit up to there that changed the file, or nothing if none ever did. A
        failed read raises, so it never looks like a file that is not there."""
        path = f"commits?sha={ref}&path={quote(roles.FILE)}"
        path += f"&until={quote(until)}" if until else ""
        found = self.records.page(roles.FILE, f"{path}&per_page=1")
        return found[0]["sha"] if found else ""

    def settings(self) -> tuple[int, int]:
        """The switch issue's number, and the minutes until the owner is told."""
        found = tomllib.loads(self.text(SETTINGS, "main")[1])
        switch, minutes = found["switch"], found["minutes"]
        if type(switch) is not int or type(minutes) is not int or switch < 0 or minutes < 1:
            raise self.records.fail(SETTINGS, "switch and minutes must be whole numbers")
        return switch, minutes

    def switch(self) -> tuple[bool, datetime | None]:
        """Whether starts are on, and when the owner last turned them on."""
        number = self.settings()[0]
        if not number:
            return False, None
        issue = self.records.one("the switch", f"issues/{number}")
        events = self.records.every("the switch's timeline", f"issues/{number}/timeline")
        opened = [(issue["created_at"], issue["user"])]
        opened += [(one["created_at"], one["actor"]) for one in events
                   if one.get("event") == "reopened"]  # fmt: skip
        opened.sort(key=lambda one: story.moment(one[0]))
        his = [story.moment(at) for at, user in opened if self.is_owner(user)]
        on = issue["state"] == "open" and self.is_owner(opened[-1][1])
        return on and "pull_request" not in issue, max(his, default=None)


def when(comment: dict) -> tuple[datetime, int]:
    return story.moment(comment["created_at"]), comment["id"]


def edited(comment: dict) -> bool:
    return comment["updated_at"] != comment["created_at"]


def question_in(desk: Desk, comment: dict) -> rules.Fields:
    """The comment's `loop-question` block, or nothing when it is no question of the loop's."""
    blocks = rules.blocks_in(comment["body"] or "", "loop-question")
    return blocks[0] if desk.by_loop(comment) and len(blocks) == 1 else {}


def notes(desk: Desk, comments: list[dict]) -> list[str]:
    """The first line of each note that the workflow left on this thread, and nobody edited."""
    return [one["body"].splitlines()[0] for one in comments
            if (one["user"] or {}).get("login") == desk.config.comment_author
            and (one["body"] or "").startswith(NOTE) and not edited(one)]  # fmt: skip


def next_question(desk: Desk, comments: list[dict], question: dict) -> dict | None:
    later = [one for one in comments if when(one) > when(question)]
    return next((one for one in later if question_in(desk, one)), None)


def answer_to(desk: Desk, comments: list[dict], question: dict) -> str:
    """The letter of the owner's newest answer, or nothing. Anyone who can write here can edit a
    comment, so an edited one is not theirs. Nor does the answer before it count again: it may
    have been the one that replaced it."""
    end, letter = next_question(desk, comments, question), ""
    for one in comments:
        inside = when(one) > when(question) and not (end and when(one) >= when(end))
        if not inside or not desk.is_owner(one["user"]):
            continue
        first = (one["body"] or "").partition("\n")[0].strip().lower()
        found = re.fullmatch(r"answer: ([a-z])", first)
        offered = found and found[1] in question_in(desk, question).get("options", "").split(", ")
        if edited(one) or first.startswith("answer:"):
            letter = found[1] if offered and not edited(one) else ""
    return letter


def waiting(desk: Desk, comments: list[dict]) -> dict | None:
    """The loop's newest question on the thread, if it still has no answer."""
    asked = [one for one in comments if question_in(desk, one)][-1:]
    return next((one for one in asked if not edited(one)
                 and not answer_to(desk, comments, one)), None)  # fmt: skip


def ask(desk: Desk, options: argparse.Namespace) -> tuple[str, str]:
    number = options.number
    if not desk.is_loop():
        return "stop:", "not the loop's account"
    if desk.records.one(f"#{number}", f"issues/{number}")["state"] != "open":
        return "no longer asked:", f"#{number} is closed"
    body, words = _body(desk.owner, options)
    comments = desk.comments(number)
    waits = waiting(desk, comments)
    same = [one for one in comments if not edited(one)
            and question_in(desk, one).get("words") == words]  # fmt: skip
    if same and answer_to(desk, comments, same[-1]):
        return "asked:", f"{same[-1]['html_url']} is answered"
    if waits and waits not in same:
        return "already asking:", waits["html_url"]
    if not options.post:
        return "would ask:", f"on #{number}"
    link = (waits or desk.comment(number, body))["html_url"]
    try:
        desk.assign(number)
    except wait.ReadError as error:
        raise wait.ReadError(f"{link} is asked, but the owner is not assigned: {error}") from None
    return "asked:", link


def _body(owner: str, options: argparse.Namespace) -> tuple[str, str]:
    """The question's text, and what tells it from another."""
    given = [options.question, options.advice, options.if_no_answer, *options.option]
    # On one line each, so that none can open a block or a comment of its own.
    asked, advice, unanswered, *choices = (" ".join(text.split()) for text in given)
    if not all((asked, advice, unanswered, *choices)):
        raise wait.ReadError("a part of the question is empty")
    words = hashlib.sha256("\n".join((asked, advice, unanswered, *choices)).encode()).hexdigest()
    letters = LETTERS[: len(choices)]
    return "\n".join((
        f"**A question for {owner}:** {asked}", "",
        *(f"- `Answer: {letter}` for: {choice}"
          for letter, choice in zip(letters, choices, strict=True)), "",
        f"**The agent's advice:** {advice}", "",
        f"**Without an answer:** {unanswered}", "",
        "Comment one of those lines as your first line. To change it, post another: an edited one "
        "does not count. An answer cannot change the card.",
        "", "```loop-question", f"options: {', '.join(letters)}", f"words: {words}", "```", "",
    )), words  # fmt: skip


def answer(desk: Desk, options: argparse.Namespace) -> tuple[str, str]:
    question = desk.records.one("the question", f"issues/comments/{options.comment}")
    number = rules.comment_from_api(question).issue
    if not desk.by_loop(question) or not (edited(question) or question_in(desk, question)):
        raise wait.ReadError("that comment is no question of the loop's")
    comments = desk.comments(number)
    if desk.records.one(f"#{number}", f"issues/{number}")["state"] != "open":
        said = "no longer asked:", f"#{number} is closed"
    elif edited(question):
        said = "no longer asked:", "the question was edited, so ask it again"
    elif letter := answer_to(desk, comments, question):
        said = "answer:", letter
    elif next_question(desk, comments, question):
        # Two sessions asked at the same moment. No answer can reach the first any more.
        said = "no longer asked:", "another question came after it, so ask it again"
    else:
        return "no answer yet:", question["html_url"]
    other = waiting(desk, comments)
    # While the workflow's note stands there, or another question waits, it is still their turn.
    if options.post and not notes(desk, comments) and (not other or other["id"] == question["id"]):
        desk.assign(number, "DELETE")
    return said
