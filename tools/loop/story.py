"""Print what happened to one issue, from GitHub's own records.

It reads GitHub through `gh` and writes nothing. The cards say what each line means and what must
never be printed: work/347/card.md, and work/362/card.md for who decided each gate. Run it with:
python3 -m tools.loop.story 335
"""

import argparse
import base64
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, replace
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
POLICY_FILE = "tools/loop/gates.toml"
PLAN, MERGE, RELEASE = GATES = ("plan", "merge", "release")
PERSON = "person"  # the only decider there is
UPLOADS = ".github/workflows/release.yml", "pypi"  # the workflow, and the environment it waits on
LOG = 100  # the most entries the push log gives, whatever is asked
REQUEST, APPROVAL = "changes_requested", "approved"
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


EARLY = f", before {shown(rules.OWNER_READING_FROM)}, when agents used that account too"


def early(at: datetime) -> bool:
    """True when agents used the owner's account too, so its name does not show whose act it is."""
    return at < rules.OWNER_READING_FROM


def same_account(user: dict | None, name: str) -> bool:
    """True for that account. A deleted one is nobody's, and capitals do not matter."""
    return bool(user) and user["login"].lower() == name.lower()


class Records:
    """Reads each record once, and remembers every read that failed."""

    def __init__(self, reader: wait.Reader):
        self.reader = reader
        self.kept: dict[str, object] = {}
        self.failed: dict[str, str] = {}

    def one(self, what: str, path: str, may_be_absent: bool = False) -> dict | None:
        return self._keep(what, path, self.reader.get, dict, may_be_absent)

    def every(self, what: str, path: str, key: str = "") -> list[dict]:
        return self._keep(what, path, lambda path: self.reader.get_all(path, key), list)

    def page(self, what: str, path: str) -> list[dict]:
        """A list that GitHub gives in one piece, and gives again when asked for its next page."""
        return self._keep(what, path, self.reader.get, list)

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
        except (LookupError, TypeError, ValueError, AttributeError):
            self.fail(what, ODD_SHAPE)
            return otherwise


class Story:
    """One issue's records, and what they show."""

    def __init__(self, records: Records, config: rules.Config, number: int):
        self.records = records
        self.number = number
        self.card = f"work/{number}/card.md"
        self.agents = {name.lower() for name in config.agent_authors}
        self.owners = sorted(set(config.trusted_authors) - set(config.agent_authors))
        self.gates = Gates(self)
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

    def branch(self) -> str:
        return self.records.repository()["default_branch"]

    def pull(self, number: int) -> dict:
        return self.records.one(f"PR #{number}", f"pulls/{number}")

    def merged(self, pull: dict) -> bool:
        return pull["merged"] and pull["base"]["ref"] == self.branch()

    def is_open(self, pull: dict) -> bool:
        return pull["state"] == "open" and pull["base"]["ref"] == self.branch()

    def files(self, pull: dict) -> list[dict]:
        what, number = f"the files of PR #{pull['number']}", pull["number"]
        files = self.records.every(what, f"pulls/{number}/files")
        if len(files) < pull["changed_files"]:
            raise self.records.fail(what, "GitHub gave only part of the list")
        return files

    def holds_card(self, pull: dict) -> bool:
        files = self.files(pull)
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

    def named_and_open(self) -> list[dict]:
        """Open pull requests against main that name the issue, oldest first."""
        pulls = [self.pull(number) for number in self.named()]
        pulls = [pull for pull in pulls if self.is_open(pull)]
        return sorted(pulls, key=lambda pull: moment(pull["created_at"]))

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

    def plans(self) -> list[dict]:
        """Every version of the card: those merged, then those still open."""
        return self.versions() + [pull for pull in self.named_and_open() if self.holds_card(pull)]

    def open_changes(self) -> list[dict]:
        pulls = [pull for pull in self.named_and_open() if self.closing(pull)]
        return [pull for pull in pulls if not self.holds_card(pull)]

    # --- the answers ---

    def card_on_main(self) -> str:
        if not self.history():
            return MISSING
        plan = self.gates.plan()
        path = f"contents/{self.card}?ref="
        now = self.records.one(
            "the card on main", path + quote(self.branch(), safe=""), may_be_absent=True
        )
        if plan.state == NOT_READ:
            return NOT_READ
        if plan.state != YES:
            return "not approved" if now else MISSING
        what = f"the card as approved in PR #{plan.pull['number']}"
        then = self.records.one(what, path + plan.pull["head"]["sha"])
        if now is None:
            return "changed, it is no longer there"
        return "as approved" if now["sha"] == then["sha"] else "changed"

    def late_changes(self) -> str:
        """The merged pull requests that say they close the issue and do not count, and why."""
        found = [(f"PR #{pull['number']} says {self.closing(pull)}", why)
                 for pull, why in self.closers() if why]  # fmt: skip
        return "".join(f"; {says}, {why}" for says, why in found)

    def first_release(self) -> tuple[dict, dict] | None:
        """The first release that holds the newest change, and that change."""
        changes = self.changes()
        if not changes:
            return None
        pull = changes[-1]
        merged_at = moment(pull["merged_at"])
        releases = [
            (moment(one["published_at"]), one)
            for one in self.records.every("the releases", "releases")
            if not one["draft"]
        ]
        for at, one in sorted(releases, key=lambda release: release[0]):
            if at >= merged_at and self.holds(one["tag_name"], pull["merge_commit_sha"]):
                return one, pull
        return None

    def holds(self, tag: str, commit: str) -> bool:
        what = f"whether release {plain(tag)} holds {commit[:7]}"
        path = f"compare/{commit}...{quote(f'refs/tags/{tag}')}?per_page=1"
        status = self.records.one(what, path)["status"]
        if status not in ("ahead", "identical", "behind", "diverged"):
            raise self.records.fail(what, ODD_SHAPE)
        return status in ("ahead", "identical")

    def release(self) -> str:
        found = self.first_release()
        if not found:
            return MISSING
        release, number = found[0], found[1]["number"]
        by, tag, at = (
            account(release["author"]),
            plain(release["tag_name"]),
            release["published_at"],
        )
        at, note = moment(at), ""
        if by in self.owners and early(at):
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
        attempt(f"issue #{self.number}", self.find_issue, None)
        read = bool(self.issue)
        title = attempt("the issue's title", lambda: plain(self.issue["title"]), "") if read else ""
        lines = [f"#{self.number} {title or NOT_READ}"]
        gates = self.gates.told(read)
        for label, find in (
            ("Asked for by", lambda: MISSING),
            ("Approval to build", gates[PLAN]),
            ("Card on main now", self.card_on_main),
            ("Approval to merge", gates[MERGE]),
            ("Approval to release", gates[RELEASE]),
            ("Release", self.release),
            ("Edits to its text", lambda: NOT_READ),
        ):
            if isinstance(find, list):
                lines += [f"{label}: {find[0]}", *find[1:]]
            else:
                lines.append(f"{label}: {attempt(label, find, NOT_READ) if read else NOT_READ}")
        lines.insert(1, f"Gate policy: {self.gates.policy_line(read)}")
        if read:
            self.tell_all()
        if any(line.partition(": ")[2].startswith(MISSING) for line in lines[1:]):
            lines.append(NO_BLAME)
        failed = self.records.failed.items()
        lines += [f"Could not read: {what} ({why})" for what, why in failed]
        return lines + [line for _, line in sorted(self.lines, key=lambda one: one[0])]


# --- who decided each gate ---


@dataclass(frozen=True)
class Policy:
    """One version of the policy file: who the owner is, and which settings were not accepted."""

    version: str
    owner: str
    refused: list[str]  # gates with another value than a person, or none
    unknown: list[str]  # settings that there are not

    def line(self) -> str:
        names = ", ".join(plain(name, 40) for name in self.refused + self.unknown)
        note = f", not accepted, so a person decides: {names}" if names else ""
        return f"{self.version[:7]}, owner {account({'login': self.owner})}{note}"

    def of(self, gate: str) -> str:
        note = ", its setting was not accepted" if gate in self.refused else ""
        return f"{self.version[:7]}, {PERSON}{note}"


@dataclass(frozen=True)
class Gate:
    """What the records show of one gate. `said` follows the state on the gate's own line."""

    state: str
    said: str
    policy: str
    author: str = MISSING
    approver: str = ""  # only when the state is yes
    changed: str = "no"
    evidence: str = MISSING
    at: datetime = wait.EVER  # of the approval
    pull: dict | None = None

    def lines(self, plan: "Gate") -> list[str]:
        return [
            f"{self.state}{self.said}",
            f"  policy: {self.policy}",
            f"  decided by: {f'{PERSON} {self.approver}' if self.approver else self.state}",
            f"  written by: {self.author}",
            f"  plan approved by: {plan.approver or plan.state}",
            f"  version approved by: {self.approver or self.state}",
            f"  changed by a person: {self.changed}",
            f"  rests on: {self.evidence}",
        ]


UNREAD = Gate(NOT_READ, "", f"{NOT_READ}, {PERSON}", NOT_READ, "", NOT_READ, NOT_READ)


@dataclass(frozen=True)
class Verdict:
    """The owner's approval of a change, or request for changes, with what it was if dismissed."""

    kind: str  # empty when no record says
    at: datetime
    review: dict

    @property
    def dismissed(self) -> bool:
        return self.review["state"] == "DISMISSED"


class Gates:
    """Who decided the plan, the merge and the release of one story, by the gate policy."""

    def __init__(self, story: Story):
        self.story = story
        self.records = story.records

    def told(self, read: bool) -> dict[str, list[str]]:
        finds = {PLAN: self.plan, MERGE: self.merge, RELEASE: self.release}
        found = dict.fromkeys(GATES, UNREAD)
        if read:
            attempt = self.records.attempt
            found = {gate: attempt(f"the {gate} gate", finds[gate], UNREAD) for gate in GATES}
        return {gate: found[gate].lines(found[PLAN]) for gate in GATES}

    def policy_line(self, read: bool) -> str:
        unread = f"{NOT_READ}, treated as {PERSON}"
        if not read:
            return unread
        return self.records.attempt("the gate policy", lambda: self.policy().line(), unread)

    # --- the policy ---

    def policy(self) -> Policy:
        """Main's, now."""
        if policy := next(self._policies(self.story.branch(), POLICY_FILE), None):
            return policy
        raise self.records.fail("the gate policy", f"main has no {POLICY_FILE}")

    def _policies(self, ref: str, path: str, but: str = ""):
        """Each version that a line of commits held, newest first, or None where it was removed.
        `but` links to a pull request whose own commits are left out: a rebase puts several on
        main."""
        place = f"commits?sha={quote(ref, safe='')}&path={quote(path)}"
        for commit in self.records.every(f"the history of {plain(path)}", place):
            sha = commit["sha"]
            if but and but in self._pulls_of(sha):
                continue
            what = f"the gate policy at {sha[:7]}"
            file = self.records.one(what, f"contents/{quote(path)}?ref={sha}", may_be_absent=True)
            if file is None and not self._removed(sha, path):
                raise self.records.fail(what, f"{ABSENT}, and no record says it was removed")
            yield None if file is None else self._parsed(what, sha, file)

    def _removed(self, sha: str, path: str) -> bool:
        """True only when the commit says so, or its pull request when the commit's list, which
        GitHub cuts, does not name the file. A refused read is a 404 too."""
        files = self.records.one(f"commit {sha[:7]}", f"commits/{sha}").get("files") or []
        names = [(file["filename"], file.get("previous_filename")) for file in files]
        if not any(path in pair for pair in names):
            links = [link.partition(f"{self.story.web}/pull/") for link in self._pulls_of(sha)]
            pulls = [self.story.pull(int(number)) for _, ours, number in links if ours]
            files = [file for pull in pulls for file in self.story.files(pull)]
        return any(
            file.get("previous_filename") == path
            or (file["filename"] == path and file["status"] == "removed")
            for file in files
        )

    def _pulls_of(self, sha: str) -> list[str]:
        what = f"the pull requests of commit {sha[:7]}"
        return [pull["html_url"] for pull in self.records.every(what, f"commits/{sha}/pulls")]

    def _parsed(self, what: str, version: str, file: dict) -> Policy:
        try:
            if file["encoding"] != "base64":
                raise ValueError("no text")
            settings = tomllib.loads(base64.b64decode(file["content"]).decode())
        except (ValueError, RecursionError):
            raise self.records.fail(what, "it is not a TOML file") from None
        owner = settings.pop("owner", None)
        usable = isinstance(owner, str) and owner.strip() and owner.lower() not in self.story.agents
        if not usable:
            raise self.records.fail(what, "it names no owner, or one that agents use")
        gates = settings.pop("gates", None)
        gates = gates if isinstance(gates, dict) else {}
        refused = [gate for gate in GATES if gates.get(gate) != PERSON]
        unknown = [name for name in gates if name not in GATES] + list(settings)
        return Policy(version, owner, refused, unknown)

    def policy_for(self, pull: dict) -> Policy:
        """Main's policy, or for a merged change to the policy itself, the one before it."""
        now = self.policy()
        if not self.story.merged(pull):
            return now
        names = [
            (file["filename"], file.get("previous_filename")) for file in self.story.files(pull)
        ]
        names = [pair for pair in names if POLICY_FILE in pair]
        if not names:
            return now
        merge = pull["merge_commit_sha"]
        parent = self.records.one(f"commit {merge[:7]}", f"commits/{merge}")["parents"][0]["sha"]
        # Its older name comes second: a file moved there may never have been a policy.
        for path in dict.fromkeys([POLICY_FILE, *(old for _, old in names if old)]):
            held = self._policies(parent, path, but=pull["html_url"])
            if before := next(filter(None, held), None):
                return before
        if brought := next(self._policies(merge, POLICY_FILE), None):
            return brought
        raise self.records.fail("the gate policy", f"PR #{pull['number']} left none")

    # --- a change, by its reviews ---

    def verdicts(self, pull: dict, owner: str) -> list[Verdict]:
        """The owner's, oldest first. One that is not strictly before the merge decided nothing."""
        number, found = pull["number"], []
        end = moment(pull["merged_at"]) if pull["merged"] else None
        for review in self.records.every(f"the reviews of PR #{number}", f"pulls/{number}/reviews"):
            if review["state"] not in STATES or not same_account(review["user"], owner):
                continue
            at = moment(review["submitted_at"])
            if not end or at < end:
                kind = review["state"].lower()
                kind = kind if kind != "dismissed" else self._was(number, review)
                found.append(Verdict(kind, at, review))
        return sorted(found, key=lambda verdict: verdict.at)

    def _was(self, number: int, review: dict) -> str:
        """What a dismissed review was. The review no longer says, so the timeline is asked."""
        events = self.records.every(f"the timeline of PR #{number}", f"issues/{number}/timeline")
        for event in events:
            was = event.get("dismissed_review") or {}
            if was.get("review_id") == review["id"] and was["state"] in (REQUEST, APPROVAL):
                return was["state"]
        self.records.fail(f"what a dismissed review of PR #{number} was", "no record says")
        return ""

    @staticmethod
    def changed(verdicts: list[Verdict]) -> str:
        if any(not verdict.kind for verdict in verdicts):
            return NOT_READ
        requests = [verdict for verdict in verdicts if verdict.kind == REQUEST]
        if not requests:
            return "no"
        if early(requests[-1].at):
            return f"{NOT_SHOWN}, agents used that account too then"
        by = account(requests[-1].review["user"])
        return f"{YES}, {by} asked for changes at {shown(requests[-1].at)}"

    def seen(self, pull: dict, approval: Verdict) -> tuple[str, str]:
        """Whether the approval is of the final commit, and the commit it is of, if known. The
        review's own commit is not enough: the platform moves it. Its push log says what the
        branch held at the time."""
        final, named = pull["head"]["sha"], approval.review["commit_id"]
        if named and named != final:
            return MISSING, named
        if "repo" in pull["head"]:
            repo = pull["head"]["repo"]  # none: it was another repository, since deleted
            if not repo or not self.story.web.lower().endswith(f"/{repo['full_name'].lower()}"):
                return NOT_SHOWN, ""
        ref = quote(f"refs/heads/{pull['head']['ref']}", safe="")
        what = f"the push log of PR #{pull['number']}"
        log = self.records.page(what, f"activity?ref={ref}&per_page={LOG}")
        left = [(moment(one["timestamp"]), one["after"]) for one in log if one["after"].strip("0")]
        before = [entry for entry in left if entry[0] < approval.at]
        if before:
            held = max(before, key=lambda entry: entry[0])[1]  # of equals, the first is newest
            return (YES if named and held == final else MISSING), held
        if any(after == final for _, after in left):
            return MISSING, ""
        if len(log) < LOG:
            return NOT_SHOWN, ""
        if not approval.dismissed:
            self.records.fail(what, "it does not go back to the approval")
        return NOT_READ, ""

    def change(self, name: str, pull: dict) -> Gate:
        """One gate for one pull request: the owner's newest verdict decides."""
        policy, number = self.policy_for(pull), pull["number"]
        verdicts = self.verdicts(pull, policy.owner)
        gate = Gate(MISSING, f", PR #{number}{self._merge(pull)}", policy.of(name), pull=pull)
        gate = replace(gate, author=account(pull["user"]), changed=self.changed(verdicts))
        newest = verdicts[-1] if verdicts else None
        if newest is None or newest.kind == REQUEST:
            return gate
        state, version = self.seen(pull, newest) if newest.kind else (NOT_READ, "")
        another = state == MISSING and version != pull["head"]["sha"]
        if newest.kind and newest.dismissed:
            state = MISSING
        if state == NOT_READ:
            return replace(gate, state=state, said=f", PR #{number}", evidence=state)
        by, at, final = account(newest.review["user"]), shown(newest.at), pull["head"]["sha"]
        if state == MISSING:
            said = f"{gate.said}; {by} approved {version[:7] or 'an earlier version'} at {at}"
            said += ", since dismissed" if newest.dismissed else ""
            said += f"; {final[:7]} was not approved" if another else ""
            return replace(gate, said=said)
        said = f", {by} approved PR #{number} at {at}, commit {final[:7]}"
        said += "" if self.story.merged(pull) else ", not merged yet"
        if state == NOT_SHOWN:
            said += ", no push record shows which version that was"
        elif early(newest.at):
            state, said = NOT_SHOWN, said + EARLY
        link = plain(newest.review["html_url"], 300)
        return replace(gate, state=state, said=said, approver=by if state == YES else "",
                       evidence=link, at=newest.at)  # fmt: skip

    def _merge(self, pull: dict) -> str:
        if not self.story.merged(pull):
            return ", not merged yet"
        by, at = pull["merged_by"], moment(pull["merged_at"])
        own = pull["user"] and same_account(by, pull["user"]["login"])
        note = ", merged by its author" if own else ""
        commit = pull["merge_commit_sha"][:7]
        return f", {account(by)} merged it at {shown(at)} as {commit}, which is not approval{note}"

    # --- the three gates ---

    def plan(self) -> Gate:
        """The newest approved version of the card, else the newest merged, else the newest open."""
        gates = [self.change(PLAN, pull) for pull in self.story.plans()]
        approved = sorted((one for one in gates if one.state == YES), key=lambda one: one.at)
        unread = [one for one in gates if one.state == NOT_READ]
        merged = [one for one in gates if self.story.merged(one.pull)]
        return self._first(PLAN, approved or unread or merged or gates, gates)

    def merge(self) -> Gate:
        """Every merged change needs its own approval. Open ones count when none is merged."""
        pulls = self.story.changes() or self.story.open_changes()
        gates = [self.change(MERGE, pull) for pull in pulls]
        for state in (NOT_READ, MISSING, NOT_SHOWN, YES):
            if named := [one for one in gates if one.state == state]:
                break
        else:
            named = []
        gate = self._first(MERGE, named, gates)
        return replace(gate, said=gate.said + self.story.late_changes())

    def _first(self, name: str, named: list[Gate], gates: list[Gate]) -> Gate:
        """The newest of those named, and the state of each other one."""
        if not named:
            return Gate(MISSING, "", self.policy().of(name))
        gate = named[-1]
        words = self.story.closing(gate.pull)
        said = f"{gate.said}, says {words}" if words else gate.said
        for one in gates:
            said += "" if one is gate else f"; PR #{one.pull['number']}: {one.state}"
        return replace(gate, said=said)

    def release(self) -> Gate:
        """The owner approves the upload, in the run for the release's own tag and commit."""
        policy, found = self.policy(), self.story.first_release()
        gate = Gate(MISSING, "", policy.of(RELEASE))
        if not found:
            return gate
        release, name = found[0], plain(found[0]["tag_name"])
        by, at = account(release["author"]), shown(moment(release["published_at"]))
        said = f", {name}, {by} published it at {at}, which is not approval"
        commit = self._commit_of(release["tag_name"])
        yes, no = self._uploads(release["tag_name"], commit, policy.owner)
        gate = replace(gate, author=by, said=said, changed=self._refused(no))
        if not yes:
            return gate
        times = [(at, run, user) for run, user in yes for at in self._asked_at(run, commit)]
        if not times:
            self.records.fail(f"when the upload of {name} was approved", "no record says")
            return replace(gate, state=NOT_READ, said=f", {name}", evidence=NOT_READ)
        at, run, user = min(times, key=lambda one: one[0])
        state = NOT_SHOWN if early(at) else YES
        said = f", {account(user)} approved {name} at {shown(at)}, commit {commit[:7]}"
        return replace(gate, state=state, said=said + (EARLY if early(at) else ""), at=at,
                       approver=account(user) if state == YES else "",
                       evidence=plain(run["html_url"], 300))  # fmt: skip

    def _commit_of(self, tag: str) -> str:
        path = f"commits/{quote(f'refs/tags/{tag}')}"
        return self.records.one(f"the commit of release {plain(tag)}", path)["sha"]

    def _uploads(self, tag: str, commit: str, owner: str) -> tuple[list, list]:
        """The runs in which the owner approved the upload, and those in which they refused it,
        each with their account."""
        workflow, environment = UPLOADS
        runs = self.records.every(
            f"the runs of {commit[:7]}", f"actions/runs?head_sha={commit}", key="workflow_runs"
        )
        found: dict[str, list] = {"approved": [], "rejected": []}
        for run in runs:
            if (run["path"], run["head_branch"], run["head_sha"]) != (workflow, tag, commit):
                continue
            number = int(run["id"])
            what = f"the approvals of run {number}"
            for one in self.records.every(what, f"actions/runs/{number}/approvals"):
                here = any(place["name"] == environment for place in one["environments"])
                if here and one["state"] in found and same_account(one["user"], owner):
                    found[one["state"]].append((run, one["user"]))
        return found["approved"], found["rejected"]

    @staticmethod
    def _refused(refused: list) -> str:
        if not refused:
            return "no"
        # A refusal has no time. In a run made before then, it may be from before then too.
        late = [user for run, user in refused if not early(moment(run["created_at"]))]
        if not late:
            return f"{NOT_SHOWN}, agents used that account too then"
        return f"{YES}, {account(late[-1])} refused it"

    def _asked_at(self, run: dict, commit: str) -> list[datetime]:
        """When the upload was let through. The approval itself has no time, so its deployment's
        records are asked: it is queued once it is approved."""
        path = f"deployments?sha={commit}&environment={UPLOADS[1]}"
        found = []
        for one in self.records.every(f"the deployments of {commit[:7]}", path):
            number = int(one["id"])
            what = f"the statuses of deployment {number}"
            for status in self.records.every(what, f"deployments/{number}/statuses"):
                here = re.search(rf"/actions/runs/{int(run['id'])}(?:/|$)", status["log_url"] or "")
                if status["state"] == "queued" and here:
                    found.append(moment(status["created_at"]))
        return found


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
