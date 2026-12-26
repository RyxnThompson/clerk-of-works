"""Whether a merged card starts its build, and whether a running one may go on.

It reads and writes GitHub through `gh`, and writes only with `--post`. The card says what each
answer means and what must never happen: work/368/card.md. Run it with:
python3 -m tools.loop.start card 392 --role engineer --model <maker>/<model>
"""

import argparse
import hashlib
import re
import sys
from datetime import UTC, datetime
from functools import cached_property

from tools.loop import ask, story, wait
from tools.loop.ask import Desk
from tools.loop_guard import roles, rules
from tools.loop_guard.history import History, Unreadable

EXITS = dict.fromkeys(
    ("start:", "go on:", "told:", "nothing to tell:", "asked:", "answer:", "yes:"), 0
)
EXITS |= dict.fromkeys(("would start:", "would tell:", "would ask:", "no answer yet:"), 3)
EXITS |= dict.fromkeys(("no start:", "stop:", "already asking:", "no longer asked:", "no:"), 4)
EXITS |= {"could not read:": wait.COULD_NOT_READ}
ROLES = roles.BUILD
BY_SETTINGS = "settings"  # what a card says in place of a model
FIELDS = ("engineer", "reviewer", "size", "first-line", "files")
ALREADY = "already started"
# A line that says how the build starts, in a list, a quote or bold too, and what it says.
START_LINE = re.compile(
    r"(?mi)^[^\w\n]{0,8}start[^\w\n]{0,3}:[^\w\n]*(.*?)[^\w\n]*$",
)
ODD = (LookupError, TypeError, ValueError, AttributeError, RecursionError)
NOT_READ = (wait.ReadError, Unreadable, *ODD)


def start_and_merge(text: str) -> tuple[bool, bool]:
    """Whether what a reader sees above the engineer's part says to start when merged, once, and
    whether its `Merge:` is Ryan's."""
    seen = story.UNSEEN.sub("", re.sub(r"\r\n?", "\n", text))
    seen = re.sub(r"<!--.*?(?:-->|\Z)", "", seen, flags=re.DOTALL)  # one that starts mid-line
    above, heading, _ = f"\n{seen}\n".partition("\n## For the engineer\n")
    # What GitHub may hide in other ways: a tag's own block, and a link's definition.
    odd = re.search(r"(?mi)^[ \t]*(?:<[?!/a-z]|\[[^\]\n]+\]:)|<details", above)
    starts = [line[0] for line in START_LINE.finditer(above)]
    merges = re.findall(r"(?mi)^[ \t]*merge:.*$", above)
    start = bool(heading) and not odd and starts == ["Start: when merged"]
    return start, merges == ["Merge: Ryan"]


def build_block(text: str, issue: int) -> rules.Fields:
    """The card's one `loop-build` block, or nothing when it is not complete."""
    blocks = rules.blocks_in(text, "loop-build")
    block = blocks[0] if len(blocks) == 1 else {}
    whole = set(block) == set(FIELDS) and all(block.values())
    if not whole or not re.fullmatch(r"warn [0-9]+, block [0-9]+", block["size"]):
        return {}
    named = re.search(rf"(?<![\w/])#{issue}(?![0-9])", block["first-line"])
    models = all(block[role] == BY_SETTINGS or rules.model_of(block[role]) for role in ROLES)
    return block if named and models else {}


class Card:
    """One card's pull request: what it says, and every reason not to build it."""

    def __init__(self, desk: Desk, number: int, issue: int = 0):
        self.desk, self.records = desk, desk.records
        self.pull = self.records.one(f"PR #{number}", f"pulls/{number}")
        first = re.match(r"Refs #([1-9][0-9]{0,8}) ", self.pull["body"] or "")
        self.issue = issue or (int(first[1]) if first else 0)
        self.story = story.Story(self.records, desk.config, self.issue)
        self.head, self.merge = self.pull["head"]["sha"], self.pull["merge_commit_sha"]
        self.history = History(self._get)

    def _get(self, path: str) -> dict:
        try:
            return self.records.one(path, path)
        except wait.ReadError as error:
            raise Unreadable(f"{path}: {error}") from None

    # --- what it holds ---

    def is_card(self, pull: dict) -> bool:
        """Whether a pull request holds this issue's card, its tests and nothing else."""
        first = (pull["body"] or "").splitlines()[:1]
        if first != [f"Refs #{self.issue} (the card; nothing is built)"]:
            return False
        files = self.story.files(pull)
        names = {file[key] for file in files for key in ("filename", "previous_filename")
                 if file.get(key)}  # fmt: skip
        return self.story.holds_card(pull) and all(map(self._is_ours, names))

    def _is_ours(self, path: str) -> bool:
        return path.startswith(f"work/{self.issue}/") or path == f"tests/test_card_{self.issue}.py"

    def files(self, commit: str) -> dict[str, tuple[str, str]]:
        """The card's files at a commit, each with its mode and its content's id."""
        found = self.history._files(commit)  # not written twice, and its file is not ours to change
        return {path: found[path] for path in sorted(found) if self._is_ours(path)}

    @cached_property
    def fingerprint(self) -> str:
        lines = [f"{mode} {blob} {path}\n" for path, (mode, blob) in self.files(self.merge).items()]
        return hashlib.sha256("".join(lines).encode()).hexdigest()

    @cached_property
    def text(self) -> str:
        blob, text = self.desk.text(self.story.card, self.merge)
        if self.files(self.merge)[self.story.card][1] != blob:
            raise self.records.fail("the card", "its text is not the merged file's")
        return text

    @cached_property
    def block(self) -> rules.Fields:
        return build_block(self.text, self.issue)

    @cached_property
    def models(self) -> tuple[roles.Pair, list[str]]:
        """The two that build and review it, and why they may not. The settings are those of the
        merge itself, so that both roles, and `still`, read the same."""
        named = {role: self.block[role] for role in ROLES}
        try:
            settings = self.desk.roles_in(self.merge)
            if settings is None and BY_SETTINGS in named.values():
                raise roles.Unusable("there is no file")
        except roles.Unusable as why:
            return {}, [str(why)]
        if settings is None:  # a card from before the settings
            return named, [roles.SAME_MODEL] if roles.is_one_model(named) else []
        pair = settings.pair("engineer")
        others = [role for role, name in named.items() if name != BY_SETTINGS
                  and rules.model_of(name) != rules.model_of(pair[role])]  # fmt: skip
        reasons = ["not the settings' model"] if others else []
        return pair, reasons + settings.too_close("engineer")

    # --- the reasons not to build it ---

    def reasons(self, running: bool = False) -> list[str]:
        """Those that hold for a start and, but for its tests on main, for a build under way."""
        if not self.issue or not self.is_card(self.pull):
            return ["not only a card"]
        self.story.find_issue()
        merged = self.story.merged(self.pull)
        his = merged and self.desk.is_owner(self.pull["merged_by"])
        found = {
            "the issue is not open": self.story.issue["state"] != "open",
            "not merged by the owner": not his,
            "not approved": not self.approved(),
        }
        if merged:
            block = self.block
            found |= {
                "the loop asked for changes": self.loop_said_no(),
                "changed since the approval": self.changed(running),
                "the card does not say start": not start_and_merge(self.text)[0],
                "the card is incomplete": not block,
            }
            found |= dict.fromkeys(self.models[1] if block else (), True)
        return [reason for reason, holds in found.items() if holds]

    def _reviews(self) -> list[dict]:
        number = self.pull["number"]
        return self.records.every(f"the reviews of PR #{number}", f"pulls/{number}/reviews")

    def approved(self) -> bool:
        """Whether the owner's last word, before the merge or since, is a yes to that version."""
        gate = self.story.gates.change(story.PLAN, self.pull)
        if gate.state == story.NOT_READ:
            raise wait.ReadError("the approval")
        end = story.moment(self.pull["merged_at"]) if self.pull["merged"] else datetime.now(UTC)
        late = any(self.desk.is_owner(one["user"]) and story.moment(one["submitted_at"]) >= end
                   for one in self._reviews() if one["state"] in story.STATES)  # fmt: skip
        return gate.state == story.YES and not late

    def loop_said_no(self) -> bool:
        """Whether the loop's newest review at the merge, or any since, asks for changes."""
        entries = [rules.review_from_api(one) for one in self._reviews()
                   if one["state"] != "PENDING"]  # fmt: skip
        entries += map(rules.comment_from_api, self.desk.comments(self.pull["number"]))
        end, agents = story.moment(self.pull["merged_at"]), self.desk.config.agent_authors
        # Apart, or a review from after the merge would stand in for an unreadable one before it.
        before = rules.counted_reviews([one for one in entries if one.at <= end], agents)
        since = rules.counted_reviews([one for one in entries if one.at > end], agents)
        standing = before[-1:] + since
        if any(review.asks_for_changes for review in standing):
            return True
        if not all(review.readable for review in standing):
            raise self.records.fail("the loop's newest review", "its block is not readable")
        return False

    def changed(self, running: bool) -> bool:
        """Whether the card's files differ between the approval, the merge and main now. A build
        under way goes on when only its tests were mended on main."""
        merged, main = self.files(self.merge), self.files(self.history.newest())
        if self.files(self.head) != merged:
            return True
        paths = [path for path in merged.keys() | main.keys()
                 if not running or path.startswith("work/")]  # fmt: skip
        return any(merged.get(path) != main.get(path) for path in paths)

    def reasons_to_wait(self) -> list[str]:
        """What stops a start, whoever makes it, and not a build under way."""
        found = [] if self.desk.switch()[0] else ["switched off"]
        link = self.pull["merged"] and self.other_build()
        return found + ([f"another build is open ({link})"] if link else [])

    def other_build(self) -> str:
        ours = self.started("engineer", self.desk.comments(self.issue))[:1]
        for pull in self.records.every("the open pull requests", "pulls?state=open"):
            body = pull["body"] or ""
            reports = rules.blocks_in(body, "loop-report")
            first = "".join(body.splitlines()[:1])
            named = re.search(rf"#{self.issue}(?![0-9])", first)
            named = named or any(one.get("issue") == str(self.issue) for one in reports)
            if not named or not self.desk.by_loop(pull):
                continue
            if [one.get("brief") for one in reports] == [one["html_url"] for one in ours] != []:
                continue
            if not self.is_card(self.story.pull(pull["number"])):
                return pull["html_url"]
        return ""

    # --- the records of its starts ---

    def started(self, role: str, comments: list[dict]) -> list[dict]:
        """The loop's records of a start of this version in this role, the first one first."""
        found = []
        for one in comments:
            block = record_in(one) if self.desk.by_loop(one) else {}
            same = self.merge == block.get("merge") or self.fingerprint == block.get("fingerprint")
            if same and block.get("role") == role:
                found.append(one)
        return sorted(found, key=lambda one: one["id"])

    def fields(self, role: str) -> rules.Fields:
        card = {"role": role, "issue": str(self.issue), "card": str(self.pull["number"])}
        card |= {"approved": self.head, "merge": self.merge, "fingerprint": self.fingerprint}
        card |= {key: self.block[key] for key in FIELDS} | self.models[0]
        return card | {"merged-by": "Ryan"}

    def record(self, role: str) -> str:
        """The brief for one role. Nothing in it comes from a title, a body or a comment."""
        note = "" if start_and_merge(self.text)[1] else " Its `Merge:` line is treated as `Ryan`."
        if roles.is_one_model(self.models[0]):
            note += f" Here {roles.ONE_MODEL}, as the settings allow."
        lines = [f"{key}: {value}" for key, value in self.fields(role).items()]
        return "\n".join((
            f"**Brief `brief-{self.issue}-{role}-start-{self.merge[:12]}`**", "",
            f"{role.upper()}: issue #{self.issue}, the build", "",
            f"Your standing instructions are `tools/loop/{role}.md` on `main`. The card is the "
            f"rest of the brief: `git show {self.merge}:{self.story.card}`. The models, size, "
            f"first line and files come from the block below only.{note}",
            "", "```loop-start", *lines, "```", "",
        ))  # fmt: skip


def record_in(comment: dict) -> rules.Fields:
    """The comment's one `loop-start` block, or nothing when it is not a brief that holds one."""
    entry = rules.comment_from_api(comment)
    blocks = rules.blocks_in(entry.body, "loop-start") if rules.is_brief(entry) else []
    return blocks[0] if len(blocks) == 1 else {}


def start(desk: Desk, options: argparse.Namespace) -> tuple[str, str]:
    """`card`: start this role's part of the build, once, or say every reason not to."""
    card, role = Card(desk, options.pull), options.role
    found = card.reasons()
    if found != ["not only a card"]:
        if not desk.is_loop():
            found.append("not the loop's account")
        found += card.reasons_to_wait()
        if card.pull["merged"]:  # if not, there is no version to have started
            models = card.models[0] if card.block else {}
            if models and rules.model_of(options.model) != rules.model_of(models[role]):
                found.append("not the card's model")
            if earlier := card.started(role, desk.comments(card.issue)):
                found.append(f"{ALREADY} ({earlier[0]['html_url']})")
    if found:
        return "no start:", "; ".join(found)
    if not options.post:
        return "would start:", f"the {role} of issue #{card.issue}, from {card.merge}"
    made = desk.comment(card.issue, card.record(role))
    try:
        # Read again, not from what is kept: another run may have posted at the same moment.
        first = card.started(role, desk.reader.get_all(f"issues/{card.issue}/comments"))[0]
    except NOT_READ:
        return "could not read:", f"{made['html_url']} is posted, but not whether it came first"
    if first["id"] != made["id"]:
        return "no start:", f"{ALREADY} ({first['html_url']})"
    return "start:", made["html_url"]


def still(desk: Desk, options: argparse.Namespace) -> tuple[str, str]:
    """Whether the build or review that this record started may go on."""
    one = desk.records.one("the record", f"issues/comments/{options.comment}")
    block = record_in(one) if desk.by_loop(one) else {}
    if not block.get("card", "").isdecimal() or block.get("role") not in ROLES:
        return "stop:", "it is not a start record of the loop's"
    card, role = Card(desk, int(block["card"])), block["role"]
    found = card.reasons(running=True)
    if found != ["not only a card"] and card.pull["merged"] and card.block and card.models[0]:
        if block != card.fields(role) or rules.comment_from_api(one).issue != card.issue:
            found.append("the record is not what the card says")
        thread = desk.comments(card.issue)
        for later in filter(desk.by_loop, thread):
            other = record_in(later)
            if (
                later["id"] > one["id"]
                and other.get("fingerprint", block.get("fingerprint")) != block["fingerprint"]
            ):
                found.append(f"changed since the approval (a newer start: {later['html_url']})")
        first = card.started(role, thread)[:1]
        if first and first[0]["id"] != one["id"]:
            found.append(f"{ALREADY} ({first[0]['html_url']})")
    if ask.edited(one) and found != ["not only a card"]:
        found.append("the record was edited")
    return ("stop:", "; ".join(found)) if found else ("go on:", one["html_url"])


def github_number(text: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,17}", text):
        raise ValueError("not a number of GitHub's")
    return int(text)


def _parser() -> argparse.ArgumentParser:
    from tools.loop import start_watch  # it needs this file

    parser = argparse.ArgumentParser(
        prog="python3 -m tools.loop.start",
        description="Start a merged card's build, watch it, and ask its owner.",
        epilog="Exit codes: 0 yes, 3 not yet or not posted, 4 no, 6 could not read.",
    )
    parser.add_argument("--repo", default="clerk-of-works-org/clerk-of-works")
    forms, made = parser.add_subparsers(required=True), {}
    for name, run, number, about in (
        ("card", start, "pull", "start one role's part of the build of this pull request's card"),
        ("still", still, "comment", "whether what this record started may go on"),
        ("watch", start_watch.watch, "", "tell the owner what waits for them"),
        ("ask", ask.ask, "number", "ask the owner on this pull request, or issue if none"),
        ("answer", ask.answer, "comment", "the owner's answer to this question"),
    ):
        made[name] = forms.add_parser(name, help=about, description=about)
        made[name].set_defaults(run=run)
        if number:
            made[name].add_argument(number, type=github_number)
        if name != "still":
            made[name].add_argument("--post", action="store_true", help="write to GitHub")
    made["card"].add_argument("--role", choices=ROLES, required=True)
    made["card"].add_argument("--model", required=True, help="the session's own")
    for name in ("--question", "--advice", "--if-no-answer"):
        made["ask"].add_argument(name, required=True)
    made["ask"].add_argument("--option", action="append", required=True, help="two to four times")
    return parser


def main(arguments: list[str] | None = None) -> int:
    parser = _parser()
    options = parser.parse_args(arguments)
    if not 2 <= len(getattr(options, "option", "ab")) <= 4:
        parser.error("give two to four options")
    return carry_out(options)


def carry_out(options: argparse.Namespace) -> int:
    """Run the form that was asked for, say its answer, and return the exit code."""
    desk = Desk(options.repo)
    try:
        word, text = options.run(desk, options)
    except NOT_READ as error:
        kept = "; ".join(f"{what} ({why})" for what, why in desk.records.failed.items())
        ours = str(error) if isinstance(error, wait.ReadError | Unreadable) else story.ODD_SHAPE
        word, text = "could not read:", kept if kept and ours in kept else f"{ours} {kept}".strip()
    sys.stdout.write(f"{word} {text}\n")
    return EXITS[word]


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
