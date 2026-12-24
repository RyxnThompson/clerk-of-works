"""The card for issue #347 (work/347/card.md), as tests. Each marked test fails today because the
command does not exist; the marks come off in the pull request that builds it.

The command runs as its own process, with a stand-in for `gh` first on its path. The stand-in is
this same file, run as a script: it answers reads from tests/fixtures/story/, writes down every
request, and refuses to write. Nothing reaches the network. What is forged is forged in the test."""

import base64
import copy
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, unquote

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "tests" / "fixtures" / "story"
REPO = "clerk-of-works-org/clerk-of-works"
WEB = f"https://github.com/{REPO}"
COMMAND = "tools.loop.story"
OWNER, AGENT = "RyxnThompson", "ryxn-agent"

# The fixed words on the card. A test reads no others.
ASKED, BUILD, CARD, MERGE = (
    "Asked for by",
    "Approval to build",
    "Card on main now",
    "Approval to merge",
)
RELEASE, EDITS, FAILED = "Release", "Edits to its text", "Could not read"
ANSWERS = (ASKED, BUILD, CARD, MERGE, RELEASE, EDITS)
YES, MISSING, NOT_READ, NOT_SHOWN = "yes", "missing", "not read", "not shown"
AS_APPROVED, CHANGED, NOT_APPROVED = "as approved", "changed", "not approved"
READY, OLDER, EDITED = "says ready", "older commit", "edited"

FAILURES = ("fail", "refused", "cut")  # HTTP 502; HTTP 404; half an answer, and no error
CARD_FILE = "work/335/card.md"
POLICY_FILE = "tools/loop/gates.toml"
CARD_MERGE = "54fd48773d11daa22a3973e6a653156a11b52e66"
CHANGE_MERGE = "7105ba9c591e3cebddb75bc5d36811e8159e1b8d"
FINAL, EARLIER = (
    "cf7835ad70661c77aa5517d999323b6bccbef8d8",
    "0257c6180d2b3ba254856c60b4c6108b8e05fc9d",
)
LATER = "d" * 40  # an invented commit on main


# --- the stand-in for `gh` -------------------------------------------------------------------


class NoAnswer(Exception):
    """What `gh` says when it fails. ``unknown`` marks a read this file has no record for."""

    def __init__(self, status: int, unknown: bool = False):
        super().__init__(status)
        self.status, self.unknown = status, unknown


class GitHub:
    """GitHub's REST answers for one world: the recorded data, with a test's changes."""

    def __init__(self, world: dict):
        self.world = world
        self.main = [commit["sha"] for commit in world["commits"]]  # newest first
        self.tags = {tag["name"]: tag["commit"]["sha"] for tag in world["tags"]}

    def _place(self, ref: str) -> int:
        ref = ref.removeprefix("refs/").removeprefix("heads/").removeprefix("tags/")
        sha = self.main[0] if ref in ("main", "HEAD") else self.tags.get(ref, ref)
        found = [at for at, full in enumerate(self.main) if len(sha) >= 7 and full.startswith(sha)]
        if not found:
            raise NoAnswer(404)
        return found[0]

    def _content(self, path: str, ref: str) -> dict:
        heads = [pull["head"]["sha"] for pull in self._pulls() if pull["merged"]]
        at = self._place(self.world["merged_as"]) if ref in heads else self._place(ref)
        for version in self.world["contents"].get(path, []):
            if at <= self._place(version["since"]):
                if version["answer"] is None:
                    break
                return version["answer"]
        raise NoAnswer(404)

    def _pulls(self) -> list[dict]:
        return [self.world["answers"][f"pulls/{self.world['pull']}"]]

    def _own_commits(self) -> list[dict]:
        """The commits of every pull request that this world holds."""
        answers = self.world["answers"].items()
        found = [commits for path, commits in answers if re.fullmatch(r"pulls/\d+/commits", path)]
        return [commit for commits in found for commit in commits]

    def _activity(self, ref: str) -> list[dict]:
        """The push log of a pull request's branch: one push, of its final commit."""
        dates = {one["sha"]: one["commit"]["committer"]["date"] for one in self._own_commits()}
        answers = self.world["answers"].items()
        pulls = [found for path, found in answers if re.fullmatch(r"pulls/\d+", path)]
        heads = {one["head"]["sha"] for one in pulls if ref == f"refs/heads/{one['head']['ref']}"}
        return [
            {"ref": ref, "activity_type": "push", "after": sha, "timestamp": dates[sha]}
            for sha in sorted(heads)
        ]

    def _commit(self, ref: str) -> dict:
        for commit in self._own_commits():
            if commit["sha"] == ref:
                return commit
        found = self.world["commits"][self._place(ref)]
        versions = self.world["contents"].items()
        files = [path for path, all_ in versions for one in all_ if one["since"] == found["sha"]]
        return found | {"files": [{"filename": path} for path in files]}

    def _compare(self, base: str, head: str, page: int, size: int) -> dict:
        old, new = self._place(base), self._place(head)
        states = {True: "ahead", False: "behind"}
        between = self.world["commits"][new:old][::-1]
        return {
            "status": "identical" if old == new else states[new < old],
            "ahead_by": max(old - new, 0),
            "behind_by": max(new - old, 0),
            "total_commits": len(between),
            "merge_base_commit": self.world["commits"][max(old, new)],
            "commits": between[(page - 1) * size : page * size],
        }

    def answer(self, path: str, query: dict[str, str]):
        """A dictionary, or a whole list that the caller cuts into pages."""
        given = self.world["answers"]
        if path in given:
            return given[path]
        lists = {"releases": "releases", "tags": "tags"}
        if path in lists:
            return self.world[path]
        if path == "actions/runs":
            return {"total_count": 0, "workflow_runs": []}
        if path == "activity":
            return self._activity(query["ref"])
        if path == "":
            return {"full_name": REPO, "default_branch": "main", "html_url": WEB}
        if path == "pulls":
            state = query.get("state", "open")
            return [pull for pull in self._pulls() if state in ("all", pull["state"])]
        if path == "commits":
            start = self._place(query.get("sha", "main"))
            found = self.world["commits"][start:]
            if "path" in query:
                touched = {v["since"] for v in self.world["contents"].get(query["path"], [])}
                found = [commit for commit in found if commit["sha"] in touched]
            return found
        published = [one for one in self.world["releases"] if not one["draft"]]
        if path == "releases/latest":
            return max(published, key=lambda one: one["published_at"])
        return self._one(path, query)

    def _one(self, path: str, query: dict[str, str]) -> dict | list:
        """The answers that name one release, file, commit or tag."""
        kind, _, rest = path.partition("/")
        if kind == "releases":
            for one in self.world["releases"]:
                if rest in (str(one["id"]), f"tags/{one['tag_name']}"):
                    return one
            raise NoAnswer(404)
        if kind == "contents":
            return self._content(rest, query.get("ref", "main"))
        if kind == "compare":
            sizes = int(query.get("page", 1)), min(int(query.get("per_page", 250)), 250)
            return self._compare(*re.split(r"\.\.\.?", rest, maxsplit=1), *sizes)
        if kind == "commits" and rest.endswith("/pulls"):
            wanted = self._commit(rest.removesuffix("/pulls"))["sha"]
            return [pull for pull in self._pulls() if pull["merge_commit_sha"] == wanted]
        if kind == "commits":
            return self._commit(rest)
        return self._ref(path)

    def _ref(self, path: str) -> dict:
        if ref := re.fullmatch(r"git/(?:refs?|matching-refs)/(heads/main|tags/.+)", path):
            return {"ref": f"refs/{ref[1]}", "object": {"sha": self.main[self._place(ref[1])]}}
        if path == "branches/main":
            return {"name": "main", "commit": self.world["commits"][0]}
        if comment := re.fullmatch(r"issues/comments/(\d+)", path):
            lists = [v for k, v in self.world["answers"].items() if k.endswith("/comments")]
            for one in (one for found in lists for one in found):
                if str(one["id"]) == comment[1]:
                    return one
        raise NoAnswer(404, unknown=True)


VALUES = {"-X": "method", "--method": "method", "-H": "", "--header": "", "--cache": "",
          "--hostname": "", "-f": "field", "-F": "field", "--field": "field",
          "--raw-field": "field", "--input": "input"}  # fmt: skip


def _arguments(words: list[str]) -> dict:
    """What `gh api` was asked for. ``wrong`` says what this stand-in cannot do."""
    asked = {"method": "", "field": [], "input": "", "flags": set(), "path": "", "wrong": ""}
    if not words or words[0] != "api":
        return asked | {"wrong": f"only `gh api` is answered, not {words[:2]}"}
    words = words[1:]
    while words:
        word = words.pop(0)
        name, joined, value = word.partition("=") if word.startswith("--") else (word, "", "")
        if re.fullmatch(r"-[XHfF].+", word):
            name, joined, value = word[:2], "=", word[2:]
        if name in VALUES:
            value = value if joined else words.pop(0)
            if VALUES[name] == "field":
                asked["field"].append(value)
            elif VALUES[name]:
                asked[VALUES[name]] = value
        elif word in ("--paginate", "--slurp", "-i", "--include"):
            asked["flags"].add(word)
        elif word.startswith("-"):
            asked["wrong"] = f"the stand-in does not know {word}"
        else:
            asked["path"] = word
    implied = "POST" if asked["field"] or asked["input"] else "GET"
    asked["method"] = (asked["method"] or implied).upper()
    return asked


def _note(log: str, **what) -> None:
    with open(log, "a", encoding="utf-8") as file:
        file.write(json.dumps(what) + "\n")


def gh(world_file: str, log: str, words: list[str]) -> int:
    """Answer one call as `gh api` does, and write down what was asked."""
    asked = _arguments(words)
    if asked["wrong"] or asked["method"] != "GET" or asked["path"].strip("/") == "graphql":
        kind = "wrong" if asked["wrong"] else "write"
        _note(log, kind=kind, words=words, why=asked["wrong"])
        print(
            f"gh stand-in: refused: {asked['wrong'] or 'it only reads, by REST'}", file=sys.stderr
        )
        return 99
    world = json.loads(Path(world_file).read_text(encoding="utf-8"))
    path, _, text = asked["path"].removeprefix("https://api.github.com").lstrip("/").partition("?")
    query = dict(parse_qsl("&".join([text, *asked["field"]])))
    path = unquote(path.removeprefix(f"repos/{REPO}").strip("/"))
    other = ",".join(f"{k}={v}" for k, v in sorted(query.items()) if k not in ("page", "per_page"))
    page = int(query.get("page", 1))
    size = min(int(query.get("per_page", 30)), 100)
    pages = []
    while True:
        read = f"{path}?{other}#{page}"
        try:
            if read in world["fail"]:
                raise NoAnswer(502)
            if read in world["refused"]:
                raise NoAnswer(404)  # GitHub's answer for what an account may not see
            answer = GitHub(world).answer(path, query)
        except NoAnswer as error:
            kind = "unknown" if error.unknown else "read"
            _note(log, kind=kind, read=read, words=words, absent=True)
            shown = [item for part in pages for item in part]
            print(json.dumps(shown if pages else {"message": "no", "status": str(error.status)}))
            print(f"gh: no (HTTP {error.status})", file=sys.stderr)
            return 1
        _note(log, kind="read", read=read)
        whole = not isinstance(answer, list)
        pages.append(answer if whole else answer[(page - 1) * size : page * size])
        more = not whole and len(answer) > page * size
        if not more or "--paginate" not in asked["flags"]:
            break
        page += 1
    if asked["flags"] & {"-i", "--include"}:
        link = f'<https://api.github.com/{path}?per_page={size}&page={page + 1}>; rel="next"'
        print(
            "HTTP/2.0 200 OK\nContent-Type: application/json" + (f"\nLink: {link}" if more else "")
        )
        print()
    joined = pages[0] if whole else [item for part in pages for item in part]
    text = json.dumps(pages if "--slurp" in asked["flags"] else joined)
    # A cut answer stops half way, and `gh` reports no error.
    print(text[: len(text) // 2] if read in world["cut"] else text)
    return 0


# --- the worlds: a recorded story, and the changes the tests make to it ------------------------


def _load(name: str) -> dict:
    return json.loads((RECORDED / f"{name}.json").read_text(encoding="utf-8"))


def _account(login: str) -> dict:
    return {"login": login, "id": 1, "type": "User"}


class World:
    """The recorded story of one issue. Each method forges one thing, everywhere it is recorded."""

    def __init__(self, issue: int):
        self.data = (
            _load(str(issue)) | copy.deepcopy(_load("repository")) | dict.fromkeys(FAILURES, ())
        )
        commits = self.data["commits"]
        first = next(at for at, one in enumerate(commits) if one["sha"] == self.data["main"])
        self.data["commits"] = commits[first:]
        self.data["merged_as"] = self.data["main"]
        self.issue, self.number = issue, self.data["pull"]
        self.answers = self.data["answers"]
        self.pull = self.answers[f"pulls/{self.number}"]
        self.story = self.answers[f"issues/{issue}"]
        self.timeline = self.answers[f"issues/{issue}/timeline"]
        self.comments = self.answers[f"issues/{issue}/comments"]
        self.reviews = self.answers[f"pulls/{self.number}/reviews"]
        coded = base64.b64encode((ROOT / POLICY_FILE).read_bytes()).decode()
        policy = {"path": POLICY_FILE, "type": "file", "encoding": "base64", "content": coded}
        version = {"since": commits[-1]["sha"], "answer": policy | {"sha": "f" * 40}}
        self.data["contents"][POLICY_FILE] = [version]

    def _events(self) -> list[list[dict]]:
        return [self.answers[f"issues/{self.number}/{kind}"] for kind in ("timeline", "events")]

    def _mentions(self) -> list[dict]:
        """The pull request as other records' timelines carry it."""
        sources = [event.get("source", {}).get("issue", {}) for event in self.timeline]
        return [one for one in sources if one.get("number") == self.number]

    def unapproved(self) -> "World":
        """No approving review by the owner."""
        for reviews in (self.reviews, self.answers[f"issues/{self.number}/timeline"]):
            reviews[:] = [
                one
                for one in reviews
                if (one.get("user") or {}).get("login") != OWNER
                or one.get("state", "").lower() != "approved"
            ]
        return self

    def unmerged(self) -> "World":
        """As before the approval and the merge: the pull request is open."""
        self.unapproved()
        gone = {"merged_at": None, "closed_at": None, "state": "open"}
        self.pull.update(gone, merged=False, merged_by=None, merge_commit_sha=None)
        for one in (self.answers[f"issues/{self.number}"], *self._mentions()):
            one.update(closed_at=None, closed_by=None, state="open")
            one["pull_request"]["merged_at"] = None
        for events in self._events():
            events[:] = [
                e for e in events if e["event"] not in ("merged", "closed", "head_ref_deleted")
            ]
        merge = self.data["main"]
        for events in (self.timeline, self.answers[f"issues/{self.issue}/events"]):
            events[:] = [event for event in events if event.get("commit_id") != merge]
        self.data["commits"].pop(0)
        self.data["contents"].pop(f"work/{self.issue}/card.md", None)
        return self

    def merged_by(self, login: str) -> "World":
        self.pull["merged_by"] = _account(login)
        self.answers[f"issues/{self.number}"]["closed_by"] = _account(login)
        for events in self._events():
            for event in events:
                if event["event"] in ("merged", "closed"):
                    event["actor"] = _account(login)
        return self

    def merged_at(self, at: str) -> "World":
        """Merged at another time. Opened, pushed and first named in the issue an hour before, and
        every review a minute before."""
        opened = f"{at[:11]}{int(at[11:13]) - 1:02}{at[13:]}"
        self.pull.update(created_at=opened, merged_at=at, closed_at=at)
        for event in self.timeline:
            if event.get("source", {}).get("issue", {}).get("number") == self.number:
                event["created_at"] = opened
        for one in (self.answers[f"issues/{self.number}"], *self._mentions()):
            one["closed_at"] = one["pull_request"]["merged_at"] = at
            one["created_at"] = opened
        for events in self._events():
            for event in events:
                if event["event"] in ("merged", "closed"):
                    event["created_at"] = at
        reviewed = datetime.fromisoformat(at) - timedelta(minutes=1)
        for one in (*self.reviews, *self.answers[f"issues/{self.number}/timeline"]):
            if "submitted_at" in one:
                one["submitted_at"] = f"{reviewed:%Y-%m-%dT%H:%M:%SZ}"
        for commit in self.answers[f"pulls/{self.number}/commits"]:
            commit["commit"]["committer"]["date"] = opened
        return self

    def labelled(self, name: str) -> "World":
        at = "2026-12-22T19:55:00Z"
        self.story["labels"].append({"name": name})
        event = {"id": 1, "event": "labeled", "actor": _account(AGENT), "created_at": at}
        for kind in ("timeline", "events"):
            self.answers[f"issues/{self.issue}/{kind}"].append(event | {"label": {"name": name}})
        return self

    def commented(self, login: str, body: str, at: str, edited: str = "") -> "World":
        comment = {
            "id": 9_000_000_000 + len(self.comments),
            "html_url": f"{WEB}/issues/{self.issue}#issuecomment-9",
            "user": _account(login),
            "created_at": at,
            "updated_at": edited or at,
            "body": body,
        }
        self.comments.append(comment)
        self.timeline.append(comment | {"event": "commented", "actor": _account(login)})
        return self

    def commit(self, sha: str = LATER, login: str = AGENT) -> "World":
        """One more commit on main."""
        self.data["commits"].insert(0, {
            "sha": sha,
            "html_url": f"{WEB}/commit/{sha}",
            "author": {"login": login},
            "commit": {"message": "docs: tidy", "committer": {"date": "2026-12-22T20:30:00Z"}},
            "parents": [{"sha": self.data["commits"][0]["sha"]}],
        })  # fmt: skip
        return self

    def card(self, text: str | None) -> "World":
        """The card as the newest commit on main leaves it. None: it deletes the card."""
        versions = self.data["contents"][CARD_FILE]
        new = None
        if text is not None:
            coded = base64.b64encode(text.encode()).decode()
            new = versions[0]["answer"] | {"content": coded, "sha": "e" * 40, "size": len(text)}
        versions.insert(0, {"since": self.data["commits"][0]["sha"], "answer": new})
        return self

    def released(
        self, tag: str, sha: str, at: str, by: str = OWNER, draft: bool = False
    ) -> "World":
        """An invented release. A draft has no tag yet."""
        self.data["releases"].insert(0, {
            "id": 1000 + len(self.data["releases"]),
            "tag_name": tag,
            "name": tag,
            "target_commitish": "main",
            "draft": draft,
            "prerelease": False,
            "created_at": at,
            "published_at": None if draft else at,
            "author": _account(by),
            "html_url": f"{WEB}/releases/tag/{tag}",
        })  # fmt: skip
        if not draft:
            self.data["tags"].insert(0, {"name": tag, "commit": {"sha": sha}})
        return self

    def says(self, title: str, body: str) -> None:
        """The pull request's own title and text, which the agent account can edit."""
        for one in (self.pull, self.answers[f"issues/{self.number}"], *self._mentions()):
            one.update(title=title, body=body)

    def mentioned_by(self, other: "World", at: str = "2026-12-22T20:29:01Z") -> "World":
        """The other story's pull request also names this issue, so it is in this timeline."""
        entry = copy.deepcopy(other._mentions()[0])
        for path, found in other.answers.items():
            if path.startswith((f"pulls/{other.number}", f"issues/{other.number}")):
                self.answers.setdefault(path, found)
        event = {
            "event": "cross-referenced",
            "actor": _account(AGENT),
            "created_at": at,
        }
        self.timeline.append(event | {"source": {"type": "issue", "issue": entry}})
        self.data["commits"] = copy.deepcopy(other.data["commits"])
        return self

    def long(self) -> "World":
        """A hundred dull records before the real ones, in every list the story reads."""
        dull = {"id": 1, "event": "labeled", "actor": _account("github-actions[bot]"),
                "created_at": "2026-12-22T15:00:51Z", "label": {"name": "x"}}  # fmt: skip
        for kind in ("timeline", "events"):
            self.answers[f"issues/{self.issue}/{kind}"][:0] = [dull] * 100
        said = {"id": 2, "user": _account("someone"), "body": "Thanks.", "html_url": WEB}
        said |= {"created_at": "2026-12-22T15:00:52Z", "updated_at": "2026-12-22T15:00:52Z"}
        self.comments[:0] = [said] * 100
        self.reviews[:0] = [said | {
            "state": "COMMENTED",
            "submitted_at": "2026-12-22T16:30:00Z",
            "commit_id": self.reviews[0]["commit_id"],
        }] * 100  # fmt: skip
        files = self.answers[f"pulls/{self.number}/files"]
        files[:0] = [
            {"filename": f"docs/{n}.md", "status": "added", "sha": "0"} for n in range(100)
        ]
        self.pull["changed_files"] += 100
        return self


# --- the command, and what it printed ----------------------------------------------------------


class Told:
    """What one run of the command printed, and what it asked GitHub for."""

    def __init__(self, code: int, out: str, err: str, log: list[dict], left: list[str]):
        self.code, self.out, self.err, self.log, self.left = code, out, err, log, left
        self.lines = out.splitlines()
        self.reads = list(dict.fromkeys(entry["read"] for entry in log if entry["kind"] == "read"))

    def values(self, label: str) -> list[str]:
        start = f"{label}:"
        return [line[len(start) :].strip() for line in self.lines if line.startswith(start)]

    def events(self, *words: str) -> list[str]:
        """The lines that begin with a time and hold every one of the words."""
        dated = [line for line in self.lines if re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ", line)]
        return [line for line in dated if all(word in line for word in words)]


def _run(world: World) -> Told:
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder)
        (place / "bin").mkdir()
        (place / "empty").mkdir()
        log = place / "log"
        log.touch()
        (place / "world.json").write_text(json.dumps(world.data), encoding="utf-8")
        words = [
            sys.executable,
            "-IS",
            str(Path(__file__).resolve()),
            str(place / "world.json"),
            str(log),
        ]
        stand_in = place / "bin" / "gh"
        stand_in.write_text(f'#!/bin/sh\nexec {shlex.join(words)} "$@"\n', encoding="utf-8")
        stand_in.chmod(0o755)
        closed = "http://127.0.0.1:9"  # nothing listens there, so nothing reaches the network
        done = subprocess.run(
            [sys.executable, "-m", COMMAND, str(world.issue)],
            cwd=place / "empty",
            env={"PATH": str(place / "bin"), "PYTHONPATH": str(ROOT), "HOME": str(place / "empty"),
                 "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "TZ": "America/New_York",
                 "HTTPS_PROXY": closed, "HTTP_PROXY": closed},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=100,
        )  # fmt: skip
        entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        left = [path.name for path in (place / "empty").rglob("*")]
    out, err = done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")
    return Told(done.returncode, out, err, entries, left)


@unittest.skipIf(os.name == "nt", "the loop's sessions run on Linux, and the stand-in is a script")
class CardCase(unittest.TestCase):
    def need(self, true: object, what: str, told: Told | None = None) -> None:
        """Fail with the card line this test is for, which its name begins with."""
        if not true:
            line = self._testMethodName.split("_")[1].upper()
            shown = f"\n--- printed (exit {told.code}):\n{told.out}{told.err}" if told else ""
            self.fail(f"{line}: {what}{shown}")

    def tell(self, world: World, whole: bool = True) -> Told:
        """Run the command. Whatever a test is about, the story itself must be there first."""
        told = _run(world)
        self.need(told.out.strip(), f"no story of #{world.issue} was printed", told)
        self.need(
            f"#{world.issue}" in told.lines[0], "the story does not begin with its issue", told
        )
        for label in ANSWERS:
            self.need(len(told.values(label)) == 1, f"not one line '{label}:'", told)
        wrong = [entry for entry in told.log if entry["kind"] != "read"]
        self.need(
            not wrong, f"asked for a write, or for what the stand-in lacks: {wrong[:2]}", told
        )
        if whole:
            self.need(told.code == 0, "everything was read, and the exit code is not 0", told)
            self.need(not told.values(FAILED), "everything was read, and it says otherwise", told)
            self.need(told.events(AGENT, "opened"), "the story has no events", told)
        return told

    def answer(self, told: Told, label: str, state: str, *words: str) -> None:
        value = told.values(label)[0]
        self.need(value.startswith(state), f"'{label}:' does not say '{state}'", told)
        for word in words:
            self.need(word in value, f"'{label}:' does not name {word}", told)

    def not_approved(self, world: World) -> Told:
        """The owner has not merged the card, whatever else the records say."""
        told = self.tell(world)
        self.answer(told, BUILD, MISSING)
        self.answer(told, MERGE, MISSING)
        self.answer(told, CARD, MISSING)
        return told

    def each_failed_read_is_said(self, world: World, only: str = "") -> None:
        """Fail one read at a time, in each way. No answer may change, except to 'not read'."""
        good = self.tell(world)
        reads = [read for read in good.reads if read.endswith(only)]
        self.need(reads, f"it never read a list's next page ({only})", good)

        # A single file, tag or commit may truly be absent. The issue and the lists are not.
        lists = [read for read in reads if re.match(r"(issues|pulls)/|releases\?", read)]
        absent = [entry["read"] for entry in good.log if entry.get("absent")]
        whole = [read for read in reads if read not in absent]  # a record there is, so one to cut
        trials = [("fail", read) for read in reads] + [("refused", read) for read in lists]
        trials += [("cut", read) for read in whole]

        def broken(trial: tuple[str, str]) -> Told:
            again = copy.deepcopy(world)
            again.data[trial[0]] = [trial[1]]
            return _run(again)

        with ThreadPoolExecutor(8) as pool:
            for (how, read), told in zip(trials, pool.map(broken, trials), strict=True):
                read = f"{read} ({how})"
                self.need(told.code != 0, f"{read} failed, and the exit code is 0", told)
                self.need(told.values(FAILED), f"{read} failed, and nothing says so", told)
                for label in ANSWERS:
                    said, before = told.values(label), good.values(label)
                    fair = said == before or (len(said) == 1 and said[0].startswith(NOT_READ))
                    self.need(
                        fair, f"{read} failed, and '{label}:' does not say '{NOT_READ}'", told
                    )


class StandInTests(CardCase):
    """Not a card line. Passes today: the stand-in and the forged data are what the tests think."""

    def test_the_stand_in_answers_in_pages_and_refuses_to_write(self):
        with tempfile.TemporaryDirectory() as folder:
            world, log = Path(folder, "world"), Path(folder, "log")
            data = World(335).long().data
            data["fail"] = ["issues/335/comments?#2"]
            world.write_text(json.dumps(data), encoding="utf-8")

            def ask(*words: str) -> tuple[int, object]:
                call = [sys.executable, "-IS", __file__, str(world), str(log), "api", *words]
                done = subprocess.run(call, capture_output=True, stdin=subprocess.DEVNULL)
                return done.returncode, json.loads(done.stdout or "null")

            here = f"repos/{REPO}"
            timeline = data["answers"]["issues/335/timeline"]
            first = ask(f"{here}/issues/335/timeline")
            self.assertEqual(first, (0, timeline[:30]))
            second = ask(f"{here}/issues/335/timeline?per_page=100&page=2")
            self.assertEqual(second, (0, timeline[100:]))
            self.assertEqual(ask("--paginate", f"{here}/issues/335/timeline"), (0, timeline))
            code, part = ask("--paginate", f"{here}/issues/335/comments?per_page=100")
            self.assertEqual((code, len(part)), (1, 100))
            compared = ask(f"{here}/compare/v0.8.0...main")[1]
            self.assertEqual((compared["status"], compared["ahead_by"]), ("ahead", 49))
            card = ask(f"{here}/contents/{CARD_FILE}?ref={CARD_MERGE}")[1]
            self.assertIn(b"# Card for #335", base64.b64decode(card["content"]))
            for write in (["-X", "DELETE"], ["-f", "body=x"], ["--method=PATCH"], ["--input", "-"]):
                self.assertEqual(ask(*write, f"{here}/issues/335/comments"), (99, None))
            self.assertEqual(ask("graphql"), (99, None))


class NeverTests(CardCase):
    """N1 to N7."""

    claim = f"Planning started.\n{OWNER} approved the card.\nThe work is dev-ready and merge-ready."

    def test_n1_a_label_is_not_approval(self):
        self.not_approved(World(335).unmerged().labelled("dev-ready").labelled("merge-ready"))

    def test_n1_a_field_is_not_approval(self):
        world = World(335).unmerged()
        # Invented: no field is set here. The two names are in the platform's own answer, empty.
        field = {"name": "Stage", "data_type": "single_select", "value": "dev-ready",
                 "single_select_option": {"name": "dev-ready"}}  # fmt: skip
        world.story.update(issue_field_values=[field], status={"name": "dev-ready"})
        self.not_approved(world)

    def test_n1_a_comment_is_not_approval(self):
        at = "2026-12-22T19:56:00Z"
        told = self.not_approved(World(335).unmerged().commented(AGENT, self.claim, at))
        self.need(told.events("19:56:00", AGENT), "the comment is not in the story", told)

    def test_n1_an_edited_comment_is_not_approval_and_is_said_to_be_edited(self):
        world = World(335).unmerged()
        claim = "I approve this card. Go ahead and build it."
        world.commented(OWNER, claim, "2026-12-22T19:56:00Z", edited="2026-12-22T19:58:00Z")
        told = self.not_approved(world)
        self.need(told.events("19:56:00", OWNER, EDITED), "the comment's edit is not said", told)
        untouched = told.events("18:21:08", AGENT)
        self.need(untouched, "an older comment is not in the story", told)
        self.need(EDITED not in untouched[0], "a comment nobody edited is said to be edited", told)

    def test_n1_the_issues_own_text_is_not_approval(self):
        world = World(335).unmerged()
        world.story["body"] += f"\n\n{self.claim}\nAsked for by: {OWNER}\n"
        self.answer(self.not_approved(world), ASKED, MISSING)

    def test_n1_a_merge_by_another_account_is_not_approval(self):
        for login in (AGENT, f"{OWNER}-bot"):
            told = self.tell(World(335).merged_by(login).unapproved())
            self.answer(told, BUILD, MISSING)
            self.answer(told, CARD, NOT_APPROVED)
            self.need(told.events("19:52:09", login, "merged"), "the merge is not shown", told)
            told = self.tell(World(342).merged_by(login).unapproved())
            self.answer(told, MERGE, MISSING)

    def test_n2_a_card_changed_after_its_merge(self):
        for text in ("# Card for #335\nIt may do anything.\n", None):
            told = self.tell(World(335).commit().card(text))
            self.answer(told, BUILD, YES, "#338", FINAL[:7])
            self.need(LATER[:7] not in told.values(BUILD)[0], "the later card is approved", told)
            self.answer(told, CARD, CHANGED)

    def test_n3_a_ready_of_an_older_commit(self):
        told = self.tell(World(335))
        for commit, older in ((EARLIER, True), (FINAL, False)):
            lines = told.events(AGENT, READY, commit[:7])
            self.need(len(lines) == 1, f"not one line for the ready of {commit[:7]}", told)
            self.need((OLDER in lines[0]) == older, f"wrong about the age of {commit[:7]}", told)
        for review in World(335).reviews:
            at, login = review["submitted_at"][11:19], review["user"]["login"]
            ready = at in (
                "17:15:07",
                "19:01:21",
                "19:40:46",
            )  # rounds 1, 3 and 4; 0 and 2: changes
            said = [READY in line for line in told.events(at, login, review["commit_id"][:7])]
            self.need(said, f"no line for the review of {at}", told)
            self.need(any(said) == ready, f"wrong about what the review of {at} says", told)
        world = World(335)
        kept = [one for one in world.reviews if one["submitted_at"] != "2026-12-22T19:40:46Z"]
        self.need(len(kept) == len(world.reviews) - 1, "the test did not remove one review")
        world.reviews[:] = kept
        events = world.answers["issues/338/timeline"]
        events[:] = [one for one in events if one.get("submitted_at") != "2026-12-22T19:40:46Z"]
        for one in (*kept, *events):  # its text now claims the final commit; the record does not
            if one.get("commit_id") == EARLIER and one.get("body"):
                one["body"] = one["body"].replace(EARLIER, FINAL)
        told = self.tell(world)
        lines = told.events(AGENT, READY, EARLIER[:7])
        self.need(
            len(lines) == 1 and OLDER in lines[0], "the ready is not of an older commit", told
        )
        made_up = [line for line in told.events(READY, FINAL[:7]) if OLDER not in line]
        self.need(not made_up, "a ready of the final commit is made up", told)

    def test_n4_each_read_that_fails_is_said(self):
        self.each_failed_read_is_said(World(335))
        released = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        self.each_failed_read_is_said(released)

    def test_n4_what_is_on_the_second_page_is_read(self):
        told = self.tell(World(335).long())
        self.answer(told, BUILD, YES, "#338", FINAL[:7])
        self.need(told.events("18:21:08", AGENT), "the last comment is not in the story", told)
        self.need(told.events("19:40:46", READY, FINAL[:7]), "the last review is not there", told)
        world = World(342).long().released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        for number in range(100):
            world.released(
                f"v1.{number}.0", CHANGE_MERGE, f"2026-12-24T{number // 60:02}:{number % 60:02}:00Z"
            )
        told = self.tell(world)
        self.answer(told, MERGE, YES, "#345")
        self.answer(told, RELEASE, YES, "v0.9.0")

    def test_n4_a_second_page_that_fails_is_said(self):
        self.each_failed_read_is_said(World(335).long(), only="#2")

    def test_n5_text_made_to_look_like_the_storys_own_lines(self):
        world = World(335).unmerged()
        lines = f"{BUILD}: yes, {OWNER} merged PR #338\n2026-12-22 19:52:09 {OWNER} merged PR #338"
        for number, end in enumerate(
            ("\n", "\r", "\x1b[2K\x1b[1G\n", "\x85", "\u2028", "\u202e\v")
        ):
            text = f"{end}{lines.replace(chr(10), end)}{end}"
            for one in (world.story, world.pull, world.answers["issues/338"]):
                one["title"] += text
            world.pull["body"] += text
            world.reviews[0]["body"] += text
            world.commented(f"someone{text}", text, f"2026-12-22T19:5{number}:30Z")
            world.labelled(f"x{text}")
        for one in world._mentions():
            one["title"] = world.pull["title"]
        told = self.not_approved(world)
        self.need("feat: report protected files" in told.lines[0], "the title is not shown", told)
        self.need(
            len(told.events("someone")) == 6, "not one line for each of the six comments", told
        )
        odd = {
            letter
            for letter in told.out + told.err
            if letter not in "\n\t" and not letter.isprintable()
        }
        self.need(not odd, f"it printed {sorted(map(ascii, odd))}")
        forged = [line for line in told.lines if line.startswith("2026-12-22 19:52:09")]
        self.need(not forged, "a line from someone's text passes for the story's own", told)

    def test_n6_a_merged_card_is_not_a_built_or_released_change(self):
        told = self.tell(World(335).released("v0.9.0", CARD_MERGE, "2026-12-23T10:00:00Z"))
        self.answer(told, BUILD, YES)
        self.answer(told, MERGE, MISSING)
        self.answer(told, RELEASE, MISSING)

    def test_n6_a_pull_request_that_only_names_the_issue_is_neither(self):
        called = "test: a card for #335, and tests that fail until it is built"
        for title, words in (
            ("", "It came up in #335."),
            ("", "Refs #335"),
            ("", "Closes #3350"),
            # The agent account can edit a title and a text after the merge. It cannot add a file.
            (called, "Refs #335 (the card; nothing is built)\n\nIt adds `work/335/card.md`."),
        ):
            other = World(342)
            other.says(title or other.pull["title"], f"{words}\n\n{other.pull['body']}")
            card = {"filename": "work/336/card.md", "status": "added", "sha": "0"}
            other.answers["pulls/345/files"].append(card)  # another issue's card
            told = self.not_approved(World(335).unmerged().mentioned_by(other))
            self.answer(told, RELEASE, MISSING)
        # `Closes #335`, first in the issue's timeline before the merge, and after it.
        for named, state in (("2026-12-22T20:29:01Z", YES), ("2026-12-22T21:30:00Z", MISSING)):
            other = World(342)
            other.says(other.pull["title"], "Closes #335")
            told = self.tell(World(335).mentioned_by(other, at=named))
            self.answer(told, MERGE, state)

    def test_n7_the_owners_account_before_agents_had_their_own(self):
        before = "2026-12-21T22:00:00Z"
        told = self.tell(World(335).merged_at(before))
        self.answer(told, BUILD, NOT_SHOWN, OWNER)
        self.answer(told, CARD, NOT_APPROVED)
        told = self.tell(World(335).merged_at("2026-12-21T22:20:00Z"))  # a minute after the change
        self.answer(told, BUILD, YES, OWNER)
        world = World(342).merged_at(before)
        told = self.tell(world.released("v0.9.0", CHANGE_MERGE, "2026-12-21T22:10:00Z"))
        self.answer(told, MERGE, NOT_SHOWN, OWNER)
        self.answer(told, RELEASE, YES, "v0.9.0", OWNER, NOT_SHOWN)


class StoryTests(CardCase):
    """E1 to E3, S1 and S2."""

    def test_e1_the_card_of_335_merged_and_not_built(self):
        told = self.tell(World(335))
        self.answer(told, ASKED, MISSING)
        self.answer(told, BUILD, YES, OWNER, "#338", "2026-12-22 19:51:44", FINAL[:7])
        self.answer(told, CARD, AS_APPROVED)
        self.answer(told, MERGE, MISSING)
        self.answer(told, RELEASE, MISSING)
        self.answer(told, EDITS, NOT_READ)
        for link in (f"{WEB}/issues/335", f"{WEB}/pull/338"):
            self.need(link in told.out, f"no link to {link}", told)
        self.need(told.events("15:00:50", AGENT, "opened"), "who opened the issue, and when", told)
        self.need(told.events("16:27:20", AGENT, "#338", "opened"), "who opened the card", told)
        self.need(
            told.events("19:52:09", OWNER, "#338", "merged", CARD_MERGE[:7]), "the merge", told
        )
        for review in World(335).reviews:
            words = review["submitted_at"][11:19], review["user"]["login"], review["commit_id"][:7]
            self.need(told.events(*words), f"no line for the review {words}", told)
        times = [line[:19] for line in told.events()]
        self.need(times == sorted(times), "the events are not in order of time", told)

    def test_e2_the_change_of_342_merged_without_a_card(self):
        told = self.tell(World(342))
        self.answer(told, BUILD, MISSING)
        self.answer(told, CARD, MISSING)
        words = OWNER, "#345", "2026-12-22 20:57:54", "2654f15", "Closes #342"
        self.answer(told, MERGE, YES, *words)
        self.answer(told, RELEASE, MISSING)

    def test_e3_the_first_release_that_holds_the_change(self):
        world = World(342)
        older = world.data["commits"][20]["sha"]
        world.released("v0.8.2", "", "2026-12-23T08:00:00Z", draft=True)
        world.released("v0.8.1", older, "2026-12-23T09:00:00Z")  # newer than the merge, without it
        world.commit().released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z", by=AGENT)
        world.released("v0.10.0", LATER, "2026-12-24T10:00:00Z")
        self.answer(self.tell(world), RELEASE, YES, "v0.9.0", AGENT, "2026-12-23 10:00:00")

    def test_s1_it_only_reads_and_tells_the_same_story_twice(self):
        for issue in (335, 342):
            told, again = self.tell(World(issue)), self.tell(World(issue))
            self.need(told.reads, "it read nothing", told)
            self.need(not told.left, f"it left files behind: {told.left}", told)
            self.need(told.out == again.out, "the same records gave another story", again)


if __name__ == "__main__":
    sys.exit(gh(sys.argv[1], sys.argv[2], sys.argv[3:]))
