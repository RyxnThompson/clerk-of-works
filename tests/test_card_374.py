"""The card for issue #374 (work/374/card.md), as tests. Each marked test fails today; the marks
come off in the pull request that builds it. The one without a mark is a control that passes today.

Every command runs as its own process, against the made-up GitHub of an earlier card's tests:
#368's for `start` and `roles`, #410's for the guard, #372's for the token count. Added here: the
settings file in that world, and when each commit was made. The guard and the count read the
settings beside them, so they run from a copy of `tools/` in which only that file differs.

No test shows which model a session really is: every name is the session's own word.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from datetime import datetime
from pathlib import Path

from tests import test_card_368 as cards
from tests import test_card_372 as counts
from tests import test_card_410 as guard
from tests import warm_gh

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = "tools/loop/roles.toml"
ROLES = ("planner", "challenger", "engineer", "reviewer")

# The fixed words on the card. A test reads no others.
YES, NO, COULD_NOT = "yes:", "no:", "could not read:"
EXITS = {YES: 0, NO: 4, COULD_NOT: 6}
TWICE, MAKER = "the same model twice", "the same maker twice"
NOT_SETTINGS, UNUSABLE = "not the settings' model", "the settings cannot be used"
NOT_CHOSEN, NOT_BRIEF = "not the model chosen for the ", "not a brief for the "
ONE_MODEL = "one model does both roles"
NOTED, SAME = "is not the one chosen for the ", "name the same model"
MALFORMED = "is missing or malformed"
LATE, TASK = "may have changed since the loop began", "saved task"

ONE, TWO = "openai/gpt-6-codex", "google/gemini-3.1-pro"  # two makers, and neither is today's
ASKS = cards.CARD_TEXT.replace(cards.OPUS, "settings").replace(cards.FABLE, "settings")
# Every maker and model that these files name today, and some that they might tomorrow.
NAMES = r"(?i)claude|anthropic|opus|sonnet|haiku|fable|openai|gpt|gemini|codex|llama|mistral"
until_built = unittest.expectedFailure
posix_only = unittest.skipIf(os.name == "nt", "the stand-in for gh is a script; loops run on Linux")


def settings(engineer=ONE, reviewer=TWO, apart="model", **others) -> str:
    models = {"planner": engineer, "challenger": reviewer} | others
    models |= {"engineer": engineer, "reviewer": reviewer}
    return f'apart = "{apart}"\n[roles]\n' + "".join(f'{k} = "{v}"\n' for k, v in models.items())


# --- the made-up GitHub of #368, with dates and with settings that can fail to be read ----------


class GitHub(cards.GitHub):
    def _history(self, query: dict) -> list[dict]:
        until = query.get("until")
        found = super()._history(query)
        dates = self.world["dates"]
        return [one for one in found if not until or _when(dates[one["sha"]]) <= _when(until)]

    def _commit(self, sha: str) -> dict:
        commit = super()._commit(sha)
        for who in ("author", "committer"):
            commit["commit"][who] = commit["commit"][who] | {"date": self.world["dates"][sha]}
        return commit


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text)


def gh(folder: Path, words: list[str]) -> int:
    """One call of `gh`, in a process of its own (tests/warm_gh.py)."""
    fails = json.loads((folder / "world.json").read_text(encoding="utf-8"))["settings_fail"]
    if fails and any("roles.toml" in word for word in words):
        print("gh: no (HTTP 502)", file=sys.stderr)
        return 1
    cards.GitHub = GitHub
    return cards.gh(folder, words)


class World(cards.World):
    """#368's world. The settings are on main from before the card's merge, unless told."""

    def __init__(self, card: str = ASKS, chosen: str | None = None, **more):
        super().__init__(card, **more)
        trees = self.data["trees"]
        self.data["settings_fail"] = False
        self.data["dates"] = {sha: self.at(-9000) for sha in trees} | {cards.MERGE: self.at(0)}
        chosen = settings() if chosen is None else chosen
        for tree in trees.values() if chosen else ():
            tree[SETTINGS] = chosen

    def later(self, chosen: str) -> None:
        """The owner changes the settings on main, a minute after the card's merge."""
        self.main_moves(other="2")
        self.data["trees"][cards.LATER][SETTINGS] = chosen
        self.data["dates"][cards.LATER] = self.at(60)

    def brief(self, role: str, seconds: float, who: str = cards.AGENT) -> str:
        """A brief that a person had pasted, so many seconds after the merge: its number."""
        words = f"**brief-{cards.ISSUE}-{role}-r0-20261225** (GO-AHEAD)\n\nModels: any/other-9\n"
        return str(self.comment(who, words, self.at(seconds))["id"])


# --- the guard of #410, from a copy whose settings differ ---------------------------------------


class Story(guard.Story):
    """One pull request of the loop, whose blocks name these models."""

    def __init__(self, copy: Path, built: str, reviewed: str, brief: str = ""):
        super().__init__()
        self.copy, self.reviewed = copy, reviewed
        pull = self.world["pull"]
        pull["body"] = pull["body"].replace("claude-opus-5-6", built)
        if brief:
            self.world["brief"]["body"] = brief
        self.ci().review()
        entry = self.world["reviews"][-1]
        entry["body"] = entry["body"].replace("claude-fable-5-2", reviewed)

    def run(self, shown, *arguments):
        file = self.copy / "world.json"
        file.write_text(json.dumps(self.world), encoding="utf-8")
        command = [sys.executable, str(self.copy / "tests/guard.py"), str(file), *arguments]
        env = os.environ | {"LOOP_TURN": shown, "GITHUB_TOKEN": ""}
        done = subprocess.run(command, cwd=self.copy, env=env, capture_output=True, text=True,
                              timeout=60)  # fmt: skip
        self.world = json.loads(file.read_text(encoding="utf-8"))
        self.said, self.printed = (done.returncode, done.stderr[-600:]), done.stdout


class CardTests(unittest.TestCase):
    """Borrows how #368 runs a command, and not its tests."""

    assert_says, assert_starts = cards.CardTests.assert_says, cards.CardTests.assert_starts
    assert_refused = cards.CardTests.assert_refused
    run_it = cards.CardTests.run_it

    def folder(self, world: World) -> Path:
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        folder = Path(made.name)
        (folder / "world.json").write_text(json.dumps(world.data), encoding="utf-8")
        code = f"sys.exit(it.gh(it.Path({str(folder)!r}), sys.argv[1:]))"
        warm_gh.write(folder / "gh", __file__, code)
        (folder / "gh").chmod(0o755)
        return folder

    def start(self, world: World, role: str = "engineer", model: str = "") -> cards.Said:
        """`start card --post`, by a session of that model: without one, the one of `settings()`."""
        model = model or {"engineer": ONE, "reviewer": TWO}[role]
        return self.run_it(
            world, "card", str(cards.CARD_PULL), "--role", role, "--model", model, "--post"
        )

    def chosen(self, record: dict) -> list[str]:
        """The two models that a start record gives."""
        return re.findall(r"(?m)^(?:engineer|reviewer): (.+)$", record["body"])

    def asked(self, line: str, answer: str, world: World, role: str, brief: str, own: str) -> str:
        """`tools.loop.roles`: what it says after the answer, which must be this one."""
        folder = self.folder(world)
        env = {name: os.environ[name] for name in ("HOME", "TMPDIR") if name in os.environ}
        env |= {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", "PYTHONIOENCODING": "utf-8"}
        words = ["-m", "tools.loop.roles", role, "--brief", brief, "--model", own]
        done = subprocess.run([sys.executable, *words], cwd=ROOT, env=env, capture_output=True,
                              encoding="utf-8", timeout=120)  # fmt: skip
        said = f"{line}: {done.stdout}{done.stderr[-600:]}"
        self.assertTrue(done.stdout.startswith(answer), said)
        self.assertEqual(EXITS[answer], done.returncode, f"{line}: the exit code")
        self.assertEqual([], cards._noted(folder, "posted"), f"{line}: it writes nothing")
        return done.stdout.removeprefix(answer).strip()

    def copy(self, chosen: str) -> Path:
        """The tools with these settings beside them, and #410's pretend GitHub."""
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        copy = Path(made.name)
        shutil.copytree(
            ROOT / "tools", copy / "tools", ignore=shutil.ignore_patterns("__pycache__")
        )
        (copy / SETTINGS).write_text(chosen, encoding="utf-8")
        (copy / "tests").mkdir()
        shutil.copy(guard.__file__, copy / "tests/guard.py")
        return copy

    def notes(self, line: str, story: Story) -> str:
        """The one comment that the guard leaves, after a look that went well."""
        story.look()
        self.assertEqual((0, []), (story.said[0], story.world["unknown"]), f"{line}: {story.said}")
        ours = [one["body"] for one in story.world["comments"] if one["user"]["login"] == guard.BOT]
        self.assertEqual(1, len(ours), f"{line}: the guard's comment")
        return ours[0]

    # --- must never happen ---------------------------------------------------------------------

    @until_built
    @posix_only
    def test_n1_one_model_in_both_roles_only_when_he_allows_it_and_the_record_says_so(self):
        said = self.assert_starts("N1, two models", self.start(World()))
        self.assertEqual([ONE, TWO], self.chosen(said), "N1: the record names the settings' models")
        self.assertNotIn(ONE_MODEL, said["body"], "N1: not said of two")
        for other in (
            ONE, "other-host/GPT-6-Codex", "host/openai.gpt-6-codex", "host/gpt_6_codex-2026-11-01",
            "host/eu.openai.gpt-6-codex-v1:0", "host/my-gpt-6-codex",
        ):  # fmt: skip
            with self.subTest(other):
                world = World(chosen=settings(ONE, other))
                self.assert_refused("N1", (TWICE,), self.start(world))
                for role, own in (("planner", ONE), ("reviewer", other)):
                    said = self.asked("N1", NO, world, role, world.brief(role, 9), own)
                    self.assertEqual(TWICE, said, "N1: a pasted brief's session is refused too")
                world = World(chosen=settings(ONE, other, "none"))
                said = self.assert_starts("N1, allowed", self.start(world))
                self.assertIn(ONE_MODEL, said["body"], "N1: the record says it")
                own = self.asked(
                    "N1, a brief", YES, world, "challenger", world.brief("challenger", 9), other
                )
                self.assertIn(ONE_MODEL, own, "N1: a pasted brief's session is told")
                record = str(self.record(world, line="N1")["id"])
                own = self.asked("N1, a start record", YES, world, "engineer", record, ONE)
                self.assertIn(ONE_MODEL, own, "N1: a build's session is told")
        with self.subTest("the same maker"):
            world = World(chosen=settings(ONE, "openai/gpt-7", "maker"))
            self.assert_refused("N1", (MAKER,), self.start(world))
            for other in ("a-host/openai/gpt-7", "a-host/eu.openai.gpt-7"):
                hosted = World(chosen=settings(ONE, other, "maker"))
                self.assert_refused("N1, a host is no maker", (MAKER,), self.start(hosted))
            self.assert_starts("N1, two makers", self.start(World(chosen=settings(apart="maker"))))
            brief = world.brief("planner", 9)
            self.assertEqual(MAKER, self.asked("N1", NO, world, "planner", brief, ONE))
        with self.subTest("a version and a size are other models"):
            for other in ("openai/gpt-6", "openai/gpt-6-codex-mini", "openai/gpt-6.1-codex"):
                self.assert_starts("N1", self.start(World(chosen=settings(ONE, other))))
            world = World(chosen=settings("x/a-v3.0", "x/a-v2.0"))
            self.assert_starts("N1", self.start(world, model="x/a-v3.0"))

    @until_built
    def test_n1_n2_the_guard_says_it_on_the_pull_request(self):
        """Also the issue's first "Done when": two makers' models, and no note on them."""
        copy = self.copy(settings())
        for built, reviewed in ((ONE, TWO), ("gpt-6-codex", "Gemini 3.1 Pro")):
            with self.subTest(built):
                body = self.notes("done, two makers", Story(copy, built, reviewed))
                for words in (NOTED, SAME, MALFORMED):
                    self.assertNotIn(words, body, "done: no note on two makers' models")
        body = self.notes("N2", Story(copy, "openai/gpt-7", "gemini-3.1-flash"))
        for role in ("engineer", "reviewer"):
            self.assertIn(NOTED + role, body, "N2: the guard notes a model that nobody chose")
        self.assertIn(LATE, body, "N2: the note says what else can cause it")
        plan = f"**brief-{guard.ISSUE}-planner-r0-20261225** (GO-AHEAD)"
        with self.subTest("a plan"):
            other = self.copy(settings(planner=TWO, challenger="local/llama:70b"))
            body = self.notes("N2", Story(other, TWO, "llama-70b", plan))
            self.assertNotIn(NOTED, body, "N2: a plan has its own two models")
            body = self.notes("N2", Story(other, ONE, TWO, plan))
            self.assertIn(NOTED + "planner", body, "N2: a plan has its own two models")
        with self.subTest("a start record"):
            brief = f"**Brief `brief-{guard.ISSUE}-engineer-start-{'a' * 12}`**\n\n```loop-start\n"
            brief += "engineer: openai/gpt-7\nreviewer: google/gemini-4\n```\n"
            body = self.notes("N2", Story(copy, "gpt-7", "gemini-4", brief))
            self.assertNotIn(NOTED, body, "N2: a build keeps its record's models")
            body = self.notes("N2", Story(copy, ONE, TWO, brief))
            self.assertIn(NOTED + "engineer", body, "N2: a build keeps its record's models")
        with self.subTest("one model, allowed"):
            both = self.copy(settings(ONE, ONE, "none"))
            body = self.notes("N1", Story(both, ONE, "GPT-6 Codex"))
            self.assertIn(SAME, body, "N1: he sees it on the pull request, allowed or not")
            both = self.copy(settings(ONE, "host/my-gpt-6-codex", "none"))
            body = self.notes("N1", Story(both, ONE, "my-gpt-6-codex"))
            self.assertIn(SAME, body, "N1: the guard and the record ask the same question")
        with self.subTest("settings that cannot be used"):
            body = self.notes("N2", Story(self.copy("roles = 1"), ONE, TWO))
            self.assertIn(NOTED + "engineer", body, "N2: with no choice to read, none was made")
        with self.subTest("no model"):
            body = self.notes("N2", Story(copy, "unknown", "the best one"))
            self.assertIn(MALFORMED, body, "N3: a name that cannot be read has its note")

    @until_built
    @posix_only
    def test_n2_a_session_is_told_whether_it_is_the_chosen_one(self):
        world = World(chosen=settings(challenger="google/gemini-4"))
        briefs = {role: world.brief(role, 9) for role in ROLES}
        said = self.asked("N2", YES, world, "engineer", briefs["engineer"], "GPT-6 Codex")
        self.assertIn(f"engineer {ONE}", said, "N2: it names both models")
        self.assertIn(f"reviewer {TWO}", said, "N2: it names both models")
        said = self.asked("N2", YES, world, "challenger", briefs["challenger"], "x/gemini-4")
        self.assertIn(f"planner {ONE}, challenger google/gemini-4", said, "N2: a plan's own two")
        for own in (TWO, "openai/gpt-6", "gpt-6-codex-mini", "host/my-gpt-6-codex", "6-codex", ""):
            with self.subTest(own=own):
                said = self.asked("N2", NO, world, "engineer", briefs["engineer"], own)
                self.assertTrue(said.startswith(NOT_CHOSEN + "engineer"), f"N2: {said}")
        for name, brief in {
            "another role's": briefs["reviewer"],
            "a stranger's": world.brief("engineer", 9, cards.OUTSIDER),
            "no brief": str(world.comment(cards.AGENT, "Hello.")["id"]),
        }.items():
            with self.subTest(name):
                said = self.asked("N2", NO, world, "engineer", brief, ONE)
                self.assertEqual(NOT_BRIEF + "engineer", said, "N2")
        with self.subTest("a start record"):
            record = str(self.record(world, line="N2")["id"])
            self.asked("N2", YES, world, "engineer", record, ONE)
            said = self.asked("N2", NO, world, "engineer", record, TWO)
            self.assertTrue(said.startswith(NOT_CHOSEN + "engineer"), f"N2: {said}")
        with self.subTest("a brief of his own, and one that brings its own models"):
            own = world.brief("engineer", 9, cards.OWNER)
            self.asked("N2", YES, world, "engineer", own, ONE)
            fields = "".join(f"{role}: x/other-9\n" for role in ROLES)
            for role in ("engineer", "planner"):
                text = f"**brief-{cards.ISSUE}-{role}-r0**\n\n```loop-start\n{fields}```\n"
                forged = str(world.comment(cards.AGENT, text)["id"])
                self.asked("N2", NO, world, role, forged, "x/other-9")
        with self.subTest("a failed read is no yes"):
            self.asked("N2", COULD_NOT, world, "engineer", "4", ONE)
            world.data["settings_fail"] = True
            self.asked("N2", COULD_NOT, world, "engineer", briefs["engineer"], ONE)
            self.assert_says("N2", cards.COULD_NOT, self.start(world))

    @until_built
    @posix_only
    def test_n2_settings_that_name_no_model_start_nothing_and_he_is_told(self):
        good = settings()
        for name, chosen in {
            "no file": "",
            "not TOML": "engineer: x",
            "a role is missing": re.sub("(?m)^challenger.*\n", "", good),
            "another role": good + 'judge = "a/b-1"\n',
            "no maker": good.replace(ONE, "gpt-6-codex"),
            "empty": good.replace(ONE, ""),
            "no text": good.replace(f'"{ONE}"', "6"),
            "a list": good.replace(f'"{ONE}"', f'["{ONE}"]'),
            "a name that moves": good.replace(ONE, "openai/gpt-6-latest"),
            "no number": good.replace(ONE, "maker/big-model"),
            "a number first": good.replace(ONE, "maker/6-big"),
            "another word": good.replace('apart = "model"', 'apart = "off"'),
            "no word": good.replace('apart = "model"\n', ""),
            "one more key": "level = 1\n" + good,
        }.items():
            with self.subTest(name):
                world = World(chosen=chosen)
                self.assert_refused("N2", (UNUSABLE,), self.start(world))
                if chosen:  # with no file at all, a card from before it names its own
                    world = World(cards.CARD_TEXT, chosen)
                    said = self.start(world, model=cards.OPUS)
                    self.assert_refused("N2, a card with its own names", (UNUSABLE,), said)
                said = self.asked("N2", NO, world, "engineer", world.brief("engineer", 9), ONE)
                self.assertTrue(said.startswith(UNUSABLE), f"N2: {said}")
        with self.subTest("he is told"):
            for chosen, words in ((settings(ONE, ONE), TWICE), ("", UNUSABLE), (good, TWO)):
                world = World(chosen=chosen, merged=cards._now(45))
                world.data["login"] = cards.BOT
                said = self.run_it(world, "watch", "--post")
                self.assert_says("N2", cards.TOLD, said)
                self.assertIn(words, said.comments[0]["body"], "N2: the note says why")
            self.assertIn(TASK, said.comments[0]["body"], "N2: the note says where else to look")

    @until_built
    @posix_only
    def test_n3_no_name_on_a_card_or_from_a_session_gets_past_the_settings(self):
        for name in ("openai/gpt-7", "openai/gpt-6", "host/my-gpt-6-codex", "x/gpt-6-codex-mini"):
            with self.subTest(card=name):
                card = ASKS.replace("engineer: settings", f"engineer: {name}")
                said = self.start(World(card), model=name)
                self.assertIn(NOT_SETTINGS, said.lines[0], f"N3, a card's own choice: {said.text}")
                self.assert_says("N3", cards.NO_START, said)
        for name in (
            "codex",
            "the best one there is",
            "host/gpt-6-latest",
            "x/auto",
            "x/" + "a1" * 50,
        ):
            with self.subTest(unreadable=name):
                card = ASKS.replace("engineer: settings", f"engineer: {name}")
                self.assert_refused("N3", (cards.INCOMPLETE,), self.start(World(card)))
        for own in (TWO, "gpt-6", "host/my-gpt-6-codex", "settings", "not sure"):
            with self.subTest(own=own):
                self.assert_refused("N3", (cards.OTHER_MODEL,), self.start(World(), model=own))
        with self.subTest("a card may name the settings' own model"):
            card = ASKS.replace("engineer: settings", "engineer: gpt-6-codex")
            self.assert_starts("N3", self.start(World(card)))

    @until_built
    @posix_only
    def test_n4_a_loop_keeps_the_models_that_stood_when_it_began(self):
        swapped = settings(TWO, ONE)
        world = World()
        record = self.record(world, line="N4")
        world.later(swapped)
        said = self.assert_starts("N4, the second role", self.start(world, "reviewer"))
        self.assertEqual([ONE, TWO], self.chosen(said), "N4: as at the merge, for both roles")
        self.assert_says("N4", cards.GO_ON, self.run_it(world, "still", str(record["id"])))
        self.assert_refused("N4", (cards.OTHER_MODEL,), self.start(world, "reviewer", ONE))
        with self.subTest("a later change with an older date, as a merge commit can bring"):
            older = World()
            older.later(swapped)
            older.data["dates"][cards.LATER] = older.at(-60)
            said = self.assert_starts("N4", self.start(older))
            self.assertEqual([ONE, TWO], self.chosen(said), "N4: the merge's own file")
        old, new = world.brief("planner", 30), world.brief("planner", 90)
        self.asked("N4, a brief from before", YES, world, "planner", old, ONE)
        self.asked("N4, a brief from before", NO, world, "planner", old, TWO)
        self.asked("N4, a brief from after", YES, world, "planner", new, TWO)
        with self.subTest("a brief older than the file"):
            world = World(chosen="")
            world.later(swapped)
            self.asked("N4", YES, world, "planner", world.brief("planner", 30), TWO)
        with self.subTest("a branch is not main"):
            world = World()
            for commit in (cards.OLD, cards.FINAL):
                world.data["trees"][commit][SETTINGS] = swapped
            said = self.assert_starts("N4", self.start(world))
            self.assertEqual([ONE, TWO], self.chosen(said), "N4: a pull request's copy is nothing")

    # --- done when -----------------------------------------------------------------------------

    @until_built
    @posix_only
    def test_done_one_line_changes_a_model_everywhere(self):
        """The same card, and the same tools: only the line for the engineer differs."""
        new = "local/llama:70b"
        for name in (ONE, new, "maker/Big_9.1-x"):
            with self.subTest(name):
                chosen = settings().replace(f'engineer = "{ONE}"', f'engineer = "{name}"')
                said = self.assert_starts("done", self.start(World(chosen=chosen), model=name))
                self.assertEqual([name, TWO], self.chosen(said), "done: the start")
                count = counts.CardTest()
                count.setUp()
                self.addCleanup(count.doCleanups)
                count.code = self.copy(chosen)
                count.session(counts.answer("m1", model=name.partition("/")[2]))
                count.run_it()
                shown = [model for _, model in count.rows()]
                wanted = re.sub("[^a-z0-9]", "-", name.partition("/")[2].lower())
                self.assertIn(wanted, shown, "done: the token count knows its name")
                self.assertNotIn(counts.UNKNOWN, shown, "done: the token count knows its name")
                count.run_it()
                kept = count.written(counts.RECORD, counts.ISSUE)
                self.assertEqual(1, len(kept), "done: a second count finds its own record")
                # Then he puts another model there, and another session counts.
                count.code = self.copy(settings("maker/new-1", "maker/new-2"))
                count.session(counts.answer("m2", model="new-1"), name=counts.TWO)
                count.run_it(session=counts.TWO)
                shown = {model for _, model in count.rows()} - {counts.MISSING}
                self.assertEqual({wanted, "new-1"}, shown, "done: the older count still stands")
                count.code = self.copy("roles = 1")
                said = count.run_it(session=counts.TWO)
                self.assertTrue(said.startswith("recorded:"), f"done: the count goes on: {said}")

    @until_built
    def test_done_no_file_but_the_settings_names_a_maker_or_a_model(self):
        found = []
        for folder in ("tools/loop", "tools/loop_guard"):
            for path in sorted((ROOT / folder).iterdir()):
                # A reader of one agent tool's own files has to know that tool.
                if path.is_file() and path.suffix != ".toml" and not path.match("tokens_*.py"):
                    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                        found += [f"{path.name}:{number}"] if re.search(NAMES, line) else []
        self.assertEqual([], found, "done: a maker or a model is named")

    @until_built
    @posix_only
    def test_files_the_settings_are_there_and_the_role_files_ask_them(self):
        ignored = ["git", "check-ignore", "-q", "--no-index", SETTINGS]
        self.assertEqual(1, subprocess.run(ignored, cwd=ROOT, check=False).returncode, "files: git")
        self.assertTrue((ROOT / SETTINGS).is_file(), f"files: {SETTINGS}")
        text = (ROOT / SETTINGS).read_text(encoding="utf-8")
        models = tomllib.loads(text)["roles"]
        said = self.assert_starts(
            "files", self.start(World(chosen=text), "engineer", models["engineer"])
        )
        self.assertEqual([models["engineer"], models["reviewer"]], self.chosen(said), "files")
        for name in ("engineer.md", "reviewer.md", "planner.md", "challenger.md", "launchers.md"):
            with self.subTest(name):
                held = (ROOT / "tools/loop" / name).read_text(encoding="utf-8")
                self.assertIn("roles.toml", held, "files: it says where models are chosen")
                self.assertNotIn("must differ", held, "files: whether they differ is a setting")
                self.assertNotIn("need different ones", held, "files: the same")
                self.assertNotIn("<maker/model> ", held, "files: a brief names no model")
        for name in ("engineer", "reviewer"):
            held = (ROOT / f"tools/loop/{name}.md").read_text(encoding="utf-8")
            self.assertIn(f"-m tools.loop.roles {name} --brief", held, "files: step 2 asks")
        for name in ("planner", "challenger"):
            held = (ROOT / f"tools/loop/{name}.md").read_text(encoding="utf-8")
            self.assertIn(f"your role is `{name}`", held, "files: the role that a plan asks for")
        plan = (ROOT / "tools/loop/planner.md").read_text(encoding="utf-8")
        self.assertIn("`engineer: settings`", plan, "files: what a card says")

    # --- a control -----------------------------------------------------------------------------

    @posix_only
    def test_control_a_card_from_before_the_settings_starts_as_it_did(self):
        world = World(cards.CARD_TEXT, chosen="")
        record = self.record(world, line="control")
        self.assertEqual([cards.OPUS, cards.FABLE], self.chosen(record), "its own models")
        self.assert_says("control", cards.GO_ON, self.run_it(world, "still", str(record["id"])))
        for reviewer in (cards.OPUS, "the best one", "some-host/opus-5.6", "Opus 5.6"):
            with self.subTest(reviewer):
                card = cards.CARD_TEXT.replace(cards.FABLE, reviewer)
                said = self.start(World(card, ""), model=cards.OPUS)
                self.assert_says("N1, N3: an old card", cards.NO_START, said)

    def record(self, world: World, role: str = "engineer", line: str = "N2") -> dict:
        """What a start leaves on the issue, put there for the next run to find."""
        names = {"engineer": cards.OPUS, "reviewer": cards.FABLE}
        model = "" if SETTINGS in world.data["trees"][cards.MERGE] else names[role]
        one = self.assert_starts(f"{line}, a start to work from", self.start(world, role, model))
        at, number = world.at(5), 6000 + len(world.data["comments"][str(cards.ISSUE)])
        one = one | {"id": number, "created_at": at, "updated_at": at}
        one["html_url"] = f"{cards.WEB}/issues/{cards.ISSUE}#issuecomment-{number}"
        world.data["comments"][str(cards.ISSUE)].append(one)
        return one


if __name__ == "__main__":
    unittest.main()
