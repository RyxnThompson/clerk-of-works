"""The card for issue #372 (work/372/card.md), as tests. Each marked test fails today because there
is no `tools.loop.tokens`; the marks come off in the pull request that builds it.

The command runs as its own process, in a made-up home folder that holds a session's files, with a
stand-in for `gh` first on its path. The stand-in is this same file: it answers from a small
made-up GitHub, writes down every request, and keeps what is written. Nothing reaches the network,
and nothing here imports the code under test. The files have the form that Claude Code 2.1.358
wrote on 24 December 2026, with made-up numbers."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qsl

ROOT = Path(__file__).resolve().parents[1]
REPO = "clerk-of-works-org/clerk-of-works"
AGENT, OUTSIDER = "ryxn-agent", "someone-else"
ISSUE, OLD_CARD, CARD, BUILD, LATER_BUILD = 372, 390, 404, 410, 415
OPENED, REVIEWED = "2026-12-24T12:00:00Z", "2026-12-24T14:00:00Z"
EARLY, LATE = "2026-12-24T11:00:30.123Z", "2026-12-24T15:00:30.123Z"

# The fixed words on the card. A test reads no others.
RECORDED, WOULD, NOT = "recorded: https://", "would record:", "not recorded: "
NO_SESSION, NO_NUMBERS = NOT + "no session", NOT + "no numbers"
NO_READ, NO_WRITE = NOT + "could not read GitHub", NOT + "could not write to GitHub"
MISSING, PART, UNKNOWN = "not recorded", "part not recorded", "unknown-model"
RECORD, TABLE = "<!-- loop-tokens -->", "<!-- loop-tokens-table -->"
HEAD = "| Phase | Model | Input | Cache write | Cache read | Output | As of (UTC) |"
KINDS = ("input", "cache-write", "cache-read", "output")
OPUS, FABLE, HAIKU = "claude-opus-5-6", "claude-fable-5-2", "claude-haiku-5-5"
ONE, TWO, OTHER = (f"{n}a950dde-ff1f-5d47-a610-41e409056836" for n in (1, 2, 3))
PRIVATE_TEXT = "-".join(("made", "up", "words"))  # what must never come out, built as it runs

posix_only = unittest.skipIf(os.name == "nt", "the stand-in for gh is a script; loops run on Linux")
until_built = unittest.expectedFailure


# --- the stand-in for `gh` -------------------------------------------------------------------


def stand_in(world_file: str, arguments: list[str]) -> int:
    """Answer one `gh api` call from the world in this file, and keep what is written there."""
    file = Path(world_file)
    world = json.loads(file.read_text(encoding="utf-8"))
    data = json.loads(sys.stdin.read()) if "--input" in arguments else None
    world["asked"].append([arguments, data])
    words = [word for word in arguments[1:] if word not in ("--input", "-", "--method")]
    method = words.pop(0) if "--method" in arguments else "GET"
    path, _, query = words[0].partition("?")
    path = path.removeprefix(f"repos/{REPO}/")
    if world["fails"] == "SLOW":
        time.sleep(300)
    if world["fails"] == method or (world["fails"] == "WRITE" and method != "GET"):
        answer = None
    elif method == "GET":
        answer = read(world, path, dict(parse_qsl(query)))
    else:
        answer = write(world, method, path, data["body"])
    file.write_text(json.dumps(world), encoding="utf-8")
    if answer is None:
        print(f"gh: {PRIVATE_TEXT} (HTTP 502)", file=sys.stderr)
        return 1
    print(json.dumps(answer))
    return 0


def read(world: dict, path: str, query: dict):
    if found := re.fullmatch(r"pulls/(\d+)", path):
        opened = PRIVATE_TEXT if world["fails"] == "ODD" else OPENED
        return {"number": int(found[1]), "created_at": opened, "user": {"login": AGENT}}
    if found := re.fullmatch(r"(issues|pulls)/(\d+)/(comments|reviews)", path):
        number = int(found[2])
        kept = world["reviews"] if found[3] == "reviews" else world["comments"]
        items = [one for one in kept if one["number"] == number]
        size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
        return items[size * (page - 1) : size * page]
    return None


def write(world: dict, method: str, path: str, body: str):
    if method == "PATCH" and (found := re.fullmatch(r"issues/comments/(\d+)", path)):
        one = next(one for one in world["comments"] if one["id"] == int(found[1]))
        return one | {"body": one.update(body=body) or body}
    if method == "POST" and (found := re.fullmatch(r"issues/(\d+)/comments", path)):
        return comment(world, int(found[1]), body)
    return None


def comment(world: dict, number: int, body: str, by: str = AGENT) -> dict:
    made = 1000 + len(world["comments"])
    one = {"id": made, "number": number, "body": body, "user": {"login": by}}
    one |= {"created_at": OPENED, "updated_at": OPENED}
    one["html_url"] = f"https://github.com/{REPO}/issues/{number}#issuecomment-{made}"
    one["issue_url"] = f"https://api.github.com/repos/{REPO}/issues/{number}"
    world["comments"].append(one)
    return one


# --- a session's files -------------------------------------------------------------------------


def answer(name, numbers=(1, 20, 300, 4), model=OPUS, at=EARLY, **more) -> dict:
    """One line of a session's file: part of a model's answer, with the numbers of all of it."""
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    usage = dict(zip((*keys, "output_tokens"), numbers, strict=True))
    usage["iterations"] = [{"type": "message", **usage}]
    message = {"id": name, "model": model, "role": "assistant", "usage": usage, "content": []}
    return {"type": "assistant", "timestamp": at, "sessionId": ONE, "message": message} | more


TYPED = {"type": "user", "timestamp": EARLY, "message": {"role": "user", "content": PRIVATE_TEXT}}


class CardTest(unittest.TestCase):
    """One made-up home folder and GitHub for each test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.world_file = self.home / "world.json"
        self.fresh()
        self.code = ROOT
        tools = self.home / "bin"
        tools.mkdir()
        words = [sys.executable, str(Path(__file__).resolve()), str(self.world_file)]
        gh = tools / "gh"
        gh.write_text(f'#!/bin/sh\nexec {shlex.join(words)} "$@"\n', encoding="utf-8")
        gh.chmod(0o755)

    def fresh(self, fails: str = "") -> None:
        self.keep({"comments": [], "reviews": [], "asked": [], "fails": fails})

    def keep(self, world: dict) -> None:
        self.world_file.write_text(json.dumps(world), encoding="utf-8")

    def world(self) -> dict:
        return json.loads(self.world_file.read_text(encoding="utf-8"))

    def session(self, *lines, name: str = ONE, agents: dict | None = None, end: str = "\n") -> Path:
        """Write a session's file, and those of its sub-agents, in place of what was there."""
        folder = self.home / ".claude" / "projects" / "-home-user-clerk"
        for file, kept in {f"{name}.jsonl": lines, **(agents or {})}.items():
            path = folder / (file if file.startswith(name) else f"{name}/subagents/{file}")
            path.parent.mkdir(parents=True, exist_ok=True)
            text = "\n".join(one if isinstance(one, str) else json.dumps(one) for one in kept)
            path.write_text(text + end, encoding="utf-8")
        return folder

    def forget(self) -> None:
        """Another machine: none of the files."""
        for file in sorted((self.home / ".claude").rglob("*"), reverse=True):
            file.rmdir() if file.is_dir() else file.unlink()

    def run_it(
        self, phase="build", pull=BUILD, session=ONE, post=True, path="", more=(), **extra
    ) -> str:
        words = ["--issue", str(ISSUE), "--pull", str(pull), "--phase", phase, *more]
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "PYTHON"))}
        kept |= {"HOME": str(self.home), "PYTHONPATH": f"{self.code}{os.pathsep}{ROOT / 'src'}"}
        kept["PATH"] = path or f"{self.home / 'bin'}{os.pathsep}{os.environ['PATH']}"
        kept |= extra
        if session:
            kept["CLAUDE_CODE_SESSION_ID"] = session
        done = subprocess.run(
            [sys.executable, "-m", "tools.loop.tokens", *words, *(["--post"] if post else [])],
            cwd=self.code, env=kept, capture_output=True, text=True, timeout=100,
        )  # fmt: skip
        self.assertNotIn("No module named", done.stderr, "card N1 to N3: the command is not built")
        self.assertEqual(done.returncode, 0, f"card N3: it always exits 0\n{done.stderr}")
        self.assertEqual(done.stderr, "", "card N2: it writes no error text")
        self.said = done.stdout
        return done.stdout.partition("\n")[0]

    def written(self, marker: str, number: int) -> list[str]:
        return [
            one["body"]
            for one in self.world()["comments"]
            if one["number"] == number and one["body"].startswith(marker)
        ]

    def record(self, at: int = -1) -> dict:
        """The fields of one record on the issue."""
        body = self.written(RECORD, ISSUE)[at]
        block = body.partition("```loop-tokens\n")[2].partition("\n```")[0]
        return dict(line.split(": ", 1) for line in block.splitlines())

    def rows(self, pull: int = BUILD) -> dict[tuple[str, str], list[str]]:
        """The table on a pull request: its cells after the model, by phase and model."""
        body, *copies = self.written(TABLE, pull)
        self.assertTrue(all(copy == body for copy in copies), "card, The table: no stale copy")
        lines = [line for line in body.splitlines() if line.startswith("|")]
        self.assertEqual(lines[0], HEAD, "card, The table")
        cells = [[c.strip() for c in line.strip("|").split("|")] for line in lines[2:]]
        self.assertTrue(all(all(row) for row in cells), "card N1: no cell is blank")
        return {(row[0], row[1]): row[2:] for row in cells}

    def assert_counts(self, wanted: dict, record: dict, why: str) -> None:
        found = {key: value for key, value in record.items() if "=" in value}
        lines = {
            model: " ".join(f"{k}={n}" for k, n in zip(KINDS, numbers, strict=True))
            for model, numbers in wanted.items()
        }
        self.assertEqual(found, lines, why)

    # --- the count -------------------------------------------------------------------------

    @until_built
    @posix_only
    def test_count_four_numbers_for_each_model_and_each_answer_once(self):
        first = answer("m1", (2, 10, 100, 1))
        last = answer("m1", (2, 10, 100, 50))
        cases = {
            "an answer on several lines, the full count last": [first, last, last],
            "the full count not last": [last, first],
        }
        for name, lines in cases.items():
            with self.subTest(name):
                self.fresh()
                self.session(TYPED, *lines, answer("m2", (3, 0, 200, 7)))
                self.assertTrue(self.run_it().startswith(RECORDED), "card, The command")
                self.assert_counts({OPUS: (5, 10, 300, 57)}, self.record(), "card, The count")
                self.assertEqual(self.record()["complete"], "yes")
                self.assertEqual(self.record()["from"], "2026-12-24T11:00Z")
                cells = self.rows()["Build", OPUS]
                self.assertEqual(cells[:4], ["5", "10", "300", "57"], "card, The table")

    @until_built
    @posix_only
    def test_count_sub_agents_and_never_another_session(self):
        agents = {
            "agent-a.jsonl": [answer("s1", (6, 62743, 122668, 402), HAIKU), answer("m1")],
            "workflows/w/agent-b.jsonl": [answer("s2", (1, 1, 1, 1), f"{HAIKU}-20261001")],
        }
        nothing = answer("m9", (0, 0, 0, 0), "<synthetic>")
        self.session(answer("m1"), nothing, answer("m2", model="maker/other"), agents=agents)
        self.session(answer("x1", (9, 9, 9, 9), FABLE), name=OTHER)
        self.run_it()
        wanted = {OPUS: (1, 20, 300, 4), HAIKU: (7, 62744, 122669, 403), UNKNOWN: (1, 20, 300, 4)}
        self.assert_counts(wanted, self.record(), "card, The count")
        self.assertEqual(self.record()["complete"], "yes")
        self.assertEqual(self.rows()["Build", HAIKU][:4], ["7", "62,744", "122,669", "403"])

    # --- N1: a missing number never reads as none, or as cheap ------------------------------

    @until_built
    @posix_only
    def test_n1_no_number_says_not_recorded_and_never_nought(self):
        cases = {
            "another maker's agent": ("", [answer("m1")], NO_SESSION),
            "an id that is a path": (f"../{ONE}", [answer("m1")], NO_SESSION),
            "no file": (TWO, [answer("m1")], NO_NUMBERS),
            "a file with no numbers in it": (ONE, [TYPED], NO_NUMBERS),
            "only noughts": (ONE, [answer("m1", (0, 0, 0, 0))], NO_NUMBERS),
        }
        for name, (session, lines, said) in cases.items():
            with self.subTest(name):
                self.fresh()
                self.session(*lines)
                self.assertEqual(self.run_it(session=session), said, "card, The command")
                self.assertEqual(self.record()["complete"], "none", "card, The record")
                self.assert_counts({}, self.record(), "card N1")
                phases = ("Plan", "Plan review", "Build", "Build review")
                wanted = {(phase, MISSING): [MISSING] * 5 for phase in phases}
                self.assertEqual(self.rows(), wanted, "card N1")

    @until_built
    @posix_only
    def test_n1_what_could_not_be_counted_says_part_not_recorded(self):
        odd = answer("m2")
        odd["message"]["usage"]["iterations"].append({"type": "advisor_message"})
        nameless, short = answer("m3"), answer("m4")
        del nameless["message"]["id"], short["message"]["usage"]["cache_read_input_tokens"]
        ahead = answer("m8", at="0001-01-01T00:00:00+23:00")
        cut = {"type": "system", "subtype": "compact_boundary", "timestamp": EARLY}
        broken = json.dumps(answer("m5"))[:-9]
        cases = {
            "a broken line": broken,
            "a step the total leaves out": odd,
            "an answer with no id": nameless,
            "a number missing": short,
            "a number below nought": answer("m6", (-1, 2, 3, 4)),
            "a number that is text": answer("m7", ("5", 2, 3, 4)),
            "a number that is true": answer("m7", (True, 2, 3, 4)),
            "a number that is not whole": answer("m7", (5.7, 2, 3, 4)),
            "no time": answer("m8", at=None),
            "a time that is no time": answer("m8", at="yesterday"),
            "a time out of range": ahead,
            "a session that was summarised": cut,
        }
        for name, line in cases.items():
            with self.subTest(name):
                self.fresh()
                self.session(answer("m1"), line)
                self.run_it()
                self.assertEqual(self.record()["complete"], "part", "card N1")
                self.assertIn(PART, self.rows()["Build", OPUS][4], "card N1")
        with self.subTest("a sub-agent's file that cannot be opened"):
            self.fresh()
            folder = self.session(answer("m1"))
            (folder / ONE / "subagents" / "agent-a.jsonl").mkdir(parents=True)
            self.run_it()
            self.assertEqual(self.record()["complete"], "part", "card N1")
        with self.subTest("only sub-agents' files"):
            self.forget()
            self.fresh()
            folder = self.session(agents={"agent-a.jsonl": [answer("m1")]})
            (folder / f"{ONE}.jsonl").unlink()
            self.run_it()
            self.assertEqual(self.record()["complete"], "part", "card N1")
        with self.subTest("only the last line, still being written, is no gap"):
            self.forget()
            self.fresh()
            self.session(answer("m1"), broken, end="")
            self.run_it()
            self.assertEqual(self.record()["complete"], "yes", "card, The count")

    @until_built
    @posix_only
    def test_n1_a_second_session_never_replaces_the_first_and_looks_whole(self):
        self.session(answer("m1", (1, 20, 300, 4)))
        self.run_it()
        self.forget()
        self.session(answer("m2", (2, 30, 400, 5), at=LATE), name=TWO)
        self.run_it(session=TWO)
        cells = self.rows()["Build", OPUS]
        self.assertEqual(cells[:4], ["3", "50", "700", "9"], "card N1: two sessions are added")
        self.assertIn(PART, cells[4], "card N1")
        with self.subTest("the second carries the first one's answers"):
            self.fresh()
            self.session(answer("m1"))
            self.run_it()
            self.session(answer("m1"), answer("m2", (1, 1, 1, 1)), name=TWO)
            self.run_it(session=TWO)
            cells = self.rows()["Build", OPUS]
            self.assertEqual(cells[:4], ["2", "21", "301", "5"], "card, The table: same `from`")
            self.assertIn(PART, cells[4], "card N1")
            self.session(answer("m2", (2, 30, 400, 5), at=LATE), name=TWO)
        with self.subTest("the first left no record"):
            self.fresh()
            self.run_it(session=TWO)
            self.assertIn(PART, self.rows()["Build", OPUS][4], "card N1: begun after it opened")
        for at, part in ((LATE, True), ("2026-12-24T13:00:00Z", False)):
            with self.subTest("a reviewer, by the first review", at=at):
                self.fresh()
                world = self.world()
                body = "```loop-review\nverdict: changes\n```"
                review = {"number": BUILD, "body": body, "submitted_at": REVIEWED}
                review |= {"commit_id": "a" * 40, "state": "COMMENTED", "html_url": ""}
                early = review | {"submitted_at": OPENED, "user": {"login": OUTSIDER}, "id": 1}
                world["reviews"] = [early, review | {"user": {"login": AGENT}, "id": 2}]
                self.keep(world)
                self.session(answer("m2", at=at), name=TWO)
                self.run_it("build-review", session=TWO)
                self.assertEqual(PART in self.rows()["Build review", OPUS][4], part, "card N1")

    @until_built
    @posix_only
    def test_n1_the_same_session_never_goes_down(self):
        full = answer("m1", (10, 200, 3000, 40))
        cases = {
            "its files are gone": ([], (10, 200, 3000, 40), "yes"),
            "only the newer part is left": (
                [answer("m2", (11, 5, 5, 5), at=LATE)],
                (11, 200, 3000, 40),
                "part",
            ),
            "a later start alone": (
                [answer("m2", (10, 200, 3000, 40), at="2026-12-24T11:30:00Z")],
                (10, 200, 3000, 40),
                "part",
            ),
            "fewer than before": ([answer("m1", (10, 200, 5, 40))], (10, 200, 3000, 40), "part"),
        }
        for name, (lines, wanted, complete) in cases.items():
            with self.subTest(name):
                self.forget() if (self.home / ".claude").exists() else None
                self.fresh()
                self.session(full)
                self.run_it()
                self.forget()
                self.session(*lines) if lines else None
                self.run_it()
                self.assert_counts({OPUS: wanted}, self.record(), "card, The record")
                self.assertEqual(self.record()["complete"], complete, "card, The record")
        self.fresh()
        self.session(full, "{")
        self.run_it()
        self.session(full)
        self.run_it()
        self.assertEqual(self.record()["complete"], "part", "card, The record: part stays part")
        with self.subTest("a model that was put on the list since"):
            self.fresh()
            self.session(full)
            self.run_it()
            world = self.world()
            for one in world["comments"]:
                one["body"] = one["body"].replace(f"\n{OPUS}: ", f"\n{UNKNOWN}: ")
            self.keep(world)
            self.run_it()
            self.assert_counts({OPUS: (10, 200, 3000, 40)}, self.record(), "card, The record")
            self.assertEqual(self.record()["complete"], "part", "card, The record")

    # --- N2: only counts leave the machine ---------------------------------------------------

    @until_built
    @posix_only
    def test_n2_no_text_from_the_files_comes_out(self):
        name = f"[{PRIVATE_TEXT}](https://example.invalid)|`x`"
        poisoned = answer(f"m-{PRIVATE_TEXT}", model=name, cwd=PRIVATE_TEXT, gitBranch=PRIVATE_TEXT)
        poisoned["message"]["content"] = [{"type": "text", "text": PRIVATE_TEXT}]
        for key in ("input_tokens", "service_tier"):
            bad = answer("m2")
            bad["message"]["usage"][key] = PRIVATE_TEXT
            when = answer("m3", at=PRIVATE_TEXT)
            listed = answer("m4", model=[PRIVATE_TEXT])
            deep = "[" * 100_000 + PRIVATE_TEXT
            lines = [poisoned, bad, when, listed, f'{{"type": {PRIVATE_TEXT}', deep, [PRIVATE_TEXT]]
            for fails, post in (
                ("", True),
                ("", False),
                ("GET", True),
                ("WRITE", True),
                ("ODD", True),
            ):
                with self.subTest(key=key, fails=fails, post=post):
                    self.fresh(fails)
                    self.session(*lines, agents={f"{PRIVATE_TEXT}.jsonl": [f"{PRIVATE_TEXT}\n"]})
                    self.run_it(post=post)
                    out = self.said + json.dumps([self.world()["asked"], self.world()["comments"]])
                    for text in (PRIVATE_TEXT, "example.invalid", ONE, "Traceback"):
                        self.assertNotIn(text, out, "card N2")
                    if not fails and post:
                        self.assertIn(UNKNOWN, self.record(), "card N2")

    # --- N3: a failed count never stops a loop ------------------------------------------------

    @until_built
    @posix_only
    def test_n3_every_failure_exits_0_and_writes_nothing_wrong(self):
        self.session(answer("m1"))
        cases = {
            "no gh": ({"path": str(self.home / "empty")}, "", NO_READ),
            "GitHub does not answer": ({}, "GET", NO_READ),
            "GitHub answers oddly": ({}, "ODD", NOT),
            "GitHub takes no writes": ({}, "WRITE", NO_WRITE),
            "wrong arguments": ({"more": ["--round", "x"]}, "", NOT),
            "a phase there is not": ({"phase": "deploy"}, "", NOT),
        }
        for name, (how, fails, said) in cases.items():
            with self.subTest(name):
                self.fresh(fails)
                self.assertTrue(self.run_it(**how).startswith(said), f"card N3: {self.said}")
                self.assertEqual(self.world()["comments"], [], "card N3")
        with self.subTest("gh hangs"):
            self.fresh("SLOW")
            self.code = self.home / "code"
            shutil.copytree(ROOT / "tools", self.code / "tools")
            file = self.code / "tools" / "loop" / "tokens.toml"
            text = file.read_text(encoding="utf-8")
            self.assertIn("\nseconds = 60\n", text, "card N3: the time limit is a setting")
            file.write_text(text.replace("seconds = 60", "seconds = 2"), encoding="utf-8")
            started = time.monotonic()
            self.assertEqual(self.run_it(), NO_READ, "card N3")
            self.assertLess(time.monotonic() - started, 12, "card N3: it gives up in time")
            self.code = ROOT
        with self.subTest("without --post"):
            self.fresh()
            self.assertEqual(self.run_it(post=False), WOULD, "card, The command")
            self.assertIn(HEAD, self.said, "card, The command")
            self.assertEqual(self.world()["comments"], [], "card, The command")

    # --- the record and the table --------------------------------------------------------------

    @until_built
    @posix_only
    def test_table_shows_the_plan_and_counts_nothing_twice(self):
        for phase, name, model, pull in (
            ("plan", ONE, OPUS, CARD),
            ("plan-review", TWO, FABLE, CARD),
            ("build", OTHER, OPUS, BUILD),
        ):
            self.session(answer("m1", model=model), name=name)
            self.run_it(phase, pull, name)
        self.assertEqual({phase for phase, _ in self.rows(CARD)}, {"Plan", "Plan review"})
        self.session(answer("m1"), answer("m2"), name=OTHER)  # a second round
        self.run_it(session=OTHER)
        plan, review = f"Plan (#{CARD})", f"Plan review (#{CARD})"
        self.session(answer("m1"), name=TWO)
        self.run_it("plan", OLD_CARD, TWO)
        self.run_it(session=OTHER)
        rows = self.rows()
        self.assertEqual(
            {where: cells[:4] for where, cells in rows.items()},
            {
                (plan, OPUS): ["1", "20", "300", "4"],
                (review, FABLE): ["1", "20", "300", "4"],
                (f"Plan (#{OLD_CARD})", OPUS): ["1", "20", "300", "4"],
                (f"Plan review (#{OLD_CARD})", MISSING): [MISSING] * 4,
                ("Build", OPUS): ["2", "40", "600", "8"],
                ("Build review", MISSING): [MISSING] * 4,
            },
            "card, The table",
        )
        said = [cells[4] for cells in rows.values()]
        self.assertFalse(any(PART in one for one in said), "card, The table")
        self.assertRegex(rows["Build", OPUS][4], r"^[0-9]{1,2} [A-Z][a-z]{2} [0-9]{2}:[0-9]{2}$")
        self.assertEqual(len(self.written(RECORD, ISSUE)), 4, "card, The record: one a session")
        self.run_it(pull=LATER_BUILD, session=OTHER)  # one session, two builds
        rows = self.rows(LATER_BUILD)
        self.assertIn(f"includes #{BUILD}", rows["Build", OPUS][4], "card, The table")
        self.assertIn((plan, OPUS), rows, "card, The table")
        self.run_it("plan", CARD, OTHER)
        self.assertIn(f"includes #{BUILD}", self.rows(CARD)["Plan", OPUS][4], "card, The table")
        self.run_it("plan-review", CARD, OTHER)
        self.assertIn("includes Plan", self.rows(CARD)["Plan review", OPUS][4], "card, The table")

    @until_built
    @posix_only
    def test_table_takes_only_the_loops_records_and_says_when_one_is_unreadable(self):
        self.session(answer("m1"))
        self.run_it("plan", CARD)
        (good,) = self.written(RECORD, ISSUE)
        self.fresh()
        world = self.world()
        for _ in range(120):  # so that the newest are on a second page
            comment(world, ISSUE, "words")
        comment(world, ISSUE, good.replace("input=1 ", "input=77 "), OUTSIDER)
        self.keep(world)
        self.session(answer("m1"), name=TWO)
        self.run_it(session=TWO)
        self.assertIn(("Plan", MISSING), self.rows(), "card, The record: only the loop's count")
        comment(world, ISSUE, good)
        comment(world, ISSUE, good.replace("input=1 ", f"input={PRIVATE_TEXT} "))
        self.keep(world)
        self.run_it(session=TWO)
        self.assertIn(PART, self.rows()["Build", OPUS][4], "card, The record: any phase's")
        plan = self.rows()[f"Plan (#{CARD})", OPUS]
        self.assertEqual(plan[:4], ["1", "20", "300", "4"], "card, The record")
        self.assertIn(PART, plan[4], "card, The record: an unreadable one may be anyone's")
        table = self.written(TABLE, BUILD)[0]
        for _ in range(120):
            comment(world, BUILD, "words")
        for _ in range(2):  # two that were first posted at the same moment, on a second page
            comment(world, BUILD, table.replace("20", "19"))
        self.keep(world)
        self.run_it(session=TWO, CLAUDE_CONFIG_DIR=str(self.home / ".claude"), HOME="/nowhere")
        self.assertEqual(len(self.written(TABLE, BUILD)), 2, "card, The table: no third")
        self.assertEqual(self.rows()["Build", OPUS][1], "20", "card, The count: the folder")
        for marker, number in ((RECORD, ISSUE), (TABLE, BUILD)):
            said = self.written(marker, number)[-1].lower()
            self.assertIn("not a bill", said, "card, The record and The table")
            self.assertIn("itself" if marker == RECORD else "its own machine", said, "card")

    # --- the role files, on every system --------------------------------------------------------

    @until_built
    def test_role_files_count_in_a_call_they_already_make(self):
        roles = {"engineer": ("plan", "build"), "reviewer": ("plan-review", "build-review")}
        for role, phases in roles.items():
            text = (ROOT / "tools" / "loop" / f"{role}.md").read_text(encoding="utf-8")
            with self.subTest(role):
                lines = [line for line in text.splitlines() if "tools.loop.tokens" in line]
                self.assertTrue(lines, "card, The role files: the command is not named")
                for line in lines:
                    self.assertNotRegex(line, r"tools\.loop\.tokens[^;`]*(&&|\|\|)", "card N3")
                before = re.compile(r"tokens [^;]*; .*tools\.loop\.wait")
                chained = [line for line in lines if before.search(line)]
                self.assertTrue(chained, "card, The role files: in the call that waits, before it")
                for line in chained:
                    self.assertRegex(line, r"cd <folder> && \{ .*; \}\)", "card, The role files")
                for phase in phases:
                    self.assertIn(f"`{phase}`", text, "card, The role files")
        engineer = (ROOT / "tools" / "loop" / "engineer.md").read_text(encoding="utf-8")
        by_hand = "\ntokens: in the tokens comment\n" not in engineer
        self.assertFalse(by_hand, "card, The role files: no total is typed in the block")


if __name__ == "__main__":
    sys.exit(stand_in(sys.argv[1], sys.argv[2:]))
