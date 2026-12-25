"""The card for issue #398 (work/398/card.md), as tests. Each marked test fails today because
`tools.main_check` knows of no card; the marks come off in the pull request that builds it.

The command runs as its own process, over a small repository in a temporary folder and a stand-in
for GitHub on this machine. Both come from the tests of #364, whose rule this extends. Nothing here
imports the code under test or reaches the network, so all of it runs on Windows too."""

import os
import subprocess
import sys
import unittest

from tests import test_card_364 as base
from tests.test_card_364 import COULD_NOT, PASSES, PERSON, REFUSED, WAITING

until_built = unittest.expectedFailure

# The fixed words on the card. A test reads no others.
NO_CARD, OWN = "no card to compare with", "only the card of"
GREW, NOT_USABLE = "whose list grew", "list cannot be used"

# Names no real project uses, so that a name written into the code is found out.
BLOCK = "the-list"
CARDS = f"""
[cards]
card = "plans/{{issue}}/plan.md"
own = ["plans/{{issue}}/plan.md", "checks/plan_{{issue}}.py"]
block = "{BLOCK}"
"""
RIGHT, WIDE, OLD = 90, 80, 70  # issues: a card, one that names more, one that holds no list
TITLE = "# The card that adds a door"
KEPT = "src/a.py, docs/doors/, checks/plan_90.py"
FIRST = f"Refs #{RIGHT} (the build)"
BEFORE, LATER = "2026-01-01T10:00:00Z", "2026-01-01T10:00:09Z"


def plan(files: str, title: str = TITLE) -> str:
    return base.text_of(title, "", "Words.", f"```{BLOCK}", "size: 9", f"files: {files}", "```")


def names_all(issue: int) -> str:
    return f"card #{issue} names every file"


def outside(count: str, issue: int = RIGHT) -> str:
    return f"OUTSIDE CARD #{issue} ({count})"


class CardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = base.Repo(self)
        plans = {RIGHT: plan(KEPT), WIDE: plan(f"{KEPT}, src/b.py, lock.toml", "# A wall")}
        plans[OLD] = "# An old card\n\nIt may change src/a.py.\n"
        self.repo.main = self.repo.change({f"plans/{n}/plan.md": x for n, x in plans.items()})

    def pull(self, commit: str, first: str | None = FIRST, who: str = base.AGENT) -> base.GitHub:
        github = base.GitHub(self, commit)
        body = None if first is None else f"{first}\n\nThis also mentions #{WIDE}.\n"
        github.pulls[0] |= {"body": body, "user": {"login": who}}
        return github

    def look(self, line: str, answer: str, github: base.GitHub, *options: str, **more: str) -> dict:
        """The check posted for one look, which must give `answer`."""
        commit, github.posted[:] = github.pulls[0]["head"]["sha"], []
        settings = self.repo.root / "settings.toml"
        settings.write_text(base.SETTINGS + more.pop("cards", CARDS), encoding="utf-8")
        keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE")
        env = {name: os.environ[name] for name in keep if name in os.environ}
        env |= {"PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(base.ROOT / "src")}
        env |= {"GITHUB_API_URL": github.address, "GITHUB_REPOSITORY": base.REPOSITORY}
        env |= {"GITHUB_TOKEN": base.READ_KEY, "CHECK_TOKEN": base.CHECK_KEY}
        env |= {"GITHUB_ACTOR": base.AGENT, "GITHUB_TRIGGERING_ACTOR": base.AGENT}
        env |= {"GITHUB_EVENT_NAME": "workflow_run", "JOBS": base.jobs()} | more
        command = [sys.executable, "-m", "tools.main_check.cli", "--settings", str(settings)]
        command += ["--checkout", str(self.repo.root), "--main", self.repo.main]
        done = subprocess.run(
            [*command, "--commit", commit, *options],
            cwd=base.ROOT,
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
        )
        said = done.stdout + done.stderr
        self.assertTrue(done.stdout.startswith(answer), f"{line}: {said[-600:]}")
        self.assertEqual(base.EXITS[answer], done.returncode, f"{line}: the exit code")
        self.assertEqual(1, len(github.posted), f"{line}: one check is posted")
        check = github.posted[0]
        wanted = (commit, base.CONCLUSIONS[answer], done.stdout.splitlines()[0])
        got = (check["head_sha"], check["conclusion"], check["output"]["title"])
        self.assertEqual(wanted, got, f"{line}: the check posted")
        return check

    def assert_first(self, line: str, words: str, check: dict) -> None:
        """What is said of the card comes first in the title, before every other reason."""
        rest = check["output"]["title"].partition(": ")[2]
        self.assertEqual(words, rest[: len(words)], f"{line}: the title, {rest!r}")

    def assert_outside(self, line: str, check: dict, *paths: str, issue: int = RIGHT) -> None:
        """The summary names exactly these files as outside that card, each on its own line."""
        start = f"- outside card #{issue}: "
        found = [x for x in check["output"]["summary"].splitlines() if x.startswith(start)]
        self.assertEqual(len(paths), len(found), f"{line}: {found}")
        for path in paths:
            self.assertTrue(any(x.startswith(f"{start}`{path}`") for x in found), f"{line}: {path}")

    def keep(self, github: base.GitHub, at: str = BEFORE) -> None:
        """GitHub keeps the check just posted, and gives it back at the next look."""
        facts = {"id": 50 + len(github.checks), "completed_at": at, "app": {"id": base.OWN_APP}}
        github.checks.append(github.posted[0] | facts)

    # --- must never happen ---------------------------------------------------------------------

    @until_built
    def test_n1_a_file_outside_the_card_waits_and_is_named_however_it_changed(self):
        door = {"docs/doors/new.md": "b"}  # on the card, so never named
        cases = {
            "added": ({"docs/b.md": "b"}, "100644", ["docs/b.md"]),
            "edited": ({"lock.toml": "b"}, "100644", ["lock.toml"]),
            "deleted": ({"checks/test_a.py": None}, "100644", ["checks/test_a.py"]),
            "made executable": ({"lock.toml": "a"}, "100755", ["lock.toml"]),
            "a link": ({"src/c.py": "a.py"}, "120000", ["src/c.py"]),
            "a submodule": ({"src/more": "a"}, "160000", ["src/more"]),
            "moved away": ({"src/a.py": None, "src/z.py": "a"}, "100644", ["src/z.py"]),
            "moved in": ({"lock.toml": None, "src/a.py": "a\n"}, "100644", ["lock.toml"]),
            "another case": ({"src/A.py": "b"}, "100644", ["src/A.py"]),
            "a listed file's folder": ({"src/a.py/b": "b"}, "100644", ["src/a.py/b"]),
            "a longer name": ({"docs/doors.md": "b"}, "100644", ["docs/doors.md"]),
            "a line break": ({"x\npasses: y": "b"}, "100644", [r"x\npasses: y"]),
            "two": ({"src/b.py": "b", "docs/b.md": "b"}, "100644", ["src/b.py", "docs/b.md"]),
        }
        for name, (files, mode, paths) in cases.items():
            with self.subTest(name):
                parent = self.repo.main
                if name == "a listed file's folder":
                    parent = self.repo.change({"src/a.py": None})
                first = self.repo.change(door, parent=parent)
                commit = self.repo.change(files, parent=first, mode=mode)
                check = self.look("N1", WAITING, self.pull(commit))
                many = f"{len(paths)} file" + "s" * (len(paths) > 1)
                self.assert_first("N1", outside(many), check)
                self.assert_outside("N1", check, *paths)

    @until_built
    def test_n1_only_an_approval_from_after_the_file_was_named_clears_it(self):
        commit = self.repo.change({"src/b.py": "b"})
        github = self.pull(commit)
        self.look("N1", WAITING, github)
        self.keep(github)
        for at, answer in (("2026-01-01T09:00:00Z", WAITING), (LATER, PASSES)):
            with self.subTest(at):
                github.reviews = [base.review("APPROVED", commit, at=at)]
                check = self.look("N1", answer, github, "--earlier")
                self.assert_first("N1", outside("1 file"), check)
                self.assert_outside("N1", check, "src/b.py")
        self.assertIn(PERSON, check["output"]["summary"], "N1: who decided")
        with self.subTest("a failed job is still refused"):
            failed = base.jobs(suite="failure")
            self.look("N1", REFUSED, self.pull(commit), JOBS=failed)

    @until_built
    def test_n2_the_list_is_mains_and_never_the_changes(self):
        path = f"plans/{RIGHT}/plan.md"
        wider = {path: plan(f"{KEPT}, src/b.py, plans/{RIGHT}/")}
        for name, files in {"widened": wider, "deleted": {path: None}}.items():
            with self.subTest(name):
                commit = self.repo.change(files | {"src/b.py": "b"})
                check = self.look("N2", WAITING, self.pull(commit))
                self.assert_first("N2", outside("2 files"), check)
                self.assert_outside("N2", check, "src/b.py", path)
        with self.subTest("once the wider card is on main, its list counts"):
            self.repo.main = self.repo.change(wider)
            check = self.look("N2", PASSES, self.pull(self.repo.change({"src/b.py": "b"})))
            self.assert_first("N2", names_all(RIGHT), check)

    @until_built
    def test_n3_the_card_that_was_compared_is_shown_even_when_it_is_the_wrong_one(self):
        commit = self.repo.change({"src/a.py": "b", "src/b.py": "b", "docs/doors/c.md": "b"})
        check = self.look("N3", PASSES, self.pull(commit, f"Refs #{WIDE} (the build)"))
        self.assert_first("N3", names_all(WIDE), check)
        summary = check["output"]["summary"].splitlines()
        self.assertIn(f"Compared with card #{WIDE}, as main has it: `# A wall`", summary, "N3")
        by_folder = f"- on card #{WIDE} by its folder `docs/doors/`: 1 file"
        self.assertIn(by_folder, summary, "N3: what a folder lets in is counted")
        with self.subTest("a heading after a blank line, with Windows line ends"):
            text = "\r\n" + plan(KEPT).replace("\n", "\r\n")
            self.repo.main = self.repo.change({f"plans/{RIGHT}/plan.md": text})
            check = self.look("N3", PASSES, self.pull(self.repo.change({"src/a.py": "b"})))
            line = f"Compared with card #{RIGHT}, as main has it: `{TITLE}`"
            self.assertIn(line, check["output"]["summary"].splitlines(), "N3")

    @until_built
    def test_n3_another_card_named_later_waits_and_needs_a_new_approval(self):
        commit = self.repo.change({"src/b.py": "b"})
        person = {"GITHUB_ACTOR": PERSON, "GITHUB_TRIGGERING_ACTOR": PERSON}
        starts = {
            "waited": (FIRST, WAITING, {}, f"#{RIGHT}"),
            "ticked": (FIRST, PASSES, base.BY_HAND | person, f"#{RIGHT}"),
            "named none": ("The build", WAITING, {}, "no card"),
        }
        for name, (first, answer, env, before) in starts.items():
            for again in (["--earlier"], []):
                with self.subTest(name, again=again):
                    github = self.pull(commit, first)
                    self.look("N3", answer, github, **env)
                    self.keep(github)
                    github.reviews = [base.review("APPROVED", commit, at=LATER)]
                    github.pulls[0]["body"] = f"Refs #{WIDE} (the build)"
                    check = self.look("N3", WAITING, github, *again)
                    self.assert_first("N3", f"CARD CHANGED ({before} before, #{WIDE} now)", check)
                    self.keep(github, at="2026-01-01T10:00:20Z")
                    for options in (["--earlier"], []):
                        check = self.look("N3", WAITING, github, *options)
                        self.assert_first("N3", "CARD CHANGED", check)
                    at = "2026-01-01T10:00:30Z"
                    github.reviews.append(base.review("APPROVED", commit, at=at))
                    check = self.look("N3", PASSES, github, "--earlier")
                    self.assertIn(f"{PERSON} decided on the card", check["output"]["title"], "N3")

    @until_built
    def test_n3_a_decision_counts_only_for_the_card_that_was_on_show(self):
        commit = self.repo.change({"src/b.py": "b"})
        person = {"GITHUB_ACTOR": PERSON, "GITHUB_TRIGGERING_ACTOR": PERSON}
        wide = f"Refs #{WIDE} (the build)"
        with self.subTest("changed, and changed back just before the approval"):
            github = self.pull(commit)
            for first, at in ((FIRST, BEFORE), (wide, LATER)):
                github.pulls[0]["body"] = first
                self.look("N3", WAITING, github)
                self.keep(github, at=at)
            github.pulls[0]["body"] = FIRST
            github.reviews = [base.review("APPROVED", commit, at="2026-01-01T10:00:20Z")]
            check = self.look("N3", WAITING, github, "--earlier")
            self.assertIn(outside("1 file"), check["output"]["title"], "N3")
        with self.subTest("a tick, and again once the new card was on show"):
            github = self.pull(commit)
            self.look("N3", WAITING, github)
            self.keep(github)
            github.pulls[0]["body"] = wide
            self.look("N3", WAITING, github, **base.BY_HAND, **person)
            self.keep(github, at=LATER)
            self.look("N3", PASSES, github, **base.BY_HAND, **person)
        with self.subTest("a tick stands when a later event looks again"):
            github = self.pull(commit)
            self.look("N3", PASSES, github, **base.BY_HAND, **person)
            self.keep(github)
            self.look("N3", PASSES, github, "--earlier")
        with self.subTest("an approval clears a missing card too"):
            github = self.pull(commit, "The build")
            self.look("N3", WAITING, github)
            self.keep(github)
            github.reviews = [base.review("APPROVED", commit, at=LATER)]
            self.look("N3", PASSES, github, "--earlier")

    @until_built
    def test_n3_one_commit_in_two_pull_requests_is_held_to_both_cards(self):
        commit = self.repo.change({"src/b.py": "b"})
        for who, first in ((base.AGENT, f"Refs #{WIDE} (the build)"), (PERSON, "Mine")):
            for order in (1, -1):
                with self.subTest(who, order=order):
                    github = self.pull(commit)
                    other = {"number": 8, "body": first, "user": {"login": who}}
                    github.pulls = [github.pulls[0], github.pulls[0] | other][::order]
                    check = self.look("N3", WAITING, github)
                    self.assertIn(outside("1 file"), check["output"]["title"], "N3")
                    self.assert_outside("N3", check, "src/b.py")
                    if who == base.AGENT:
                        self.assertIn(names_all(WIDE), check["output"]["title"], "N3: both")
        with self.subTest("one of them is closed"):
            github = self.pull(self.repo.change({"src/a.py": "b"}))
            github.pulls.append(github.pulls[0] | {"number": 8, "body": f"Refs #{WIDE}"})
            self.look("N5", PASSES, github)
            self.keep(github)
            github.pulls.pop()
            self.assert_first("N5", names_all(RIGHT), self.look("N5", PASSES, github, "--earlier"))

    @until_built
    def test_n4_no_card_to_compare_with_waits_and_says_why(self):
        good = plan(KEPT)
        lists = ("", "src/a.py,", "**", "src/*.py", "/src/a.py", "src/../lock.toml", "./src/a.py")
        lists += ("src/", ".", "./", "src//a.py", "src/[ab].py", "src/a.p?")
        unusable = {f"files: {x}": plan(x) for x in lists}
        unusable |= {
            "two blocks": good + plan("src/b.py"),
            "two lists": good.replace("files:", "files: src/b.py\nfiles:"),
            "no list": good.replace("files:", "file:"),
            "not closed": good.rpartition("```")[0],
            "in a comment": good.replace(f"```{BLOCK}", f"<!--\n```{BLOCK}") + "-->\n",
            "in a tag": good.replace(f"```{BLOCK}", f"<style>\n```{BLOCK}") + "</style>\n",
        }
        inner = f"```{BLOCK}\nfiles: src/a.py, src/b.py\n```"
        unusable |= {
            "in a list's comment": f"- <!--\n  {inner.replace(chr(10), chr(10) + '  ')}\n  -->\n",
            "in a numbered list's comment": f"1. <!--\n{inner}\n-->\n",
            "in a quote": "> " + inner.replace("\n", "\n> ") + "\n",
            "in a list": f"- {inner.replace(chr(10), chr(10) + '  ')}\n",
            "spaces before it": f"  {inner.replace(chr(10), chr(10) + '  ')}\n",
            "with tildes": inner.replace("`", "~") + "\n",
        }
        unusable["a second one, in a quote"] = good + unusable["in a quote"]
        shown = f"The build keeps to this list:\n\n```text\ny\n   ```\n{plan('src/b.py')}"
        early = f"```text\nx\n   ```\n<!--\n```\n{inner}\n-->\n\n{shown}"
        unusable |= {
            "a fence that ends early for a reader": early,
            "the same, by spaces after it": early.replace("   ```", "```  "),
            "a fence line with a later backtick": f"```a`b`\n{inner}\n",
            "spaces after a fence's end": f"```text\nx\n```  \n{inner}\n",
            "a lone return": f"```text\nx\r```\r<!--\n```\n{inner}\n-->\n",
            "a byte order mark": f"\ufeff<!--\n{inner}\n-->\n",
            "a comment inside a fence": f"```text\n<!--\n```\n{inner}\n",
        }
        unseen = {
            "in another fence": good.replace(f"```{BLOCK}", f"````text\n```{BLOCK}") + "````\n",
        }
        lines = ("", None, "The build", f"Refs {RIGHT}", "Refs #0", f"Refs a/b#{RIGHT}")
        lines += ("Refs #9000000000",)
        cases = {first: ("the first line names none", None) for first in lines}
        cases[f"Refs #{RIGHT} and #{WIDE}"] = ("the first line names more than one", None)
        cases["Refs #12"] = ("#12 has none", None)
        cases[f"Refs #{OLD}"] = (f"#{OLD} has no list", None)
        cases |= {name: (f"#{RIGHT}'s {NOT_USABLE}", text) for name, text in unusable.items()}
        cases |= {name: (f"#{RIGHT} has no list", text) for name, text in unseen.items()}
        start = self.repo.main
        for name, (why, text) in cases.items():
            with self.subTest(name):
                self.repo.main = start
                if text is not None:
                    self.repo.main = self.repo.change({f"plans/{RIGHT}/plan.md": text})
                github = self.pull(self.repo.change({"src/a.py": "b"}), FIRST if text else name)
                self.assert_first("N4", f"{NO_CARD} ({why})", self.look("N4", WAITING, github))

    @until_built
    def test_n4_what_could_not_be_read_is_never_nothing_outside(self):
        path = f"plans/{RIGHT}/plan.md"
        with self.subTest("the earlier checks"):
            github = self.pull(self.repo.change({"src/a.py": "b"}))
            github.broken = {"commits/": "502"}
            self.look("N4", COULD_NOT, github)
        with self.subTest("a card that is a link"):
            start, self.repo.main = self.repo.main, self.repo.change({path: "x"}, mode="120000")
            self.look("N4", COULD_NOT, self.pull(self.repo.change({"src/a.py": "b"})))
            self.repo.main = start
        with self.subTest("settings that name something unknown"):
            github = self.pull(self.repo.change({"docs/b.md": "b"}))
            with self.assertRaisesRegex(AssertionError, "one check is posted"):
                self.look("N4", COULD_NOT, github, cards=CARDS + "more = 1\n")
        with self.subTest("the card's text"):
            commit = self.repo.change({"src/a.py": "b"})
            blob = self.repo.git("rev-parse", f"{self.repo.main}:{path}")
            file = self.repo.root / ".git" / "objects" / blob[:2] / blob[2:]
            file.chmod(0o600)
            file.unlink()
            self.look("N4", COULD_NOT, self.pull(commit))

    @until_built
    def test_n5_a_build_that_keeps_to_its_card_passes_with_nothing_extra(self):
        files = {"src/a.py": None, "docs/doors/deep/b.md": "b", f"checks/plan_{RIGHT}.py": "b"}
        first = self.repo.change(files)
        moved = self.repo.change({"src/elsewhere.py": "main moved"})
        tree = self.repo.git("merge-tree", "--write-tree", first, moved).split("\n")[0]
        merge = self.repo.git("commit-tree", tree, "-p", first, "-p", moved, "-m", "bring main in")
        self.repo.git("update-ref", "refs/heads/merged", merge)
        for name, commit, main in (("kept", first, self.repo.main), ("main in", merge, moved)):
            with self.subTest(name):
                self.repo.main = main
                check = self.look("N5", PASSES, self.pull(commit, f"{FIRST}, for #{RIGHT}"))
                self.assert_first("N5", names_all(RIGHT), check)
                self.assert_outside("N5", check)
        with self.subTest("a listed file that waits for its own reason"):
            commit = self.repo.change({"lock.toml": "b"})
            check = self.look("N5", WAITING, self.pull(commit, f"Refs #{WIDE}"))
            self.assert_first("N5", f"{names_all(WIDE)}; {base.CHECKS}", check)

    @until_built
    def test_n5_a_planning_pull_request_or_a_persons_own_waits_for_nothing(self):
        path = f"plans/{RIGHT}/plan.md"
        new = {"plans/12/plan.md": plan("src/a.py"), "checks/plan_12.py": "b"}
        own = f"{OWN} #{RIGHT}"
        cases = {
            "a first card": (new, PASSES, f"{OWN} #12; "),
            "its words": ({path: plan(KEPT, "# Another")}, PASSES, f"{own}; "),
            "a shorter list": ({path: plan("src/a.py")}, PASSES, f"{own}; "),
            "a longer list": ({path: plan(f"{KEPT}, src/b.py")}, PASSES, f"{own}, {GREW}; "),
            "a first list": (
                {f"plans/{OLD}/plan.md": plan("src/b.py")},
                PASSES,
                f"{OWN} #{OLD}, {GREW}; ",
            ),
            "no list": ({path: "# Words"}, PASSES, f"{own}, whose {NOT_USABLE}; "),
            "deleted": ({path: None}, PASSES, f"{own}, whose {NOT_USABLE}; "),
            "and a file beside it": (
                {path: plan(KEPT, "# New"), f"plans/{RIGHT}/more.py": "b"},
                WAITING,
                NO_CARD,
            ),
            "a bad list": ({path: plan("**")}, PASSES, f"{own}, whose {NOT_USABLE}; "),
            "and code": (new | {"src/a.py": "b"}, WAITING, f"{NO_CARD} (#12 has none)"),
            "two cards": (new | {path: plan("src/a.py")}, WAITING, NO_CARD),
        }
        for name, (files, answer, words) in cases.items():
            with self.subTest(name):
                github = self.pull(self.repo.change(files), "Refs #12 (the card)")
                check = self.look("N5", answer, github)
                self.assert_first("N5", words, check)
                if GREW in words:
                    self.assertIn("- new on the list: `src/b.py`", check["output"]["summary"], "N5")
        with self.subTest("a person's own"):
            github = self.pull(self.repo.change({"src/b.py": "b"}), "Mine", PERSON)
            check = self.look("N5", PASSES, github)
            self.assertNotIn("card", check["output"]["title"].lower(), "N5: the title is as today")
            self.assertIn("Not compared with a card", check["output"]["summary"], "N5: it is said")

    def test_n5_a_project_whose_settings_name_no_cards_is_answered_as_today(self):
        commit = self.repo.change({"src/b.py": "b"})
        for first in (FIRST, "", None):
            with self.subTest(first):
                check = self.look("N5", PASSES, self.pull(commit, first), cards="")
                self.assertNotIn("card", str(check["output"]).lower(), "N5: no card is named")
                self.assertEqual(f"jobs passed at {self.repo.main}", check["external_id"], "N5")
