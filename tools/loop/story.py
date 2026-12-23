"""Print what happened to one issue, from GitHub's own records.

It reads GitHub through `gh` and writes nothing. The card, work/347/card.md, says what each line
means and what must never be printed. Run it with: python3 -m tools.loop.story 335
"""

import argparse
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from tools.loop import wait
from tools.loop_guard import rules

LONGEST = timedelta(minutes=5)  # for all the reads together
YES, MISSING, NOT_READ, NOT_SHOWN = "yes", "missing", "not read", "not shown"
NO_BLAME = 'Here "missing" means that there is no record. It does not mean bad work.'
ODD_SHAPE = "GitHub's answer had an unexpected shape"
ABSENT = "HTTP 404"
STATES = {
    "APPROVED": ", GitHub state approved",
    "CHANGES_REQUESTED": ", asks for changes",
    "DISMISSED": ", since dismissed",
}
# What a reader of a text does not see as its words: an HTML comment, or a fenced block.
UNSEEN = re.compile(
    r"^ {0,3}(?:<!--.*?(?:-->[^\n]*|\Z)|(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[`~]*[ \t]*$|\Z))",
    re.MULTILINE | re.DOTALL,
)


def plain(text: str, longest: int = 120) -> str:
    """Someone else's text as part of one line: no line breaks, terminal codes or wide gaps."""
    seen = "".join(letter if letter.isprintable() else " " for letter in text)
    seen = " ".join(seen.split())
    return seen if len(seen) <= longest else f"{seen[: longest - 1]}…"


def account(user: dict | None) -> str:
    """An account's name. One that GitHub no longer knows is shown as GitHub shows it: ghost."""
    return re.sub(r"[^A-Za-z0-9_\[\]-]", "?", user["login"])[:50] if user else "ghost"


def moment(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def shown(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def early(at: datetime) -> bool:
    """True when agents used the owner's account too, so its name does not show whose act it is."""
    return at < rules.OWNER_READING_FROM


class Records:
    """Reads each record once, and remembers every read that failed."""

    def __init__(self, reader: wait.Reader):
        self.reader = reader
        self.kept: dict[str, object] = {}
        self.failed: dict[str, str] = {}

    def one(self, what: str, path: str, may_be_absent: bool = False) -> dict | None:
        return self._keep(what, path, self.reader.get, dict, may_be_absent)

    def every(self, what: str, path: str) -> list[dict]:
        return self._keep(what, path, self.reader.get_all, list)

    def repository(self) -> dict:
        # The reader puts a slash after the name it is given, and GitHub refuses a path ending in
        # one. So it is given the account's name, and the repository's as the path.
        who, _, name = self.reader.repository.partition("/")
        read = wait.Reader(who, self.reader.give_up_at, self.reader.clock).get
        return self._keep("the repository", name, read, dict)

    def _keep(self, what: str, path: str, read: Callable, kind: type, may_be_absent=False):
        if path not in self.kept:
            try:
                self.kept[path] = read(path)
                if not isinstance(self.kept[path], kind):
                    raise wait.ReadError(ODD_SHAPE)
            except wait.ReadError as error:
                absent = may_be_absent and str(error) == ABSENT
                self.kept[path] = None if absent else self.fail(what, str(error))
        found = self.kept[path]
        if isinstance(found, wait.ReadError):
            raise found
        return found

    def fail(self, what: str, why: str) -> wait.ReadError:
        self.failed[what] = why
        return wait.ReadError(why)

    def attempt(self, what: str, find: Callable, otherwise):
        """What `find` returns, or `otherwise` when a record it needs could not be read."""
        try:
            return find()
        except wait.ReadError:
            return otherwise
        except (KeyError, TypeError, ValueError, AttributeError):
            self.fail(what, ODD_SHAPE)
            return otherwise


class Story:
    """One issue's records, and what they show."""

    def __init__(self, records: Records, config: rules.Config, number: int):
        self.records = records
        self.number = number
        self.card = f"work/{number}/card.md"
        self.owners = sorted(set(config.trusted_authors) - set(config.agent_authors))
        self.issue: dict = {}
        self.web = ""
        self.lines: list[tuple[datetime, str]] = []

    # --- the records ---

    def find_issue(self) -> None:
        what = f"issue #{self.number}"
        try:
            issue = self.records.one(what, f"issues/{self.number}")
        except wait.ReadError as error:
            if str(error) == ABSENT:
                self.records.fail(what, "HTTP 404: it does not exist, or may not be read")
            raise
        if "pull_request" in issue:
            raise self.records.fail(what, "it is a pull request, not an issue")
        web, found, number = issue["html_url"].rpartition("/issues/")
        if not found or number != str(self.number):
            raise self.records.fail(what, "GitHub answered with another record")
        self.issue, self.web = issue, web

    def owner(self) -> str:
        if len(self.owners) != 1:
            count = "more than one is" if self.owners else "none is"
            what = "the one trusted account that agents do not use, in tools/loop_guard/config.toml"
            raise self.records.fail(what, f"{count} set")
        return self.owners[0]

    def branch(self) -> str:
        return self.records.repository()["default_branch"]

    def pull(self, number: int) -> dict:
        return self.records.one(f"PR #{number}", f"pulls/{number}")

    def merged(self, pull: dict) -> bool:
        return pull["merged"] and pull["base"]["ref"] == self.branch()

    def holds_card(self, pull: dict) -> bool:
        what, number = f"the files of PR #{pull['number']}", pull["number"]
        files = self.records.every(what, f"pulls/{number}/files")
        if len(files) < pull["changed_files"]:
            raise self.records.fail(what, "GitHub gave only part of the list")
        return any(file["filename"] == self.card and file["status"] != "removed" for file in files)

    def closing(self, pull: dict) -> str:
        """The words that join a pull request to this issue, or an empty string."""
        text = UNSEEN.sub("", re.sub(r"\r\n?", "\n", pull["body"] or ""))
        words = re.search(rf"^(?:Closes|Fixes|Resolves) #{self.number}\b", text, re.MULTILINE)
        return words[0] if words else ""

    def timeline(self) -> list[dict]:
        return self.records.every("the issue's timeline", f"issues/{self.number}/timeline")

    def named(self) -> dict[int, datetime]:
        """This repository's pull requests that name the issue, and when each first did."""
        found: dict[int, datetime] = {}
        for event in self.timeline():
            source = (event.get("source") or {}).get("issue") or {}
            number = source.get("number")
            if source.get("pull_request") and source["html_url"] == f"{self.web}/pull/{number}":
                at = moment(event["created_at"])
                found[number] = min(at, found.get(number, at))
        return found

    def history(self) -> list[dict]:
        path = f"commits?sha={quote(self.branch(), safe='')}&path={self.card}"
        return self.records.every("the card's history on main", path)

    def versions(self) -> list[dict]:
        """The merged pull requests that put a card on main, oldest first. Main's history is asked,
        so one that nobody linked to the issue is found too."""
        numbers = []
        for commit in reversed(self.history()):
            what = f"the pull requests of commit {commit['sha'][:7]}"
            for pull in self.records.every(what, f"commits/{commit['sha']}/pulls"):
                if pull["html_url"] == f"{self.web}/pull/{pull['number']}":
                    numbers.append(pull["number"])
        pulls = [self.pull(number) for number in dict.fromkeys(numbers)]
        pulls = [pull for pull in pulls if self.merged(pull) and self.holds_card(pull)]
        return sorted(pulls, key=lambda pull: moment(pull["merged_at"]))

    def closers(self) -> list[tuple[dict, str]]:
        """Merged pull requests whose words close the issue, each with why it does not count."""
        found = []
        for number, named_at in self.named().items():
            pull = self.pull(number)
            if self.closing(pull) and self.merged(pull):
                why = ""
                if self.holds_card(pull):
                    why = "but it holds the card"
                elif named_at >= moment(pull["merged_at"]):
                    why = "but the issue shows that only after the merge"
                found.append((pull, why))
        return sorted(found, key=lambda one: moment(one[0]["merged_at"]))

    def changes(self) -> list[dict]:
        return [pull for pull, why in self.closers() if not why]

    # --- the answers ---

    def merge(self, pull: dict) -> str:
        """One merge in words, and what its account's name does not show."""
        by, at = account(pull["merged_by"]), moment(pull["merged_at"])
        note = "" if by == self.owner() else ", which is not approval"
        if not note and early(at):
            note = f", before {shown(rules.OWNER_READING_FROM)}, when agents used that account too"
        commit = pull["merge_commit_sha"][:7]
        return f"{by} merged PR #{pull['number']} at {shown(at)} as {commit}{note}"

    def approved(self, pulls: list[dict]) -> tuple[str, dict | None]:
        """The state, and the owner's newest merge. Only a merge by the owner's account counts."""
        mine = [pull for pull in pulls if account(pull["merged_by"]) == self.owner()]
        if not mine:
            return MISSING, None
        return NOT_SHOWN if early(moment(mine[-1]["merged_at"])) else YES, mine[-1]

    def approval(self, pulls: list[dict]) -> str:
        state, newest = self.approved(pulls)
        parts = [state]
        if newest:
            link = f"{self.web}/pull/{newest['number']}"
            words = self.closing(newest)
            parts = [f"{state}, {self.merge(newest)}{words and f', says {words}'}, {link}"]
        return "; ".join(parts + [self.merge(pull) for pull in pulls if pull is not newest])

    def approval_to_build(self) -> str:
        return self.approval(self.versions())

    def card_on_main(self) -> str:
        if not self.history():
            return MISSING
        state, pull = self.approved(self.versions())
        path = f"contents/{self.card}?ref="
        now = self.records.one(
            "the card on main", path + quote(self.branch(), safe=""), may_be_absent=True
        )
        if state != YES:
            return "not approved" if now else MISSING
        what = f"the card as PR #{pull['number']} merged it"
        then = self.records.one(what, path + pull["merge_commit_sha"])
        if now is None:
            return "changed, it is no longer there"
        return "as approved" if now["sha"] == then["sha"] else "changed"

    def approval_to_merge(self) -> str:
        parts = [self.approval(self.changes())]
        for pull, why in self.closers():
            if why:
                parts.append(f"PR #{pull['number']} says {self.closing(pull)}, {why}")
        return "; ".join(parts)

    def release(self) -> str:
        """The first release that holds the newest change."""
        changes = self.changes()
        if not changes:
            return MISSING
        pull = changes[-1]
        merged_at = moment(pull["merged_at"])
        releases = [
            (moment(one["published_at"]), one)
            for one in self.records.every("the releases", "releases")
            if not one["draft"]
        ]
        for at, one in sorted(releases, key=lambda release: release[0]):
            if at >= merged_at and self.holds(one["tag_name"], pull["merge_commit_sha"]):
                return self.first_release(one, at, pull["number"])
        return MISSING

    def holds(self, tag: str, commit: str) -> bool:
        what = f"whether release {plain(tag)} holds {commit[:7]}"
        path = f"compare/{commit}...{quote(f'refs/tags/{tag}')}?per_page=1"
        status = self.records.one(what, path)["status"]
        if status not in ("ahead", "identical", "behind", "diverged"):
            raise self.records.fail(what, ODD_SHAPE)
        return status in ("ahead", "identical")

    def first_release(self, release: dict, at: datetime, number: int) -> str:
        by, tag = account(release["author"]), plain(release["tag_name"])
        note = ""
        if by == self.owner() and early(at):
            until = shown(rules.OWNER_READING_FROM)
            note = f", {NOT_SHOWN} who did: agents used that account too before {until}"
        kind = "pre-release " if release["prerelease"] else ""
        link = plain(release["html_url"], 300)
        self.tell(release["published_at"], release["author"], f"published {kind}{tag}", link)
        published = f"{by} published it at {shown(at)}{note}"
        return f"yes, {kind}{tag} holds PR #{number}, {published}, {link}"

    # --- the events ---

    def tell(self, at: str, user: dict | None, what: str, link: str, edited: str = "") -> None:
        when, who = moment(at), account(user)
        if edited and edited != at:
            what += f", edited {shown(moment(edited))}"
        if who in self.owners and early(when):
            what += ", agents used this account too then"
        self.lines.append((when, f"{shown(when)} {who} {what}, {plain(link, 300)}"))

    def tell_issue(self) -> None:
        link = f"{self.web}/issues/{self.number}"
        self.tell(self.issue["created_at"], self.issue["user"], f"opened #{self.number}", link)

    def tell_timeline(self) -> None:
        link = f"{self.web}/issues/{self.number}"
        for event in self.timeline():
            kind, source = event.get("event"), (event.get("source") or {}).get("issue")
            if kind in ("closed", "reopened"):
                self.tell(event["created_at"], event["actor"], f"{kind} #{self.number}", link)
            elif kind == "cross-referenced" and source:
                name = "PR" if source.get("pull_request") else "issue"
                place = f"{name} #{int(source['number'])}"
                if not source["html_url"].startswith(f"{self.web}/"):
                    place += " of another repository"
                what = f"named #{self.number} in {place}"
                self.tell(event["created_at"], event["actor"], what, source["html_url"])

    def tell_comments(self, path: str, where: str) -> None:
        what = f"the comments on {where}"

        def find() -> None:
            for one in self.records.every(what, path):
                words, link = f"commented on {where}", one["html_url"]
                self.tell(one["created_at"], one["user"], words, link, one["updated_at"])

        self.records.attempt(what, find, None)

    def tell_pull(self, number: int) -> None:
        pull = self.pull(number)
        if not self.closing(pull) and not self.holds_card(pull):
            return  # it only names the issue, and the timeline says so
        name, link = f"PR #{number}", f"{self.web}/pull/{number}"
        self.tell(pull["created_at"], pull["user"], f"opened {name}", link)
        if pull["merged"]:
            commit = pull["merge_commit_sha"][:7]
            into = "" if self.merged(pull) else f" into {plain(pull['base']['ref'])}"
            what = f"merged {name}{into} as {commit}"
            self.tell(pull["merged_at"], pull["merged_by"], what, link)
        elif pull["closed_at"]:
            closed = self.records.one(f"who closed {name}", f"issues/{number}")
            what = f"closed {name} without merging it"
            self.tell(pull["closed_at"], closed["closed_by"], what, link)

    def tell_reviews(self, number: int) -> None:
        head = self.pull(number)["head"]["sha"]
        for review in self.records.every(f"the reviews of PR #{number}", f"pulls/{number}/reviews"):
            if review["state"] == "PENDING":
                continue  # a draft that only its own account can see
            what = f"reviewed PR #{number}{STATES.get(review['state'], '')}"
            what += self.verdict(review, head)
            self.tell(review["submitted_at"], review["user"], what, review["html_url"])

    @staticmethod
    def verdict(review: dict, head: str) -> str:
        """What the review says and of which commit. GitHub's record of the commit comes first."""
        commit = review["commit_id"] or ""
        blocks = rules.blocks_in(review["body"] or "", "loop-review")
        block = blocks[0] if len(blocks) == 1 else {}
        said = rules.Review(moment(review["submitted_at"]), commit, review["state"], block)
        words = f", says {block['verdict']}" if said.readable else ""
        words += f", names {commit[:7]}" if commit else ", names no commit"
        words += "" if commit == head else ", an older commit"
        claimed = block.get("head-reviewed", "")
        if said.readable and not rules.same_commit(claimed, commit):
            if not rules.same_commit(claimed, claimed):
                return f"{words}, but its text names no commit"
            words += f", but its text names {claimed[:7]}"
            words += "" if rules.same_commit(claimed, head) else ", an older commit"
        return words

    def tell_all(self) -> None:
        attempt, number = self.records.attempt, self.number
        attempt("the issue", self.tell_issue, None)
        attempt("the issue's timeline", self.tell_timeline, None)
        self.tell_comments(f"issues/{number}/comments", f"#{number}")
        pulls = set(attempt("the issue's timeline", self.named, {}))
        pulls |= {pull["number"] for pull in attempt("the card's history", self.versions, [])}
        for pull in sorted(pulls):
            self.tell_pull_and_words(pull)

    def tell_pull_and_words(self, number: int) -> None:
        attempt, name, before = self.records.attempt, f"PR #{number}", len(self.lines)
        attempt(name, lambda: self.tell_pull(number), None)
        if len(self.lines) == before:
            return
        attempt(f"the reviews of {name}", lambda: self.tell_reviews(number), None)
        self.tell_comments(f"issues/{number}/comments", name)
        self.tell_comments(f"pulls/{number}/comments", f"a line of {name}")

    def told(self) -> list[str]:
        """Every line of the story."""
        attempt = self.records.attempt
        attempt("the accounts", self.owner, "")
        attempt(f"issue #{self.number}", self.find_issue, None)
        read = bool(self.issue)
        title = attempt("the issue's title", lambda: plain(self.issue["title"]), "") if read else ""
        lines = [f"#{self.number} {title or NOT_READ}"]
        for label, find in (
            ("Asked for by", lambda: MISSING),
            ("Approval to build", self.approval_to_build),
            ("Card on main now", self.card_on_main),
            ("Approval to merge", self.approval_to_merge),
            ("Release", self.release),
            ("Edits to its text", lambda: NOT_READ),
        ):
            lines.append(f"{label}: {attempt(label, find, NOT_READ) if read else NOT_READ}")
        if read:
            self.tell_all()
        if any(line.partition(": ")[2].startswith(MISSING) for line in lines[1:]):
            lines.append(NO_BLAME)
        failed = self.records.failed.items()
        lines += [f"Could not read: {what} ({why})" for what, why in failed]
        return lines + [line for _, line in sorted(self.lines, key=lambda one: one[0])]


def _number(text: str) -> int:
    if not wait.WHOLE.fullmatch(text):
        raise ValueError("not a whole number")
    return int(text)


def _repository(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", text):
        raise ValueError("not owner/name")
    return text


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.loop.story",
        description="Print what happened to one issue, from GitHub's own records.",
        epilog="Exit codes: 0 everything was read, 6 something could not be read.",
    )
    parser.add_argument("issue", type=_number, help="the issue's number")
    parser.add_argument("--repo", type=_repository, default="clerk-of-works-org/clerk-of-works")
    options = parser.parse_args(arguments)
    config_file = Path(rules.__file__).with_name("config.toml")
    config = rules.load_config(config_file.read_text(encoding="utf-8"))

    def clock() -> datetime:
        return datetime.now(UTC)

    records = Records(wait.Reader(options.repo, clock() + LONGEST, clock))
    lines = Story(records, config, options.issue).told()
    sys.stdout.write("\n".join(lines) + "\n")
    return wait.COULD_NOT_READ if records.failed else wait.FOUND


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # a title may hold what the terminal cannot show
    sys.exit(main())
