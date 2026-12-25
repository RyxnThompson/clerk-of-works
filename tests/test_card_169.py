"""The card for issue #169 (work/169/card.md), as tests. The marked ones fail today, because one
long line takes the secret scan minutes; the marks come off in the pull request that builds it.
The two without a mark pass today and must go on passing: they hold what main answers.

Anything that can be slow runs in a process of its own, which is stopped after LIMIT seconds.
A version that keeps in step with the length needs about one second for all the lines of a test."""

import json
import re
import subprocess
import sys
import unittest

from clerk_of_works.checks.secrets import scan_line
from clerk_of_works.findings import mask
from tests.helpers import FAKE_AWS_KEY, TempRepo

until_built = unittest.expectedFailure

LIMIT = 15
CHILD = """
import json, sys
from clerk_of_works.checks.secrets import scan_line
from clerk_of_works.findings import mask
work = {"scan": scan_line, "mask": mask}[sys.argv[1]]
for line in json.load(sys.stdin):
    print(json.dumps(work(line)), flush=True)
"""
# Prints every pattern that these two files compile as they are loaded.
PATTERNS = """
import json, re, sys
files, held, compile = ("clerk_of_works.checks.secrets", "clerk_of_works.findings"), [], re.compile
def kept(pattern, *flags, **named):
    if sys._getframe(1).f_globals["__name__"] in files:
        held.append(pattern)
    return compile(pattern, *flags, **named)
re.compile = kept
import clerk_of_works.checks.secrets
print(json.dumps(held))
"""

# Put together here, so that this file holds no secret.
VALUE = "Zq8wXv3" + "Lp0RtB6n"
SET = f' = "{VALUE}"'
LOGIN = f"://admin:{VALUE}@db.internal.net/x"
WEB_TOKEN = ".".join(["eyJ" + "hbGciOiJIUzI1", "eyJ" + "zdWIiOiIxMjM0", "SflKxwRJSM" + "eKKF2QT4"])
PASSWORD, URL = "hard-coded password", "credentials in URL"
WEB, AWS = "JSON web token", "AWS access key"

# One long stretch of each kind that is slow today, or that would defeat a half-made fix.
LONG = {
    "letters": "A" * 100_000,
    "hex": "f3" * 50_000,
    "a letter and a dot": "a." * 50_000,
    "a letter and a plus": "a+" * 50_000,
    "a letter and a dash": "a-" * 50_000,
    "the start of a web token, with a dash": "eyJ-" * 150_000,
    "the start of a web token, with a dot": "eyJaaaaaaaaaa.a-" * 40_000,
    "digits": "1" * 100_000,
    "a digit and a dot": "1." * 50_000,
    "accented letters": "\u00e9" * 100_000,
    "an accent and a letter": "\u00e9a" * 50_000,
    "dashes": "-" * 100_000,
    "short settings": "x=1;" * 25_000,
    "spaces after a letter": "a" + " " * 100_000,
}

# What main answers on short lines. A quick fix gets some of these wrong.
SAME = {
    "two dashes before the key": (f"--password{SET}", PASSWORD),
    "a flag before the key": (f"-Dpassword{SET}", PASSWORD),
    "a dot before the key": (f".password{SET}", PASSWORD),
    "a digit before the key": (f"1password{SET}", PASSWORD),
    "an accent before the key": (f"\u00e9password{SET}", PASSWORD),
    "a key over 80 characters": (f"{'x' * 81}password{SET}", PASSWORD),
    "a key inside a value that a number names": (f"9='password='{VALUE}'", PASSWORD),
    "a key right after another setting": (f'name="{VALUE}"password{SET}', PASSWORD),
    "a URL with a password": (f"https{LOGIN}", URL),
    "a URL in capitals": (f"HTTPS{LOGIN}", URL),
    "a URL with an old letter s": (f"\u017fsh{LOGIN}", URL),
    "a dash before the URL": (f"-https{LOGIN}", URL),
    "a number before the URL": (f"1.https{LOGIN}", URL),
    "a sample word before the URL, not in it": (f"1test.https{LOGIN}", URL),
    "a sample word in the URL": (f"test+https{LOGIN}", None),
    "an underscore before the URL": (f"_https{LOGIN}", None),
    "a web token": (WEB_TOKEN, WEB),
    "a dot and a false start before the web token": (f"eyJx.{WEB_TOKEN}", WEB),
    "a start inside a word before the web token": (f"aeyJ-{WEB_TOKEN}", WEB),
    "a sample word before the web token": (f"test-{WEB_TOKEN}", WEB),
    "a sample word joined to the web token": (f"test_{WEB_TOKEN}", None),
}
MASKED = {
    f"a https{LOGIN} b": "a https://***@db.internal.net/x b",
    f"1test.https{LOGIN}": "1test.https://***@db.internal.net/x",
    f"-ftp://{VALUE}@files.net": "-ftp://***@files.net",
    f"_ftp://{VALUE}@files.net": f"_ftp://{VALUE}@files.net",
    f"a test-{WEB_TOKEN} b": "a test-*** b",
    f"{FAKE_AWS_KEY}, {WEB_TOKEN} {WEB_TOKEN}": "***, *** ***",
    f"https{LOGIN} " * 3: "https://***@db.internal.net/x " * 3,
}


def answers(work: str, lines: list[str]) -> list:
    """What each line gives, in order, for as many as there was time for."""
    command = [sys.executable, "-c", CHILD, work]
    try:
        done = subprocess.run(
            command, input=json.dumps(lines).encode(), capture_output=True, timeout=LIMIT
        )
    except subprocess.TimeoutExpired as late:
        said = late.stdout or b""
    else:
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace"))
        said = done.stdout
    whole = said[: said.rfind(b"\n") + 1]  # a line cut short by the stop is no answer
    return [json.loads(answer) for answer in whole.splitlines()]


class Card169(unittest.TestCase):
    def in_time(self, work: str, cases: dict[str, tuple[str, str | None]], card: str) -> None:
        """Each case's line gives its answer, and all of them within LIMIT."""
        found = answers(work, [line for line, _ in cases.values()])
        for number, (name, (_, wanted)) in enumerate(cases.items()):
            if number == len(found):
                self.fail(f"{card}: no answer within {LIMIT} s, stopped at: {name}")
            # Not assertEqual: it would print a line of 100,000 characters.
            self.assertTrue(found[number] == wanted, f"{card}: wrong answer on: {name}")

    def test_n1_short_lines_get_the_same_answer(self):
        for name, (line, kind) in SAME.items():
            with self.subTest(name):
                self.assertEqual(scan_line(line), kind, f"N1: {name}")
        with self.subTest("possessive patterns"):
            # Python 3.11.3 misses secrets with `*+` or `(?>`, and CI runs only a later 3.11.
            command = [sys.executable, "-c", PATTERNS]
            done = subprocess.run(command, check=True, capture_output=True, timeout=LIMIT)
            held = json.loads(done.stdout)
            self.assertIn(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----", held)
            for pattern in held:
                plain = re.sub(r"\\.|\[(?:\\.|[^\]\\])*\]", "c", pattern)  # no escapes, no sets
                self.assertNotRegex(plain, r"[*+?}]\+|\(\?>", "N1: a possessive pattern")

    @until_built
    def test_n2_a_long_line_is_scanned_in_time(self):
        self.in_time("scan", {name: (line, None) for name, line in LONG.items()}, "N2")

    @until_built
    def test_n2_a_commit_with_a_long_line_ends(self):
        command = [sys.executable, "-m", "clerk_of_works", "check", "--staged"]
        with TempRepo() as repo:
            repo.stage("clean.txt", "A" * 1_000_000 + "\n")
            repo.stage("held.txt", "A" * 1_000_000 + f" password{SET}\n")
            try:
                done = subprocess.run(command, cwd=repo.root, capture_output=True, timeout=LIMIT)
            except subprocess.TimeoutExpired:
                self.fail(f"N2: `clerk check --staged` had not ended after {LIMIT} s")
        said = done.stdout.decode(errors="replace")
        self.assertEqual(done.returncode, 1, f"N2: {said[-500:]}")
        self.assertIn(f"held.txt:1 [block] secrets: possible {PASSWORD}", said, "N2")
        self.assertNotIn("clean.txt", said, "N2")

    @until_built
    def test_n3_a_long_line_is_scanned_to_its_end(self):
        cases = {
            "after two million letters": ("A" * 2_000_000 + f" {FAKE_AWS_KEY}", AWS),
            "in the middle": (f"{LONG['hex']} password{SET} {LONG['hex']}", PASSWORD),
            "a key of 100,000 letters": (f"{LONG['letters']}_password{SET}", PASSWORD),
            "a URL after dots": (f"{LONG['a letter and a dot']} https{LOGIN}", URL),
            "a URL after digits and dots": (f"{LONG['a digit and a dot']}https{LOGIN}", URL),
            "a web token at the end": ("eyJ-" * 150_000 + f" {WEB_TOKEN}", WEB),
        }
        self.in_time("scan", cases, "N3")

    @until_built
    def test_n4_a_long_line_is_masked_in_time(self):
        cases = {name: (line, line) for name, line in LONG.items()}
        end = f"{LONG['a letter and a dot']} https{LOGIN}"
        cases["a URL after dots"] = (end, end.replace(f"admin:{VALUE}", "***"))
        self.in_time("mask", cases, "N4")

    def test_n4_the_same_text_is_masked(self):
        for line, wanted in MASKED.items():
            with self.subTest(wanted):
                self.assertEqual(mask(line), wanted, "N4")


if __name__ == "__main__":
    unittest.main()
