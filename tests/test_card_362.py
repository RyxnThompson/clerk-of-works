"""The card for issue #362 (work/362/card.md), as tests. Each marked test fails today; the marks
come off in the pull request that builds it.

The command runs as its own process, with a stand-in for `gh` first on its path. The stand-in is
this same file, run as a script: it answers reads from tests/fixtures/gates/, writes down every
request, and refuses to write. Nothing reaches the network, and nothing here imports the code under
test or another test. What is forged is forged in the test, so a reader sees it."""

import base64
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, unquote

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "tests" / "fixtures" / "gates"
REPO = "clerk-of-works-org/clerk-of-works"
WEB = f"https://github.com/{REPO}"
COMMAND = "tools.loop.story"
# The one line the build may change here, if it settles on another place for the file.
POLICY_FILE = "tools/loop/gates.toml"
OWNER, AGENT, QUEUE = "RyxnThompson", "ryxn-agent", "github-merge-queue[bot]"

# The fixed words on the card. A test reads no others.
POLICY, BUILD, CARD = "Gate policy", "Approval to build", "Card on main now"
MERGE, UPLOAD, RELEASE = "Approval to merge", "Approval to release", "Release"
GATES = {"plan": BUILD, "merge": MERGE, "release": UPLOAD}
LABELS = (POLICY, "Asked for by", BUILD, CARD, MERGE, UPLOAD, RELEASE, "Edits to its text")
USED, DECIDER, AUTHOR, PLANNER, EXACT, CHANGED, EVIDENCE = FIELDS = (
    "policy",
    "decided by",
    "written by",
    "plan approved by",
    "version approved by",
    "changed by a person",
    "rests on",
)
FAILED = "Could not read"
YES, NO, MISSING, NOT_READ, NOT_SHOWN = "yes", "no", "missing", "not read", "not shown"
PERSON, NOT_ACCEPTED, UNAPPROVED = "person", "not accepted", "was not approved"
UNMERGED, NO_APPROVAL, OWN = "not merged yet", "not approval", "merged by its author"
PRODUCTS = re.compile(r"git ?hub|pull request|\bPR\b|pypi|actions", re.IGNORECASE)

FAILURES = ("fail", "refused", "cut")  # HTTP 502; HTTP 404; half an answer, and no error
GOOD_POLICY = f"""owner = "{OWNER}"

[gates]
plan = "person"
merge = "person"
release = "person"
"""


# --- the stand-in for `gh` -------------------------------------------------------------------


class NoAnswer(Exception):
    """What `gh` says when it fails. ``unknown`` marks a read this file has no record for."""

    def __init__(self, status: int, unknown: bool = False):
        super().__init__(status)
        self.status, self.unknown = status, unknown


class GitHub:
    """GitHub's REST answers for one world: the recorded data, with a test's changes."""

    def __init__(self, world: dict):
        self.world, self.answers = world, world["answers"]
        self.main = [commit["sha"] for commit in world["commits"]]  # newest first
        self.tags = {tag["name"]: tag["commit"]["sha"] for tag in world["tags"]}

    def _pulls(self) -> list[dict]:
        found = [v for k, v in self.answers.items() if re.fullmatch(r"pulls/\d+", k)]
        return sorted(found, key=lambda pull: -pull["number"])

    def _place(self, ref: str) -> int:
        ref = re.sub(r"^(refs/)?(heads|tags)/", "", ref)
        sha = self.main[0] if ref in ("main", "HEAD") else self.tags.get(ref, ref)
        found = [at for at, full in enumerate(self.main) if len(sha) >= 7 and full.startswith(sha)]
        if not found:
            raise NoAnswer(404)
        return found[0]

    def _content(self, path: str, ref: str) -> dict:
        if ref in self.world["at"]:
            versions = [self.world["at"][ref].get(path)]
        else:
            at = self._place(ref)
            versions = self.world["contents"].get(path, [])
            versions = [one["answer"] for one in versions if at <= self._place(one["since"])]
        if not versions or versions[0] is None:
            raise NoAnswer(404)
        return versions[0]

    def _commit(self, ref: str) -> dict:
        for pull in self._pulls():
            for commit in self.answers[f"pulls/{pull['number']}/commits"]:
                if commit["sha"].startswith(ref) and len(ref) >= 7:
                    return commit
        return self.world["commits"][self._place(ref)]

    def _compare(self, base: str, head: str) -> dict:
        try:
            old, new = self._place(base), self._place(head)
        except NoAnswer:
            self._commit(base), self._commit(head)  # each is there, but one is not on main
            return {"status": "diverged", "ahead_by": 1, "behind_by": 1, "commits": []}
        states = {True: "ahead", False: "behind"}
        return {
            "status": "identical" if old == new else states[new < old],
            "ahead_by": max(old - new, 0),
            "behind_by": max(new - old, 0),
            "total_commits": max(old - new, 0),
            "merge_base_commit": self.world["commits"][max(old, new)],
            "commits": self.world["commits"][new:old][::-1],
        }

    def _runs(self, query: dict[str, str], file: str) -> dict:
        names = {"head_sha": "head_sha", "branch": "head_branch", "event": "event"}
        found = [
            run
            for run in self.world["runs"]
            if run["path"].endswith(f"/{file}") or file in ("", str(run["workflow_id"]))
            if all(run[at] == query[name] for name, at in names.items() if name in query)
        ]
        return {"total_count": len(found), "workflow_runs": found}

    def answer(self, path: str, query: dict[str, str]):
        """A dictionary, or a whole list that the caller cuts into pages."""
        if path in self.answers:
            return self.answers[path]
        if path in ("releases", "tags"):
            return self.world[path]
        if path == "":
            return {"full_name": REPO, "default_branch": "main", "html_url": WEB}
        if path == "pulls":
            state = query.get("state", "open")
            return [pull for pull in self._pulls() if state in ("all", pull["state"])]
        if path == "commits":
            found = self.world["commits"][self._place(query.get("sha", "main")) :]
            if "path" in query:
                touched = {v["since"] for v in self.world["contents"].get(query["path"], [])}
                found = [commit for commit in found if commit["sha"] in touched]
            return found
        if path == "deployments":
            wanted = {name: query[name] for name in ("sha", "ref", "environment") if name in query}
            return [one for one in self.world["deployments"] if wanted.items() <= one.items()]
        if path == "activity":  # the newest hundred at most, and `page` is ignored, as GitHub does
            branch = query.get("ref", "").removeprefix("refs/heads/")
            found = self.answers.get(f"activity/{branch}", [])
            return {"whole": found[: min(int(query.get("per_page", 30)), 100)]}
        if runs := re.fullmatch(r"actions/(?:workflows/([^/]+)/)?runs", path):
            return self._runs(query, runs[1] or "")
        return self._one(path, query)

    def _one(self, path: str, query: dict[str, str]) -> dict | list:
        """The answers that name one file, commit or branch."""
        kind, _, rest = path.partition("/")
        if kind == "contents":
            return self._content(rest, query.get("ref", "main"))
        if kind == "compare":
            return self._compare(*re.split(r"\.\.\.?", rest, maxsplit=1))
        if kind == "commits" and rest.endswith("/pulls"):
            wanted = self._commit(rest.removesuffix("/pulls"))["sha"]
            return [pull for pull in self._pulls() if pull["merge_commit_sha"] == wanted]
        if kind == "commits":
            return self._commit(rest)
        if ref := re.fullmatch(r"git/(?:refs?|matching-refs)/(heads/main|tags/.+)", path):
            at = self.main[self._place(ref[1])]
            return {"ref": f"refs/{ref[1]}", "object": {"type": "commit", "sha": at}}
        if path == "branches/main":
            return {"name": "main", "commit": self.world["commits"][0]}
        return self._numbered(path)

    def _numbered(self, path: str) -> dict:
        """The answers that name one release, run or deployment."""
        for one in self.world["releases"]:
            names = "latest", str(one["id"]), f"tags/{one['tag_name']}"
            if path in [f"releases/{name}" for name in names]:
                return one
        for name, listed in (("actions/runs", "runs"), ("deployments", "deployments")):
            for one in self.world[listed]:
                if path == f"{name}/{one['id']}":
                    return one
        raise NoAnswer(404, unknown=not path.startswith("releases/"))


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


def _page(answer: dict | list, page: int, size: int) -> tuple[dict | list, bool]:
    """One page of an answer, and whether more follow. A list may sit under a key."""
    if isinstance(answer, dict) and "whole" in answer:
        return answer["whole"], False
    key = next((k for k in ("workflow_runs",) if isinstance(answer, dict) and k in answer), "")
    items = answer[key] if key else answer
    if not isinstance(items, list):
        return answer, False
    part = items[(page - 1) * size : page * size]
    return (answer | {key: part} if key else part), len(items) > page * size


def gh(world_file: str, log: str, words: list[str]) -> int:
    """Answer one call as `gh api` does, and write down what was asked."""
    asked = _arguments(words)
    if asked["wrong"] or asked["method"] != "GET" or asked["path"].strip("/") == "graphql":
        _note(log, kind="wrong" if asked["wrong"] else "write", words=words, why=asked["wrong"])
        print(f"gh stand-in: refused: {asked['wrong'] or 'it only reads'}", file=sys.stderr)
        return 99
    world = json.loads(Path(world_file).read_text(encoding="utf-8"))
    path, _, text = asked["path"].removeprefix("https://api.github.com").lstrip("/").partition("?")
    query = dict(parse_qsl("&".join([text, *asked["field"]])))
    path = unquote(path.removeprefix(f"repos/{REPO}").strip("/"))
    other = ",".join(f"{k}={v}" for k, v in sorted(query.items()) if k not in ("page", "per_page"))
    page = int(query.get("page", 1))
    size = min(int(query.get("per_page", 30)), 100)
    pages, more = [], True
    while more:
        read = f"{path}?{other}#{page}"
        try:
            if read in world["fail"]:
                raise NoAnswer(502)
            if read in world["refused"]:
                raise NoAnswer(404)  # GitHub's answer for what an account may not see
            answer, more = _page(GitHub(world).answer(path, query), page, size)
        except NoAnswer as error:
            kind = "unknown" if error.unknown else "read"
            _note(log, kind=kind, read=read, words=words, absent=True)
            print(json.dumps(pages[0] if pages else {"message": "no", "status": error.status}))
            print(f"gh: no (HTTP {error.status})", file=sys.stderr)
            return 1
        _note(log, kind="read", read=read)
        pages.append(answer)
        if "--paginate" not in asked["flags"]:
            break
        page += 1
    if asked["flags"] & {"-i", "--include"}:
        link = f'<https://api.github.com/{path}?per_page={size}&page={page + 1}>; rel="next"'
        print("HTTP/2.0 200 OK" + (f"\nLink: {link}" if more else "") + "\n")
    if "--slurp" in asked["flags"]:
        text = json.dumps(pages)
    elif isinstance(pages[0], list):
        text = json.dumps([item for part in pages for item in part])
    else:
        text = "\n".join(map(json.dumps, pages))
    # A cut answer stops half way, and `gh` reports no error.
    print(text[: len(text) // 2] if read in world["cut"] else text)
    return 0


# --- the worlds: the recorded data, and the changes the tests make to it ------------------------


def _load(name: str) -> dict:
    return json.loads((RECORDED / f"{name}.json").read_text(encoding="utf-8"))


def _account(login: str) -> dict:
    return {"login": login, "id": 1, "type": "User"}


class World:
    """The recorded data, seen from one issue. Each method forges one thing, wherever it is held."""

    def __init__(self, issue: int, policy: str | None = GOOD_POLICY):
        self.issue = issue
        self.data = _load("repository") | dict.fromkeys(FAILURES, ())
        self.data |= {"runs": [], "deployments": []}
        self.data["releases"] = _load("release-v0.8.0")["releases"]
        self.answers = self.data["answers"] = {}
        for file in sorted(RECORDED.glob("*-[0-9]*.json")):
            if not file.name.startswith("release"):
                self.answers |= _load(file.stem)
        self.policy_commit = self.data["commits"][20]["sha"]  # an older commit than main's newest
        if policy is not None:
            coded = base64.b64encode(policy.encode()).decode()
            answer = {"path": POLICY_FILE, "type": "file", "encoding": "base64", "content": coded}
            version = {"since": self.policy_commit, "answer": answer | {"sha": "f" * 40}}
            self.data["contents"][POLICY_FILE] = [version]

    def pull(self, number: int) -> dict:
        return self.answers[f"pulls/{number}"]

    def reviews(self, number: int) -> list[dict]:
        """The pull request's reviews, and its timeline's copies of them."""
        copies = self.answers[f"issues/{number}/timeline"]
        copies = [event for event in copies if event["event"] == "reviewed"]
        return [*self.answers[f"pulls/{number}/reviews"], *copies]

    def owners(self, number: int, **changes) -> "World":
        """Change every review by the owner on one pull request."""
        for review in self.reviews(number):
            if review["user"]["login"] == OWNER:
                review.update(changes)
        return self

    def without(self, number: int, after: str = "") -> "World":
        """No review by the owner on one pull request, or none after a time."""
        for kind in (f"pulls/{number}/reviews", f"issues/{number}/timeline"):
            self.answers[kind][:] = [
                one
                for one in self.answers[kind]
                if (one.get("user") or {}).get("login") != OWNER
                or one.get("event", "reviewed") != "reviewed"
                or one["submitted_at"] <= after
            ]
        return self

    def reviewed(self, number: int, login: str, state: str, at: str, commit: str = "") -> "World":
        review = {
            "id": 9_000_000_000,
            "html_url": f"{WEB}/pull/{number}#pullrequestreview-9000000000",
            "user": _account(login),
            "state": state,
            "submitted_at": at,
            "commit_id": commit or self.pull(number)["head"]["sha"],
            "body": "LGTM",
        }
        self.answers[f"pulls/{number}/reviews"].append(review)
        copy = review | {"event": "reviewed", "state": state.lower()}
        self.answers[f"issues/{number}/timeline"].append(copy)
        return self

    def pushes(self, number: int) -> list[dict]:
        """The platform's own log of the pull request's branch, newest first."""
        return self.answers[f"activity/{self.pull(number)['head']['ref']}"]

    def policy_changed_by(self, number: int, policy: str | None, old: str = "") -> "World":
        """The pull request also changes the policy file, on main from its merge. With no policy
        it removes the file. With an old name it moves the file from there."""
        file = {"filename": POLICY_FILE, "status": "modified", "sha": "e" * 40}
        if old:
            file |= {"status": "renamed", "previous_filename": old}
            self.data["contents"][old] = self.data["contents"].pop(POLICY_FILE)
        self.answers[f"pulls/{number}/files"].append(file)
        self.pull(number)["changed_files"] += 1
        versions = self.data["contents"].setdefault(POLICY_FILE, [])
        new = None
        if policy is None:
            file["status"] = "removed"
        else:
            coded = base64.b64encode(policy.encode()).decode()
            new = {"path": POLICY_FILE, "type": "file", "encoding": "base64", "content": coded}
            new["sha"] = "e" * 40
        versions.insert(0, {"since": self.pull(number)["merge_commit_sha"], "answer": new})
        return self

    def final_commit(self, number: int) -> dict:
        head = self.pull(number)["head"]["sha"]
        commits = self.answers[f"pulls/{number}/commits"]
        return next(commit for commit in commits if commit["sha"] == head)

    def closes(self, number: int, named_at: str = "") -> "World":
        """The pull request says it closes the issue. With a time: and the issue's timeline too."""
        self.pull(number)["body"] = f"Closes #{self.issue}\n\n{self.pull(number)['body']}"
        if named_at:
            pull = self.pull(number)
            source = {"number": number, "html_url": pull["html_url"], "title": pull["title"],
                      "user": pull["user"], "pull_request": {}}  # fmt: skip
            source["pull_request"]["html_url"] = pull["html_url"]
            event = {"event": "cross-referenced", "actor": pull["user"], "created_at": named_at}
            event["source"] = {"type": "issue", "issue": source}
            self.answers[f"issues/{self.issue}/timeline"].append(event)
        return self

    def merged_by(self, number: int, login: str) -> "World":
        self.pull(number)["merged_by"] = _account(login)
        self.answers[f"issues/{number}"]["closed_by"] = _account(login)
        for event in self.answers[f"issues/{number}/timeline"]:
            if event["event"] in ("merged", "closed"):
                event["actor"] = _account(login)
        return self

    def unmerged(self, number: int) -> "World":
        """As before the merge: open, with its approval."""
        pull = self.pull(number)
        merge = pull["merge_commit_sha"]
        gone = {"state": "open", "closed_at": None, "merged_at": None}
        pull.update(gone, merged=False, merged_by=None, merge_commit_sha=None)
        self.answers[f"issues/{number}"].update(state="open", closed_at=None, closed_by=None)
        events = self.answers[f"issues/{number}/timeline"]
        later = ("merged", "closed", "head_ref_deleted")
        events[:] = [event for event in events if event["event"] not in later]
        self.data["commits"] = [one for one in self.data["commits"] if one["sha"] != merge]
        for path, versions in self.data["contents"].items():
            self.data["contents"][path] = [one for one in versions if one["since"] != merge]
        return self

    def released(self, by: str = OWNER, approver: str = OWNER) -> "World":
        """Release v0.8.0's records, three days later, as v0.9.0 of PR #358's merge."""
        made = self.pull(358)["merge_commit_sha"]
        text = (RECORDED / "release-v0.8.0.json").read_text(encoding="utf-8")
        text = text.replace("2026-12-20T", "2026-12-23T").replace("v0.8.0", "v0.9.0")
        new = json.loads(text.replace("55ecc8a8f5359ca1dbff80395f74456dda8aff26", made))
        new["releases"][0]["author"] = _account(by)
        for name, found in new.items():
            if name in ("releases", "runs", "deployments"):
                self.data[name][:0] = found
            else:
                self.answers[name] = found
        for approval in self.approvals():
            approval["user"] = _account(approver)
        self.data["tags"].insert(0, {"name": "v0.9.0", "commit": {"sha": made}})
        return self

    def approvals(self) -> list[dict]:
        return self.answers[f"actions/runs/{self.data['runs'][0]['id']}/approvals"]

    def two_days_earlier(self) -> "World":
        """Every record's times, moved from after the agents got an account to before."""
        text = json.dumps(self.data).replace("2026-12-22T", "2026-12-20T")
        self.data = json.loads(text.replace("2026-12-23T", "2026-12-21T"))
        self.answers = self.data["answers"]
        return self

    def long(self, number: int) -> "World":
        """A hundred dull reviews and events before the real ones."""
        dull = {"id": 2, "user": _account("someone"), "body": "Thanks.", "html_url": WEB,
                "state": "COMMENTED", "submitted_at": "2026-12-22T15:00:00Z",
                "commit_id": "a" * 40}  # fmt: skip
        self.answers[f"pulls/{number}/reviews"][:0] = [dull] * 100
        event = {"event": "labeled", "actor": _account("someone"), "label": {"name": "x"}}
        event["created_at"] = "2026-12-22T15:00:00Z"
        self.answers[f"issues/{number}/timeline"][:0] = [event] * 100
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

    def record(self, label: str) -> dict[str, str]:
        """The indented lines below a gate's line, by their names. A name said twice is lost."""
        at = next(at for at, line in enumerate(self.lines) if line.startswith(f"{label}:"))
        found: list[tuple[str, str]] = []
        for line in self.lines[at + 1 :]:
            if not line.startswith("  "):
                break
            name, _, value = line.strip().partition(": ")
            found.append((name, value))
        names = [name for name, _ in found]
        return {name: value for name, value in found if names.count(name) == 1}


def _run(world: World) -> Told:
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder)
        (place / "bin").mkdir()
        (place / "empty").mkdir()
        log = place / "log"
        log.touch()
        (place / "world.json").write_text(json.dumps(world.data), encoding="utf-8")
        here = str(Path(__file__).resolve())
        words = [sys.executable, "-IS", here, str(place / "world.json"), str(log)]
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

    def shape(self, told: Told) -> None:
        """Every label once, and the whole record under each gate, whatever happened."""
        self.need(told.out.strip(), "nothing was printed", told)
        for label in LABELS:
            self.need(len(told.values(label)) == 1, f"not one line '{label}:'", told)
        for label in GATES.values():
            names = set(told.record(label))
            self.need(names == set(FIELDS), f"'{label}:' lacks {set(FIELDS) - names}", told)

    def tell(self, world: World, whole: bool = True) -> Told:
        """Run the command. Whatever a test is about, the story itself must be there first."""
        told = _run(world)
        self.shape(told)
        wrong = [entry for entry in told.log if entry["kind"] != "read"]
        self.need(not wrong, f"a write, or a read the stand-in lacks: {wrong[:2]}", told)
        if whole:
            self.need(told.code == 0, "everything was read, and the exit code is not 0", told)
            self.need(not told.values(FAILED), "everything was read, and it says otherwise", told)
        return told

    def says(self, told: Told, label: str, state: str, *words: str) -> None:
        value = told.values(label)[0]
        self.need(value.startswith(state), f"'{label}:' does not say '{state}'", told)
        for word in words:
            self.need(word in value, f"'{label}:' does not name {word}", told)

    def field(self, told: Told, label: str, name: str, state: str, *words: str) -> None:
        value = told.record(label)[name]
        where = f"'{name}:' under '{label}:'"
        self.need(value.startswith(state), f"{where} does not say '{state}'", told)
        for word in words:
            self.need(word in value, f"{where} does not name {word}", told)

    def nobody(self, told: Told, label: str, *words: str) -> None:
        """No person's approval of this version is recorded."""
        self.says(told, label, MISSING, *words)
        for name in (DECIDER, EXACT, EVIDENCE):
            self.field(told, label, name, MISSING)

    def approved(self, told: Told, label: str, *words: str) -> None:
        self.says(told, label, YES, OWNER, *words)
        self.field(told, label, DECIDER, f"{PERSON} {OWNER}")
        self.field(told, label, EXACT, OWNER)
        self.field(told, label, EVIDENCE, "https://")

    def each_failed_read_is_said(self, world: World, only: str = "") -> None:
        """Fail one read at a time, in each way. Nothing may change, except to 'not read'."""
        good = self.tell(world)
        reads = [read for read in good.reads if read.endswith(only)]
        self.need(reads, f"it never read a list's next page ({only})", good)
        # One file or commit may truly be absent. An issue, a list and the policy are not.
        always = r"(issues|pulls|actions|deployments|compare)/|(releases|deployments|activity)\?|"
        always += r"commits/[0-9a-f]{40}\?|contents/"
        always += re.escape(POLICY_FILE)
        trials = [("fail", read) for read in reads] + [("cut", read) for read in reads]
        trials += [("refused", read) for read in reads if re.match(always, read)]

        def broken(trial: tuple[str, str]) -> Told:
            again = World(world.issue)
            again.data = world.data | {trial[0]: [trial[1]]}
            return _run(again)

        with ThreadPoolExecutor(8) as pool:
            for (how, read), told in zip(trials, pool.map(broken, trials), strict=True):
                read = f"{read} ({how})"
                self.shape(told)
                self.need(told.code != 0, f"{read} failed, and the exit code is 0", told)
                self.need(told.values(FAILED), f"{read} failed, and nothing says so", told)
                pairs = [(x, told.values(x)[0], good.values(x)[0]) for x in LABELS]
                for label in GATES.values():
                    now, before = told.record(label), good.record(label)
                    pairs += [(f"{label}, {name}", now[name], before[name]) for name in FIELDS]
                for name, now, before in pairs:
                    fair = now == before or now.startswith(NOT_READ)
                    self.need(fair, f"{read} failed, and '{name}' says '{now}'", told)


class NeverTests(CardCase):
    """N1 to N8."""

    @unittest.expectedFailure
    def test_n1_a_merge_is_not_an_approval(self):
        told = self.tell(World(347).without(349).without(358))
        self.nobody(told, BUILD, OWNER, NO_APPROVAL)
        self.nobody(told, MERGE, OWNER, NO_APPROVAL)
        self.says(told, CARD, "not approved")
        self.field(told, MERGE, PLANNER, MISSING)
        # He approved both, each a minute after its merge.
        world = World(347).owners(349, submitted_at="2026-12-23T00:12:46Z")
        told = self.tell(world.owners(358, submitted_at="2026-12-23T08:33:23Z"))
        self.nobody(told, BUILD, OWNER, NO_APPROVAL)
        self.nobody(told, MERGE, OWNER, NO_APPROVAL)

    @unittest.expectedFailure
    def test_n1_another_accounts_approval_is_not_the_owners(self):
        for login in (AGENT, "someone", f"{OWNER}-bot", QUEUE):
            world = World(347).without(349).without(358)
            world.reviewed(349, login, "APPROVED", "2026-12-23T00:11:40Z")
            world.reviewed(358, login, "APPROVED", "2026-12-23T08:32:03Z")
            told = self.tell(world)
            self.nobody(told, BUILD)
            self.nobody(told, MERGE)

    @unittest.expectedFailure
    def test_n1_words_and_labels_are_not_an_approval(self):
        world = World(332).without(357)
        world.reviewed(357, OWNER, "COMMENTED", "2026-12-23T09:06:00Z")  # its text: LGTM
        said = {"id": 3, "user": _account(OWNER), "body": "I approve this version.",
                "html_url": f"{WEB}/pull/357#issuecomment-3", "created_at": "2026-12-23T09:07:00Z",
                "updated_at": "2026-12-23T09:07:00Z"}  # fmt: skip
        for number in (332, 357):
            world.answers[f"issues/{number}/comments"].append(said)
            world.answers[f"issues/{number}"]["labels"].append({"name": "approved"})
        self.nobody(self.tell(world), BUILD)

    @unittest.expectedFailure
    def test_n2_an_approval_of_an_older_version_is_void(self):
        # PR #361, had he not approved again: a push had dismissed his approval of 10:29.
        world = World(359).closes(361).without(361, after="2026-12-23T10:30:00Z")
        self.nobody(self.tell(world), MERGE)
        # He approved that older commit after the newer one was pushed. Then the same, on a
        # platform that leaves the old approval standing.
        self.nobody(self.tell(world.owners(361, submitted_at="2026-12-23T10:50:00Z")), MERGE)
        self.nobody(self.tell(world.owners(361, state="APPROVED")), MERGE)

    @unittest.expectedFailure
    def test_n2_a_request_for_changes_after_the_approval_ends_it(self):
        world = World(347).reviewed(358, OWNER, "CHANGES_REQUESTED", "2026-12-23T08:32:10Z")
        told = self.tell(world)
        self.nobody(told, MERGE)
        self.field(told, MERGE, CHANGED, YES, OWNER)
        # Asked for after the merge, it changed nothing.
        world = World(347).reviewed(358, OWNER, "CHANGES_REQUESTED", "2026-12-23T08:40:00Z")
        told = self.tell(world)
        self.approved(told, MERGE)
        self.field(told, MERGE, CHANGED, NO)

    @unittest.expectedFailure
    def test_n3_each_read_that_fails_is_said(self):
        self.each_failed_read_is_said(World(347).released())

    @unittest.expectedFailure
    def test_n3_the_second_page_is_read_and_its_failure_is_said(self):
        world = World(347).long(349).long(358)
        told = self.tell(world)
        self.approved(told, BUILD, "#349", "cb2ce0f")
        self.approved(told, MERGE, "#358", "5158921")
        self.each_failed_read_is_said(world, only="#2")
        # A hundred newer pushes, so that the one that matters is not among those the log gives.
        world = World(347)
        pushes = world.pushes(358)
        pushes[:0] = [pushes[-1] | {"after": "a" * 40, "timestamp": "2026-12-23T09:00:00Z"}] * 100
        told = self.tell(world, whole=False)
        self.need(told.code != 0 and told.values(FAILED), "it says all was read", told)
        self.says(told, MERGE, NOT_READ)

    @unittest.expectedFailure
    def test_n4_only_a_person_is_accepted_and_the_rest_is_said(self):
        for gate, label in GATES.items():
            for value in ('"rules"', '"Person"', "true", '["person"]'):
                policy = GOOD_POLICY.replace(f'{gate} = "person"', f"{gate} = {value}")
                told = self.tell(World(347, policy).released())
                self.says(told, POLICY, "", gate, NOT_ACCEPTED)
                self.field(told, label, USED, "", PERSON, NOT_ACCEPTED)
                self.approved(told, label)
                for other in set(GATES.values()) - {label}:
                    self.need(NOT_ACCEPTED not in told.record(other)[USED], "a good gate", told)
        for policy, word in (
            (GOOD_POLICY + 'deploy = "person"\n', "deploy"),
            (GOOD_POLICY.replace('merge = "person"\n', ""), "merge"),
            (f'until = "2027"\n{GOOD_POLICY}', "until"),
        ):
            told = self.tell(World(347, policy))
            self.says(told, POLICY, "", word, NOT_ACCEPTED)
            self.approved(told, MERGE)

    @unittest.expectedFailure
    def test_n4_a_policy_that_cannot_be_used_approves_nothing(self):
        for policy in (
            None,
            "gates: person",
            "",
            GOOD_POLICY.replace(OWNER, AGENT),  # an account that agents use
            GOOD_POLICY.replace(OWNER, AGENT.title()),  # the same account to the platform
            GOOD_POLICY.replace(OWNER, ""),
            GOOD_POLICY.replace(f'"{OWNER}"', f'["{OWNER}", "{AGENT}"]'),
            GOOD_POLICY.partition("\n")[2],  # no owner
        ):
            told = self.tell(World(347, policy), whole=False)
            self.need(told.code != 0 and told.values(FAILED), "it says all was read", told)
            self.says(told, POLICY, NOT_READ, PERSON)
            for label in GATES.values():
                self.says(told, label, NOT_READ)
                self.field(told, label, USED, NOT_READ, PERSON)
                self.field(told, label, DECIDER, NOT_READ)

    @unittest.expectedFailure
    def test_n5_a_dismissed_approval_is_not_a_request_for_changes(self):
        world = World(359).closes(361)
        told = self.tell(world)
        self.approved(told, MERGE, "#361", "2026-12-23 10:53:32", "292c84a")
        self.field(told, MERGE, CHANGED, NO)
        # The same record, had the dismissed review been a request for changes.
        for event in world.answers["issues/361/timeline"]:
            if event["event"] == "review_dismissed":
                event["dismissed_review"]["state"] = "changes_requested"
        told = self.tell(world)
        self.approved(told, MERGE)
        self.field(told, MERGE, CHANGED, YES, OWNER, "2026-12-23 10:29:55")
        # Had no event said what it was.
        events = world.answers["issues/361/timeline"]
        events[:] = [event for event in events if event["event"] != "review_dismissed"]
        told = self.tell(world, whole=False)
        self.need(told.code != 0 and told.values(FAILED), "it says all was read", told)
        self.field(told, MERGE, CHANGED, NOT_READ)
        self.approved(told, MERGE)  # it is older than the approval, so it cannot have ended it
        world.without(361, after="2026-12-23T10:30:00Z")
        self.says(self.tell(world, whole=False), MERGE, NOT_READ)

    @unittest.expectedFailure
    def test_n6_the_owners_account_before_agents_had_their_own(self):
        world = World(347).released().two_days_earlier()
        told = self.tell(world)
        for label in GATES.values():
            self.says(told, label, NOT_SHOWN, OWNER)
            for name in (DECIDER, EXACT):
                self.field(told, label, name, NOT_SHOWN)
        self.says(told, CARD, "not approved")
        told = self.tell(World(341).two_days_earlier())
        self.field(told, BUILD, CHANGED, NOT_SHOWN)
        for minute, state in ((18, NOT_SHOWN), (19, YES)):
            world = World(347).two_days_earlier()
            world.owners(358, submitted_at=f"2026-12-21T22:{minute}:00Z")
            world.pull(358).update(merged_at="2026-12-21T22:30:00Z")
            world.pushes(358)[0]["timestamp"] = "2026-12-21T22:30:02Z"  # the branch's deletion
            self.says(self.tell(world), MERGE, state, OWNER)

    @unittest.expectedFailure
    def test_n7_an_approval_moved_to_a_newer_version_is_not_of_it(self):
        # As recorded: he approved PR #357, then pressed "Update branch", and the platform moved it.
        world = World(332)
        told = self.tell(world)
        self.nobody(told, BUILD, "#357", OWNER, "approved 0c46d23", "2026-12-23 09:05:18")
        self.says(told, BUILD, MISSING, f"a7c1dce {UNAPPROVED}")
        self.says(told, CARD, "not approved")
        # The time typed into a commit decides nothing, whether earlier or later.
        world.final_commit(357)["commit"]["committer"]["date"] = "2026-12-23T08:00:00Z"
        self.nobody(self.tell(world), BUILD, "approved 0c46d23")
        world = World(347)
        world.final_commit(358)["commit"]["committer"]["date"] = "2027-01-01T00:00:00Z"
        self.approved(self.tell(world), MERGE)
        # Pushed in the second of the approval: it cannot be shown to be the version he saw.
        world.pushes(358)[-1]["timestamp"] = "2026-12-23T08:32:02Z"
        self.says(self.tell(world), MERGE, MISSING, f"5158921 {UNAPPROVED}")
        # No push is recorded, as for a branch in another repository.
        world.pushes(358).clear()
        told = self.tell(world)
        self.says(told, MERGE, NOT_SHOWN)
        self.field(told, MERGE, EXACT, NOT_SHOWN)

    @unittest.expectedFailure
    def test_n8_a_change_to_the_policy_is_judged_by_the_policy_before_it(self):
        # PR #358, had it named another owner, who then approved it.
        taken = GOOD_POLICY.replace(OWNER, "someone")
        world = World(347).without(358).policy_changed_by(358, taken)
        world.reviewed(358, "someone", "APPROVED", "2026-12-23T08:32:03Z")
        told = self.tell(world)
        self.nobody(told, MERGE)
        self.field(told, MERGE, USED, world.policy_commit[:7], PERSON)
        # The same change, approved by the owner whom the policy named until then.
        world = World(347).policy_changed_by(358, taken)
        self.approved(self.tell(world), MERGE, "5158921")
        # The same, by moving the file, or by removing it in one change and restoring it in another.
        moved = World(347).without(358).policy_changed_by(358, taken, old="tools/loop/old.toml")
        restored = World(347).without(358).policy_changed_by(349, None)
        for world in (moved, restored.policy_changed_by(358, taken)):
            world.reviewed(358, "someone", "APPROVED", "2026-12-23T08:32:03Z")
            self.nobody(self.tell(world), MERGE)
        # The first policy ever, brought by PR #349, judges that change. The next one does not.
        world = World(347, None).policy_changed_by(349, GOOD_POLICY).policy_changed_by(358, taken)
        told = self.tell(world)
        self.approved(told, BUILD, "cb2ce0f")
        for label in (BUILD, MERGE):
            self.field(told, label, USED, world.pull(349)["merge_commit_sha"][:7], PERSON)
        # Still open, it changes nothing: the policy is main's.
        world = World(347).without(358).policy_changed_by(358, taken).unmerged(358)
        world.reviewed(358, "someone", "APPROVED", "2026-12-23T08:32:03Z")
        told = self.tell(world)
        self.says(told, POLICY, world.policy_commit[:7], OWNER)
        self.nobody(told, MERGE)


class RecordTests(CardCase):
    """E1 to E6, S1 and S2."""

    @unittest.expectedFailure
    def test_e1_the_whole_record_of_347(self):
        world = World(347)
        told = self.tell(world)
        self.approved(told, BUILD, "#349", "cb2ce0f")
        self.approved(told, MERGE, "#358", "2026-12-23 08:32:02", "5158921")
        self.says(told, CARD, "as approved")
        self.says(told, POLICY, world.policy_commit[:7], OWNER)
        for label in GATES.values():
            self.field(told, label, USED, world.policy_commit[:7], PERSON)
            self.field(told, label, PLANNER, OWNER)
            self.field(told, label, CHANGED, NO)
        for label, review in ((BUILD, "pullrequestreview-6470886516"), (MERGE, "-6475809129")):
            self.field(told, label, AUTHOR, AGENT)
            self.field(told, label, EVIDENCE, "https://", review)
        self.nobody(told, UPLOAD)

    @unittest.expectedFailure
    def test_e2_he_asked_for_changes_then_approved_and_then_updated_the_branch(self):
        told = self.tell(World(341))
        self.nobody(told, BUILD, "#348", "approved 675112c", "2026-12-23 09:15:38")
        self.says(told, BUILD, MISSING, f"e7edceb {UNAPPROVED}")
        self.field(told, BUILD, CHANGED, YES, OWNER, "2026-12-22 23:42:29")
        # A second version of the card, open and not approved, does not hide the merged one.
        world = World(341).without(349).unmerged(349).closes(349, "2026-12-23T13:30:08Z")
        for file in world.answers["pulls/349/files"]:
            file["filename"] = file["filename"].replace("work/347/", "work/341/")
        told = self.tell(world)
        self.nobody(told, BUILD, "#348", "approved 675112c")
        self.field(told, BUILD, CHANGED, YES, OWNER)

    @unittest.expectedFailure
    def test_e3_his_own_change_merged_with_no_review(self):
        told = self.tell(World(280).closes(353, named_at="2026-12-22T22:30:43Z"))
        self.nobody(told, MERGE, "#353", OWN, NO_APPROVAL)
        self.field(told, MERGE, AUTHOR, OWNER)

    @unittest.expectedFailure
    def test_e4_a_merge_queue_merged_what_he_approved(self):
        told = self.tell(World(347).merged_by(349, QUEUE).merged_by(358, QUEUE))
        self.approved(told, BUILD, "#349")
        self.approved(told, MERGE, "#358", "5158921")
        self.says(told, CARD, "as approved")

    @unittest.expectedFailure
    def test_e5_a_release_whose_upload_he_approved(self):
        for by in (OWNER, AGENT):  # who made the release is not who decided it
            told = self.tell(World(347).released(by=by))
            self.approved(told, UPLOAD, "v0.9.0", "2026-12-23 12:43:35", "66a9074")
            self.field(told, UPLOAD, AUTHOR, by)
            self.field(told, UPLOAD, PLANNER, OWNER)
            self.field(told, UPLOAD, EVIDENCE, "https://", "/actions/runs/")
            self.says(told, RELEASE, YES, "v0.9.0", by)

    @unittest.expectedFailure
    def test_e5_a_release_nobody_authorised_approved(self):
        def refused(world: World) -> None:
            world.approvals()[0]["state"] = "rejected"

        def elsewhere(world: World) -> None:
            world.approvals()[0]["environments"][0]["name"] = "github-pages"

        def another_run(world: World) -> None:
            world.data["runs"][0]["path"] = ".github/workflows/docs.yml"

        def none(world: World) -> None:
            world.approvals().clear()

        for forge in (refused, elsewhere, another_run, none):
            world = World(347).released()
            forge(world)
            told = self.tell(world)
            self.nobody(told, UPLOAD, "v0.9.0")
            self.says(told, RELEASE, YES, "v0.9.0")
        for login in (AGENT, "someone"):
            told = self.tell(World(347).released(approver=login))
            self.nobody(told, UPLOAD, "v0.9.0")

    @unittest.expectedFailure
    def test_e6_approved_and_not_merged_yet(self):
        told = self.tell(World(347).unmerged(349))
        self.approved(told, BUILD, "#349", "cb2ce0f", UNMERGED)
        self.says(told, CARD, MISSING)
        told = self.tell(World(347).unmerged(358))
        self.approved(told, MERGE, "#358", "5158921", UNMERGED)
        self.says(told, RELEASE, MISSING)

    @unittest.expectedFailure
    def test_s1_it_only_reads_and_names_no_product_and_tells_the_same_twice(self):
        for world in (World(347).released(), World(332), World(359).closes(361)):
            told, again = self.tell(world), self.tell(world)
            self.need(told.reads and not told.left, f"it left files behind: {told.left}", told)
            self.need(told.out == again.out, "the same records gave another story", again)
            for label in GATES.values():
                for name, value in told.record(label).items():
                    named = name != EVIDENCE and PRODUCTS.search(f"{name}: {value}")
                    self.need(not named, f"'{name}:' names a product: {value}", told)

    @unittest.expectedFailure
    def test_s2_the_committed_policy_gives_every_gate_to_a_person(self):
        file = ROOT / POLICY_FILE
        self.need(file.is_file(), f"there is no {POLICY_FILE}")
        told = self.tell(World(347, file.read_text(encoding="utf-8")).released())
        self.need(NOT_ACCEPTED not in told.values(POLICY)[0], "the file has a wrong value", told)
        for label in GATES.values():
            self.approved(told, label)


class ChallengerTests(CardCase):
    """Asked for by the challenger in rounds 0 and 2."""

    @unittest.expectedFailure
    def test_n2_a_dismissed_approval_of_the_final_commit_is_void(self):
        # PR #361, had the approval that was dismissed been of the final commit, with none after it.
        world = World(359).closes(361).without(361, after="2026-12-23T10:30:00Z")
        head = world.pull(361)["head"]["sha"]
        world.owners(361, commit_id=head, submitted_at="2026-12-23T10:50:00Z")
        self.nobody(self.tell(world), MERGE)

    @unittest.expectedFailure
    def test_n2_a_request_for_changes_that_someone_dismissed_still_ends_the_approval(self):
        # He approved PR #358, then asked for changes, and the agents' account dismissed that.
        world = World(347).reviewed(358, OWNER, "DISMISSED", "2026-12-23T08:32:10Z")
        was = {"state": "changes_requested", "review_id": 9_000_000_000, "dismissal_message": "no"}
        event = {"event": "review_dismissed", "actor": _account(AGENT), "dismissed_review": was,
                 "created_at": "2026-12-23T08:32:15Z"}  # fmt: skip
        world.answers["issues/358/timeline"].append(event)
        told = self.tell(world)
        self.nobody(told, MERGE)
        self.field(told, MERGE, CHANGED, YES, OWNER)

    @unittest.expectedFailure
    def test_n7_the_final_commit_was_put_back_after_he_approved_another(self):
        # PR #358, had another commit been on its branch when he approved, and the final one put
        # back eight seconds later. The final commit did reach the branch before the approval.
        world = World(347)
        pushes = world.pushes(358)
        made = pushes[-1]
        other = made | {"activity_type": "force_push", "before": made["after"], "after": "d" * 40,
                        "timestamp": "2026-12-23T08:00:00Z"}  # fmt: skip
        back = other | {"before": "d" * 40, "after": made["after"],
                        "timestamp": "2026-12-23T08:32:10Z"}  # fmt: skip
        pushes[1:1] = [back, other]
        self.says(self.tell(world), MERGE, MISSING, "approved ddddddd", f"5158921 {UNAPPROVED}")

    @unittest.expectedFailure
    def test_n1_an_approval_in_the_second_of_the_merge_is_too_late(self):
        # PR #358, had he approved it in the second it was merged, 08:32:23.
        world = World(347).owners(358, submitted_at="2026-12-23T08:32:23Z")
        self.nobody(self.tell(world), MERGE, OWNER, NO_APPROVAL)

    @unittest.expectedFailure
    def test_n1_a_later_change_merged_with_no_approval_is_not_covered_by_an_older_one(self):
        # Issue #280, had two changes closed it: PR #358, which he approved, and his own PR #353.
        world = World(280).closes(353, named_at="2026-12-22T22:30:43Z")
        world.closes(358, named_at="2026-12-23T01:10:00Z")
        told = self.tell(world)
        self.says(told, MERGE, MISSING, "#353", NO_APPROVAL)

    @unittest.expectedFailure
    def test_e5_refusing_the_upload_is_a_change_by_a_person(self):
        world = World(347).released()
        world.approvals()[0]["state"] = "rejected"
        told = self.tell(world)
        self.nobody(told, UPLOAD, "v0.9.0")
        self.field(told, UPLOAD, CHANGED, YES, OWNER)


if __name__ == "__main__":
    sys.exit(gh(sys.argv[1], sys.argv[2], sys.argv[3:]))
