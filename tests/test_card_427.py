"""The card for issue #427 (work/427/card.md), as tests. The marked ones fail today, because one
line can hang the code reader or crash it; the marks come off in the pull request that builds it.
The three without a mark pass today and must go on passing: they hold what main answers.

Anything that can be slow runs in a process of its own, which is stopped after a time limit. No
line that hangs is written in this file: each is put together as the test runs."""

import hashlib
import json
import random
import subprocess
import sys
import unittest

from clerk_of_works import code
from tests.helpers import TempRepo

until_built = unittest.expectedFailure
SHORT_LIMIT, LIMIT = 10, 25  # a version in step with the length needs about 1 and 5
CHILD = """
import json, sys
from clerk_of_works import code
for path, text in json.load(sys.stdin):
    try:
        found = [(f.name, f.start, f.parameters, f.nesting) for f in code.functions(path, text)]
        answer = [code.mask(path, text)[0], found, code.private_definitions(path, text)]
    except RecursionError:
        answer = "RecursionError"
    print(json.dumps(answer), flush=True)
"""

# After each long line: a function that must still be found, so nothing is read in part.
LAST = "\nvoid last(a, b) { if (a) {} }"
FOUND = ["last", 2, 2, 1]
DEEP = 2_000


def same(line: str, *before: list) -> tuple[str, str, list]:
    """A line that holds no string or comment, and the functions in it."""
    return line, line, list(before)


# Hangs today with 120 to 1,000 characters: the line, how it is masked, the functions in it.
SHORT = {
    "holes in .js": ("a.js", '"${' * 40 + "; f()", "____${" * 20 + "; f()", []),
    "holes in .ts, then a quote": ("a.ts", '"${' * 41 + ';"', "____${" * 20 + "_____", []),
    "holes in .tf": ("a.tf", '"${' * 40, "____${" * 20, []),
    "holes in .rb": ("a.rb", '"#{' * 40, "____" + " " * 116, []),
    "holes in .kt": ("a.kt", '"${' * 40 + "; f()", "____${" * 20 + "; f()", []),
    "blanks after function": ("a.js", *same("function" + " " * 1_000 + "] {}")),
    "a comment after function": (
        "a.js",
        "function /*" + "a" * 1_000 + "*/] {}",
        "function " + " " * 1_004 + "] {}",
        [],
    ),
    "blanks after func": ("a.go", *same("func" + " " * 1_000 + "] {}")),
    "tabs and line ends after func": (
        "a.go",
        "func" + " \t" * 500 + "\n" * 500 + "] {}",
        "func" + " \t" * 500,
        [],
    ),
}
LONG_STRINGS = {
    "holes that never close": ("a.js", 'x = "' + "${" * 50_000, "x = _" + "__" * 50_000, []),
    "holes, then the quote": (
        "a.js",
        'x = "' + "${" * 50_000 + '"; y',
        "x = _" + "__" * 50_000 + "_; y",
        [],
    ),
    "strings in holes": ("a.js", '"${' * 40_000, "____${" * 20_000, []),
    "a regex that never closes": ("a.js", *same("x " + "=/[a" * 25_000)),
    "strings in Python": ("a.py", "x = [" + '"a",' * 250_000 + "]", None, []),
    "a long string, then an arrow": (
        "a.js",
        'f("' + "a" * 100_000 + '", (x) + y => {})',
        "f(" + "_" * 100_002 + ", (x) + y => {})",
        [["", 1, 1, 0]],
    ),
}
LONG_BLOCKS = {
    "blocks in blocks, .js": ("a.js", *same("{a:" * 50_000 + "}" * 50_000)),
    "blocks in blocks, .java": ("a.java", *same("{" * 60_000 + "}" * 60_000)),
    "objects in one call": ("a.js", *same("f(" + "{a:1}," * 25_000 + ");")),
    "functions on one line": ("a.java", *same("f(){}" * 20_000, *[["f", 1, 0, 0]] * 20_000)),
    "an object, then arrows": (
        "a.js",
        *same("f({" + "a:1," * 35_000 + "}, c=>c.x, d => {})", ["", 1, 1, 0]),
    ),
    "a long word before a block": ("a.java", *same("a" * 100_000 + ", (b) {}")),
    "blanks in the parameters": (
        "a.java",
        *same("void f(" + " " * 100_000 + "x) {}", ["f", 1, 1, 0]),
    ),
    "blanks after function": ("a.js", *same("function" + " " * 100_000 + ";")),
    "the word private": ("a.java", *same("private " * 15_000 + ";")),
}

# What main answers on short texts. A quick fix gets some of these wrong.
MASKED = {
    ("a.js", 'a("${b("c")}", d)'): "a(___________, d)",
    ("a.js", 'a("${b", c); d("e}")'): "a(_________________)",
    ("a.js", "a(\"${'}'}\", b)"): "a(________, b)",
    ("a.js", 'a("${\'}", b)'): "a(______, b)",
    ("a.js", "a('${b', \"}\")"): "a(_____, ___)",
    ("a.js", 'a("${"\\"}"}", b)'): "a(__________, b)",
    ("a.js", "x = `${a\n}` + b"): "x = ____\n__ + b",
    ("a.js", 'x = "${{a}}" + "${{a}" + b'): "x = ________ + _______ + b",
    ("a.js", 'x = "${{a} + "y"}" + b'): "x = ______________ + b",
    ("a.js", 'x = "${a}"\ny = "${b("c")}" + d'): "x = ______\ny = ___________ + d",
    ("a.js", "x = /[/]/ + /a\\/b/ + /c"): "x = _____ + ______ + /c",
    ("a.js", "x = /[a + /b/ + c"): "x = /[a + ___ + c",
    ("a.rb", 'a "#{b "}"}" + c'): "a __________ + c",
    ("a.rs", "f<'a>('b', \"${'\", 'c')"): "f<'a>(___, _____, ___)",
    ("a.go", 'x := `\\` + "\\"" + y'): "x := ___ + ____ + y",
    ("a.tf", 'a = "${b("c")}" # d'): "a = ___________    ",
    ("a.py", 'a = "b" + """c\nd""" # e'): "a = ___ + ____\n____    ",
}
FUNCTIONS = {
    ("a.js", "const a = async (b, c) => { if (b) { while (c) {} } }"): [("a", 2, 2, 3)],
    ("a.js", "constfoo = x => {}"): [("foo", 1, 0, 1)],
    ("a.js", "f({a: 1}, function (b, c) { return {d: 1} })"): [("", 2, 1, 1)],
    ("a.js", "f(function (a = {}) {}, {b: 1})"): [("", 1, 0, 1)],
    ("a.js", "f((a:b) -> c, (d, e): T => {})"): [("", 1, 0, 1)],
    ("a.js", "function a() {} function b(c) { if (c) {} }"): [("a", 0, 0, 2), ("b", 1, 1, 2)],
    ("a.js", "f((a, b): c = d => {})"): [("", 1, 0, 1)],
    ("a.ts", "function a(this: B, c) {}"): [("a", 1, 0, 1)],
    ("a.js", "f(a : => {})"): [("", 1, 0, 1)],
    ("a.js", "f(function (a) function {}"): [("", 1, 0, 1)],
    ("a.kt", "fun a(b: C)\n  d {}"): [],
    ("a.java", "x = new A\n    <T>(b) {}"): [("A", 1, 0, 1)],
    ("a.java", "x = new A\n<T>(b) {}"): [],
    ("a.java", "class A { int a(  B  b,  C c ) { for (;;) {} } }"): [("a", 2, 1, 2)],
    ("a.go", "func (r R) a[T any](b T) error {\nif b {}\n}"): [("a", 1, 1, 2)],
    ("a.kt", "fun <T>  A.b(c: T) = d\nfun e(f: G): H {}"): [("e", 1, 0, 1)],
    ("a.rs", "fn a<'b>(&mut self, c: &'b str) -> D { match c { _ => {} } }"): [("a", 1, 1, 2)],
    ("a.rb", "def a(b)\nif b\nwhile c\nend\nend\nend"): [("a", 1, 2, 3)],
}
PRIVATE = {
    ("a.java", "@A private B<C> private d (E e) {"): [("B", 1)],
    ("a.java", "private @A private int b(int c) {"): [("b", 1)],
    ("a.java", "private void a(@B C c) {"): [("a", 1)],
    ("a.js", "function  *  a() {}\nasync function b() {}"): [("a", 1), ("b", 2)],
}

# Random short texts: a fingerprint of all that main answers, for each language. Not Python,
# whose own reader differs from one version of Python to the next.
SIGNS = "\"'`\\{}{}()()[]/<>=:;,.&*@$#a \n"
WORDS = (
    *("${", "#{", "${", '"${', "'${", "`${", '}"', "/[", "//", "/*", "*/", "=>", "->", "||", "  "),
    *("b1", "<T>", "(a, b)", "{a: 1}", "if (", "<<A", '"""', "'''", '@"', "self", "use (x)"),
    *("function ", "func ", "fn ", "fun ", "def ", "end ", "private ", "const ", "let ", "new "),
    *("function a(", "func a(", "fn a(", "fun a(", "def a(", "int a(", "a => {", ") {", ") {", "}"),
)
PIECES = (*SIGNS, *WORDS)
FINGERPRINTS = {
    ".js": "522ecf3de7b7",
    ".ts": "522ecf3de7b7",
    ".go": "c3daefc186ab",
    ".rs": "496897dc78a5",
    ".kt": "273266cd3039",
    ".swift": "31ec24c04ecc",
    ".scala": "d962a630e568",
    ".php": "c071711834f0",
    ".java": "22c02f994161",
    ".cs": "4803b62717de",
    ".c": "22c3ea3d1374",
    ".dart": "87bd06c18b9d",
    ".rb": "10e5816aa975",
    ".tf": "97322922c68a",
}


def answer(path: str, text: str) -> list:
    found = [
        (f.name, f.start, f.end, f.parameters, f.nesting, f.complexity, f.code_lines)
        for f in code.functions(path, text)
    ]
    return [code.mask(path, text), found, code.private_definitions(path, text)]


def fingerprint(suffix: str) -> str:
    chance, held = random.Random(427), hashlib.sha256()
    for _ in range(1_500):
        size = 1 + int(chance.random() * 16)
        chosen = [PIECES[int(chance.random() * len(PIECES))] for _ in range(size)]
        end = ("", " {", " => {", "\n}")[int(chance.random() * 4)]
        held.update(json.dumps(answer("a" + suffix, "".join(chosen) + end)).encode())
    return held.hexdigest()[:12]


def answers(texts: list[tuple[str, str]], limit: int) -> list:
    """What each text gives, in order, for as many as there was time for."""
    command, given = [sys.executable, "-c", CHILD], json.dumps(texts).encode()
    try:
        done = subprocess.run(command, input=given, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired as late:
        said = late.stdout or b""
    else:
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors="replace")[-2_000:])
        said = done.stdout
    whole = said[: said.rfind(b"\n") + 1]  # a line cut short by the stop is no answer
    return [json.loads(line) for line in whole.splitlines()]


class Card427(unittest.TestCase):
    def in_time(self, cases: dict[str, tuple], limit: int, card: str) -> None:
        """Each line gives its answer, and the function after it is found, within the limit."""
        found = answers([(path, line + LAST) for path, line, *_ in cases.values()], limit)
        for number, (name, (path, _, masked, before)) in enumerate(cases.items()):
            if number == len(found):
                self.fail(f"{card}: no answer within {limit} s, stopped at: {name}")
            self.assertNotEqual(found[number], "RecursionError", f"{card}: {name}")
            line, functions, private = found[number]
            # Not assertEqual: it would print a line of 100,000 characters.
            self.assertTrue(masked in (None, line), f"N1: masked wrongly: {name}")
            if path.endswith((".js", ".ts", ".java")):
                self.assertTrue(functions == [*before, FOUND], f"N3: functions of: {name}")
            self.assertEqual(private, [], f"N1: private definitions of: {name}")

    def test_n1_strings_and_holes_read_the_same(self):
        for (path, text), masked in MASKED.items():
            with self.subTest(path=path, text=text):
                self.assertEqual("\n".join(code.mask(path, text)), masked, "N1")

    def test_n1_functions_are_the_same(self):
        for (path, text), wanted in FUNCTIONS.items():
            with self.subTest(path=path, text=text):
                found = code.functions(path, text)
                numbers = [(f.name, f.parameters, f.nesting, f.complexity) for f in found]
                self.assertEqual(numbers, wanted, "N1")
        for (path, text), wanted in PRIVATE.items():
            with self.subTest(path=path, text=text):
                self.assertEqual(code.private_definitions(path, text), wanted, "N1")

    def test_n1_random_texts_give_the_same(self):
        for suffix, wanted in FINGERPRINTS.items():
            with self.subTest(suffix):
                self.assertEqual(fingerprint(suffix), wanted, f"N1: some {suffix} text differs")

    @until_built
    def test_n2_a_short_line_is_read_in_time(self):
        self.in_time(SHORT, SHORT_LIMIT, "N2")

    @until_built
    def test_n2_long_strings_are_read_in_time(self):
        self.in_time(LONG_STRINGS, LIMIT, "N2")

    @until_built
    def test_n2_long_blocks_are_read_in_time(self):
        self.in_time(LONG_BLOCKS, LIMIT, "N2")

    @until_built
    def test_n2_deep_holes_do_not_crash(self):
        cases = {}
        for path, hole in (("a.js", "${"), ("a.tf", "${"), ("a.rb", "#{")):
            line = f'"{hole}' * DEEP + "a" + '}"' * DEEP
            cases[f"holes that close, {DEEP} deep, {path}"] = (path, line, "_" * len(line), [])
        self.in_time(cases, SHORT_LIMIT, "N2")

    @until_built
    def test_n3_a_commit_ends_and_the_next_line_is_checked(self):
        command = [sys.executable, "-m", "clerk_of_works", "check", "--staged"]
        with TempRepo() as repo:
            repo.stage("short.js", '"${' * 40 + "\nconsole.log(1)\n")
            repo.stage("long.js", "f(" + "{a:1}," * 30_000 + ");\nconsole.log(1)\n")
            try:
                done = subprocess.run(
                    command, cwd=repo.root, capture_output=True, timeout=SHORT_LIMIT
                )
            except subprocess.TimeoutExpired:
                self.fail(f"N2: `clerk check --staged` had not ended after {SHORT_LIMIT} s")
        said = done.stdout.decode(errors="replace")
        for name in ("short.js", "long.js"):
            self.assertIn(f"{name}:2 [warn] debug-statements", said, f"N3: {said[-500:]}")


if __name__ == "__main__":
    unittest.main()
