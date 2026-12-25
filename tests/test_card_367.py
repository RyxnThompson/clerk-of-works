"""The card for issue #367 (work/367/card.md), as tests. Each marked test fails today; the marks
come off in the pull request that builds it. Those without a mark are controls that pass today.

What these show: the files are there, each rule's words stand in the place the card gives, the
places that a plan replaces are named on both sides, and what a file points to exists. **What they
do not show: that a session does what a file says.** The dry runs and a real loop show that.

`python3 tests/test_card_367.py <commit>` is for the builder and the reviewer, and no test: it
prints every sentence that engineer.md and reviewer.md held at that commit and no longer hold.
All of it runs on Windows too.
"""

import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.loop import cli, evidence, start, tokens  # noqa: E402
from tools.loop_guard import rules  # noqa: E402

LOOP = ROOT / "tools" / "loop"
CARD = ROOT / "work" / "367" / "card.md"
BASE = {"planner.md": "engineer.md", "challenger.md": "reviewer.md"}
# The places that a plan replaces something in: one row and one mark for each, and no other.
REPLACED = {
    "planner.md": (1, 4, 5, 6, 8, 10, 12, 14, 15),
    "challenger.md": (1, 3, 4, 5, 6, 10),
}
NOT_BUILT = unittest.expectedFailure  # the marks: the build takes each one off

# The rules, by the number the card gives them: where each stands, and its fixed words. A place is
# a heading, or `Step 5`, or a lettered step, or "" for anywhere in the file.
PLACE = "card, One place for each rule"  # the card's headings, for what fails
BRIEF = "card, The short brief"
START = ("`work/<n>/card.md`", "`start: when merged`", "`merge: ryan`", "`loop-build`")
START += ("`refs #<n> (the card; nothing is built)`",)
RULES = {
    "P1": ("planner.md", "Step A", ("before you plan", "one comment on the issue")),
    "P2": ("planner.md", "Step B", ("`ran`, `read` or `relayed`", "a fact that the card rests on")),
    "P3": ("planner.md", "Step C", ("at least three ways", "a decision for Ryan")),
    "P4": ("planner.md", "Step E", ("at most 10", "names its card line", "what no test shows")),
    "P5": ("planner.md", "Step F", ("throwaway version", "one false belief", "30 minutes")),
    "P6": (
        "planner.md",
        "Step G",
        ("fresh sub-agent", "left out and why", "did not try", "60 minutes"),
    ),
    "P7": (
        "planner.md",
        "The card",
        ("450 words", "at most three decisions", "never over 50", *START),
    ),
    "P8": (
        "planner.md",
        "The card",
        ("an earlier card promised", "its new expected answer", "starts `refs`"),
    ),
    "C1": ("challenger.md", "Step A", ("one comment on the issue",)),
    "C2": ("challenger.md", "Step B", ("your own list", "at least twelve")),
    "C3": ("challenger.md", "Step C", ("read it cold", "where you would have to guess")),
    "C4": ("challenger.md", "Step D", ("every item of the issue",)),
    "C5": ("challenger.md", "Step E", ("from the card alone", "careless versions", "30 minutes")),
    "C6": ("challenger.md", "The work", ("45 minutes", "never given for want of time")),
    "C7": ("challenger.md", "Blocking means", ("a guess left open", "for the wrong reason")),
    "E1": (
        "engineer.md",
        "Step 5",
        ("the tests of the card you build", "never for squeezing", "one false belief for each"),
    ),
    "E2": (
        "engineer.md",
        "Step 6",
        ("fresh sub-agent", "not work on controls", "read that change's card or issue"),
    ),
    "R1": (
        "reviewer.md",
        "Step 5",
        ("every edit to an earlier card's test", "hardest to follow", "30 minutes"),
    ),
    "B1": (
        "both",
        "When a command is refused",
        ("a post that is refused", "if it only reads, leave it out"),
    ),
}
FORMS = {
    "planner.md": (
        "PLANNER",
        [
            "Goal",
            "Decided, and not to be reopened",
            "Known",
            "To settle",
            "Limits",
            "Must never happen",
        ],
    ),
    "challenger.md": (
        "CHALLENGER",
        ["Goal, and the worst result", "Read for your own list", "Look hard at", "Limits"],
    ),
}


def flat(text: str) -> str:
    """One line, small letters, no bold: so that neither a wrap nor a capital hides a rule."""
    return " ".join(text.replace("**", "").split()).lower()


def innermost(text: str) -> list[tuple[str, str]]:
    """Each line with the step it is in, or the heading if none. A fence's lines start nothing."""
    found, place, fence = [], "", False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence and (title := re.match(r"##+ (.+)", line)):
            place = title[1].strip()
        elif not fence and (number := re.match(r"([0-9]+|[A-Z])\. ", line)):
            place = f"Step {number[1]}"
        found.append((place, line))
    return found


def places(text: str) -> dict[str, str]:
    """The text of each step, and of each heading with its steps."""
    found: dict[str, list[str]] = {}
    heading = ""
    for place, line in innermost(text):
        heading = heading if place.startswith("Step ") else place
        for one in {heading, place}:
            found.setdefault(one, []).append(line)
    return {place: "\n".join(lines) for place, lines in found.items()}


def sentences(text: str) -> list[str]:
    text = re.sub(r"\*\*In a plan:\*\* \[[^]]*\]\([^)]*\)\.?", "", text)
    parts = re.split(r"(?<=[.:?])\*{0,2}\s+|\n\s*\n|\n\s*(?:[-*|]|[0-9]+\.)\s", text)
    found = [one.strip(" *|") for one in map(flat, parts)]
    return [one for one in found if re.search("[a-z]", one)]


class Card367(unittest.TestCase):
    def text(self, name: str) -> str:
        path = LOOP / name
        self.assertTrue(path.is_file(), f"card, files: tools/loop/{name} is not there")
        return path.read_text(encoding="utf-8")

    @NOT_BUILT
    def test_files_both_files_are_there_and_git_takes_them(self):
        for new, old in BASE.items():
            with self.subTest(new):
                self.assertIn(f"]({old})", self.text(new), f"{PLACE}: {new} leads to {old}")
                self.assertIn(f"]({new})", self.text(old), f"{PLACE}: {old} leads to {new}")
                asked = ["git", "check-ignore", "-q", "--no-index", f"tools/loop/{new}"]
                ignored = subprocess.run(asked, cwd=ROOT, check=False).returncode
                self.assertEqual(ignored, 1, f"{PLACE}: .gitignore lets in {new}")

    @NOT_BUILT
    def test_n1_each_rule_stands_in_its_place(self):
        for number, (file, place, words) in RULES.items():
            for name in BASE.values() if file == "both" else [file]:
                held = flat(places(self.text(name)).get(place, ""))
                for word in words:
                    with self.subTest(rule=number, file=name, words=word):
                        self.assertIn(flat(word), held, f"card, {number}: {name}, {place}")

    @NOT_BUILT
    def test_n1_a_wait_that_runs_out_stops_nobody(self):
        """The hours stand in the two old files, the same for a build and a plan."""
        for new, old in BASE.items():
            hours = {int(one) for one in re.findall(r"\b([0-9]+) hours", self.text(old))}
            self.assertEqual(hours, {4, 6}, f"card, W1: the waits in {old}")
            self.assertNotRegex(self.text(new), r"\bhours?\b", f"card, W1: {new} never says hour")
        kept = {"engineer.md": {13: "6 hours from the newest `ready`", 15: "4 hours"}}
        kept["reviewer.md"] = {4: "4 hours after that", 9: "6 hours from the newest `ready`"}
        for old, waits in kept.items():
            for step, hours in waits.items():
                held = flat(places(self.text(old))[f"Step {step}"])
                self.assertIn(hours, held, f"card, W1: {old}, step {step}")
        engineer, reviewer = flat(self.text("engineer.md")), flat(self.text("reviewer.md"))
        held = flat(places(self.text("engineer.md"))["Step 15"])
        self.assertIn("starts `@ryxnthompson`", held, "card, W2: how he hears of it")
        self.assertIn("never post a stop", held, "card, W2: step 15 leaves")
        self.assertNotIn("waiting time runs out. then stop", engineer, "card, W2: exit code 5")
        self.assertNotIn("stops when no review comes", reviewer, "card, W2: step 10")

    @NOT_BUILT
    def test_n2_what_a_plan_replaces_is_named_on_both_sides(self):
        for new, old in BASE.items():
            with self.subTest(new):
                table = self.text(new).partition(f"| In `{old}` | In a plan |")[2]
                table = table.split("\n\n")[0].replace("`", "")
                rows = re.findall(r"^\| (?!-)([^|]+?) \|", table, re.MULTILINE)
                named = [(re.match(r"Step [0-9]+", row) or [row])[0] for row in rows]
                wanted = [f"Step {number}" for number in REPLACED[new]]
                wanted.append("What the brief must supply")
                mark = f"**In a plan:** [{new}]({new})"
                marked = {place for place, line in innermost(self.text(old)) if mark in line}
                for cells in re.findall(r"^\| (?!-)(.+) \|$", table, re.MULTILINE):
                    said = flat(cells).partition(" | ")[2]
                    form = r"\bstays: all( but \S| \(|[.:;,]|$)"
                    if re.match(r"Step 1\b", cells):  # the only place that goes whole
                        form = r"^all of it\b"
                    self.assertRegex(said, form, f"card, N2: {new}, what stays of: {cells}")
                self.assertCountEqual(named, wanted, f"card, N2: the rows of {new}")
                self.assertCountEqual(marked, wanted, f"card, N2: the marks in {old}")

    @NOT_BUILT
    def test_n2_no_long_sentence_stands_in_a_new_file_and_an_old_one(self):
        """Word for word only. The same rule in other words is for the dry runs and the review."""
        for new in BASE:
            for old in BASE.values():
                both = set(sentences(self.text(new))) & set(sentences(self.text(old)))
                long = sorted(one for one in both if len(one.split()) >= 10)
                self.assertEqual(long, [], f"card, N2: said in {new} and in {old}")

    @NOT_BUILT
    def test_n3_no_new_file_shows_a_way_to_decide(self):
        """It finds commands. A sentence that gives a right in plain words is for the review."""
        ways = (r"clerk accept", r"ready_for_review", r"/merge\b", r"\bAPPROVE\b", r"auto_merge")
        ways += (r"tools\.loop\.start card", r"gh workflow run", r"--no-verify", r"/dispatches")
        for new in BASE:
            text = self.text(new)
            self.assertIn("this file is guidance", flat(text), f"card, N3: {new} says what it is")
            for way in ways:
                self.assertNotRegex(text, way, f"card, N3: {new} shows how to decide or start")

    @NOT_BUILT
    def test_files_what_the_files_point_to_exists(self):
        parsers = {"wait": cli._parser(), "evidence": evidence._parser()}
        parsers |= {"start": start._parser(), "tokens": tokens._parser("a/b")}
        for new, old in BASE.items():
            text, steps = self.text(new), places(self.text(old))
            for link in re.findall(r"\]\(([^)#]+)\)", text):
                self.assertTrue((LOOP / link).is_file(), f"{PLACE}: {new} links to {link}")
            for path in re.findall(r"`((?:tools|docs|src|tests)/[^`<>\s]+)`", text):
                self.assertTrue((ROOT / path).exists(), f"{PLACE}: {new} names {path}")
            for number in re.findall(r"\b[Ss]tep ([0-9]+)", text):
                self.assertIn(f"Step {number}", steps, f"{PLACE}: {new}, a step of {old}")
            for letter in re.findall(r"\b[Ss]teps? ([A-Z])\b", text):
                self.assertIn(f"Step {letter}", places(text), f"{PLACE}: {new}, its own step")
            own = {place for place in places(text) if re.fullmatch("Step [A-Z]", place)}
            wanted = {f"Step {one}" for one in ("ABCDEFG" if new == "planner.md" else "ABCDE")}
            self.assertEqual(own, wanted, f"{PLACE}: the steps of {new}")
            for tool, given in re.findall(r"tools\.loop\.(\w+)( [^`\n)]+)", text):
                words = shlex.split(re.sub(r"<[^>]*>", "1", given))
                with self.subTest(command=f"{tool}{given}"):
                    self.assertTrue(parsers[tool].parse_args(words), f"{PLACE}: it is not taken")

    @NOT_BUILT
    def test_brief_the_short_brief_has_its_parts_and_the_guard_takes_it(self):
        for new, (role, parts) in FORMS.items():
            with self.subTest(new):
                fences = re.findall(r"^```text\n(.*?)^```$", self.text(new), re.M | re.S)
                self.assertEqual(len(fences), 1, f"{BRIEF}: one form in {new}")
                self.assertEqual(re.findall(r"^## (.+)$", fences[0], re.M), parts, f"{BRIEF}")
                form = fences[0].replace("<n>", "367").replace("<date>", "20261225")
                first, rest = form.replace("<time>", "1649").split("\n", 1)
                taken = rules._BRIEF_ID.match(first)
                self.assertTrue(taken, f"{BRIEF}: the guard does not take the id in {new}")
                self.assertEqual(taken[2], "367", f"{BRIEF}: the guard reads the issue's number")
                self.assertIn(f"\n{role}: issue #367", f"\n{rest}", f"{BRIEF}: the role's line")
                self.assertIn(f"\nInstructions: tools/loop/{new} on main\n", rest, f"{BRIEF}")
                self.assertIn("\nModels: ", rest, f"{BRIEF}: both models")

    def test_control_the_never_lists_stay(self):
        """What the two old files forbid today, they forbid after."""
        both = ("Approve, request changes or merge.", "Run `clerk accept` or write a")
        both += ("Use `--no-verify`, or weaken a test.", "Print a secret value.")
        both += ("Create a repository, app or token", "Write to any other issue or pull request.")
        own = {"engineer.md": (), "reviewer.md": ("Push code.",)}
        for old, more in own.items():
            never = places(self.text(old))["Never"]
            for line in both + more:
                self.assertIn(f"- {line}", never, f"card, N3: {old} no longer says: {line}")

    def test_control_the_card_gives_every_fixed_word(self):
        """Or the builder would learn of a word only from a test that fails."""
        self.assertTrue(CARD.is_file(), "the card is not there")
        lines = {
            found[1]: flat(line)
            for line in CARD.read_text(encoding="utf-8").splitlines()
            if (found := re.match(r"\| ([PCERB][0-9]+) \|", line))
        }
        self.assertEqual(set(lines), set(RULES), "the card and the tests list other rules")
        for number, (file, place, words) in RULES.items():
            for word in (*words, *([] if file == "both" else [file]), place):
                self.assertIn(flat(word), lines[number], f"{number}: not on its line of the card")


def lost(commit: str) -> int:
    """Print what each old file said at that commit and no longer says, one sentence a line."""
    for old in BASE.values():
        asked = ["git", "show", f"{commit}:tools/loop/{old}"]
        before = subprocess.run(asked, cwd=ROOT, capture_output=True, check=True).stdout
        now = set(sentences((LOOP / old).read_text(encoding="utf-8")))
        for one in sentences(before.decode("utf-8")):
            if one not in now:
                print(f"{old}: {one}")
    return 0


if __name__ == "__main__":
    sys.exit(lost(sys.argv[1]) if len(sys.argv) == 2 else unittest.main())
