"""Programs on the shell reader's read-only list that can also write a file."""

from __future__ import annotations

import contextlib
import io
import json
import os
import time
import unittest
from pathlib import Path

from clerk_of_works import hooks, shell
from tests.helpers import TempRepo

WRITES = [
    """awk 'BEGIN{print "x" > "AGENTS.md"}'""",
    "awk -i inplace '{print}' AGENTS.md",
    "sed -n 'w AGENTS.md' README.md",
    "sed 's/test/x/w .clerk/config.toml' README.md",
    "sed -e 's/test/x/gw AGENTS.md' README.md",
    # From review: forms the first version missed.
    "sed -n 'wAGENTS.md' README.md",
    "sed 's/a/b/wAGENTS.md' README.md",
    "sed -n '$!w AGENTS.md' README.md",
    "sed 's|test|x|w AGENTS.md' README.md",
    "sed 's#test#x#w AGENTS.md' README.md",
    "sed '1e cp README.md AGENTS.md' README.md",
    "sed 's/x/cp README.md AGENTS.md/e' README.md",
    "sed -f edit.sed AGENTS.md",
    "sed -n '/x/{w AGENTS.md\n}' README.md",
    "awk -f prog.awk AGENTS.md",
    """awk '{ "cp README.md AGENTS.md" | getline }' README.md""",
    """awk 'BEGIN { system("cp README.md AGENTS.md") }'""",
    """awk 'BEGIN { c = "cp README.md AGENTS.md"; c | getline }'""",
    """awk -v c="tee AGENTS.md" '{ print | c }' README.md""",
    """awk -v f=AGENTS.md '{ print >> f }' README.md""",
    "uniq - AGENTS.md",
    "sort --out=AGENTS.md README.md",
    "sort --o AGENTS.md README.md",
    "sort --compress-program=./x AGENTS.md",
    "xxd README.md AGENTS.md",
    "xxd -c 8 README.md AGENTS.md",
    "less --log=AGENTS.md README.md",
    # Second review: a name glued to w with any delimiter or address, and awk strings.
    "sed 's#test#x#wAGENTS.md' README.md",
    "sed 's,test,x,wAGENTS.md' README.md",
    "sed -n '1wAGENTS.md' README.md",
    "sed -n '$!wAGENTS.md' README.md",
    "sed -n 'w.clerk/config.toml' README.md",
    "sed 's-test-cp README.md AGENTS.md-e' README.md",
    "sed 's#test#cp README.md AGENTS.md#e' README.md",
    "sed -ni 1d AGENTS.md",
    "sed -nf edit.sed AGENTS.md",
    "sed -ne 'w AGENTS.md' README.md",
    "sed -n '/x/{w AGENTS.md\n}' README.md",
    """awk 'BEGIN{print "a;b" > "AGENTS.md"}'""",
    """awk 'BEGIN{print "}" > "AGENTS.md"}'""",
    """awk 'BEGIN{print "a" \\\n > "AGENTS.md"}'""",
    """awk 'BEGIN{print /;/ > "AGENTS.md"}'""",
    """awk '/"/ { print > "AGENTS.md" } /"/' README.md""",
    """awk '/"/ { print "a;b" > "AGENTS.md" }' README.md""",
    """awk '{ print $1 / 2 > "AGENTS.md"; n = $2 / 3 }' README.md""",
    """awk 'BEGIN { printf "%s;\\n", "x" > "AGENTS.md" }'""",
    "uniq README.md AGENTS.md",
    "uniq -f 1 README.md AGENTS.md",
    "tree -o AGENTS.md",
    "xxd -r dump.hex AGENTS.md",
    "sort -oAGENTS.md README.md",
    "sort -uo AGENTS.md README.md",
    "sort -uoAGENTS.md README.md",
    "sort --output=AGENTS.md README.md",
    "find . -name README.md -fprintf AGENTS.md x",
    "find . -fprint0 AGENTS.md",
    "find . -fls AGENTS.md",
    "less -o AGENTS.md README.md",
    "git diff --output=AGENTS.md HEAD",
    "git log --output=.clerk/config.toml",
    "git show --output AGENTS.md HEAD",
    # Third review: whitespace anywhere in a sed command reads as it did.
    "sed -n '1  ,  $  w AGENTS.md' README.md",
    "sed -n '  /x/  w AGENTS.md' README.md",
    "sed '  s/a/b/  w AGENTS.md' README.md",
]
READS = [
    "cat AGENTS.md",
    "sed -n '1,20p' AGENTS.md",
    "sed -n '/w/p' AGENTS.md",
    "sed 's/now/then/' AGENTS.md",
    "awk '{print $1}' AGENTS.md",
    "awk -F: 'NR==1' .clerk/config.toml",
    "sed -n '2,$p' AGENTS.md",
    "sed -n '/^## /,/^$/p' AGENTS.md",
    "sed -n -e '1p' -e '$p' AGENTS.md",
    "sed -E 's/[[:space:]]+$//; /^$/d' AGENTS.md",
    "sed 's|rules|RULES|g' AGENTS.md",
    "sed '5q' AGENTS.md",
    "sed -n '$=' AGENTS.md",
    "awk 'NR>5' AGENTS.md",
    "awk 'length > 80' AGENTS.md",
    "awk '/a|b/' AGENTS.md",
    "awk '/a|b/ { print } END { print NR }' AGENTS.md",
    "awk -F: '$1 > 5 { print $2 }' .clerk/config.toml",
    "awk '{ if ($1 > 5) print; n++ } END { print n }' AGENTS.md",
    "uniq -c - ",
    "xxd -l 64 AGENTS.md",
    "xxd -c 8 AGENTS.md",
    "sort --reverse AGENTS.md",
    "less --line-numbers AGENTS.md",
    "sed -nE '1,5p' AGENTS.md",
    "sed -ne '1,5p' AGENTS.md",
    "sed -En '1p;$p' AGENTS.md",
    "sed -en AGENTS.md",
    "sed -n '/Red/{p;q}' AGENTS.md",
    "sed -n '1~2p' AGENTS.md",
    "sed -n '1p' -- AGENTS.md",
    """awk '{ print "a;b" } END { if (NR > 5) n = 1 }' AGENTS.md""",
    """awk '$0 ~ /a;b/ { n++ } END { if (n > 5) print n }' AGENTS.md""",
    """awk -F'|' '{print $2}' AGENTS.md""",
    "uniq AGENTS.md",
    "uniq -c -f 1 AGENTS.md",
    "sort -u AGENTS.md",
    "sort -t o -k 2 AGENTS.md",
    "tree .clerk",
    "xxd AGENTS.md",
    "less AGENTS.md",
    "find . -name AGENTS.md -print",
    "git diff HEAD -- AGENTS.md",
    "git log --oneline -- .clerk/config.toml",
    "git show HEAD:AGENTS.md",
    "sed -n '1  ,  5  p' AGENTS.md",
    "sed -n '  $  !  d  ' AGENTS.md",
    "sed -n '\t/x/\t,\t/y/\tp' AGENTS.md",
]


def _simple(command: str) -> shell.Simple:
    return shell.commands(command, Path("/repo"))[0]


def _decide(repo: TempRepo, command: str) -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo.root)}
    payload["session_id"] = command[:60]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class ReadOnlyListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)
        cls.repo.write("AGENTS.md", "# rules\n")
        cls.repo.write(".clerk/config.toml", "")
        cls.repo.git("add", "-A")
        cls.repo.git("commit", "-q", "-m", "project")

    def test_write_forms_are_not_read_only(self):
        for command in WRITES:
            with self.subTest(command):
                self.assertFalse(shell.read_only(_simple(command)))

    def test_read_forms_stay_read_only(self):
        for command in READS:
            with self.subTest(command):
                self.assertTrue(shell.read_only(_simple(command)))

    def test_a_write_form_naming_a_protected_file_is_blocked(self):
        for command in WRITES:
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn("[block] protected-paths", reason)

    def test_reading_a_protected_file_is_still_allowed(self):
        for command in READS:
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))

    def test_the_block_names_the_file_glued_into_the_script(self):
        for command, path in (
            ("sed 's,test,x,wAGENTS.md' README.md", "AGENTS.md"),
            ("sed -n '$!w.clerk/config.toml' README.md", ".clerk/config.toml"),
            ("cd .clerk && sed -n 'wconfig.toml' ../README.md", ".clerk/config.toml"),
        ):
            with self.subTest(command):
                self.assertIn(f"{path} [block] protected-paths", _decide(self.repo, command)[1])

    def test_a_long_sed_script_is_searched_without_trying_every_pair_of_cuts(self):
        script = "s/a/b/;" * 150 + "s,x,y,wAGENTS.md"
        names = shell._sed_names(script)
        self.assertIn("AGENTS.md", names)
        self.assertLess(len(names), 9 * len(script))
        self.assertEqual([n for n in shell._sed_names("s/a*/b?/w[x]") if set(n) & set("*?[")], [])

    def test_a_name_after_w_runs_to_the_end_and_is_one_sed_could_open(self):
        for piece in ("wAGENTS.md", "1wAGENTS.md", "gwAGENTS.md", "sxaxbxwAGENTS.md",
                      "w" * 300 + "AGENTS.md", "s/" + "a" * 5000 + "/b/wAGENTS.md",
                      "w" + "d/" * 2000 + "AGENTS.md"):  # fmt: skip
            with self.subTest(piece[:12]):
                self.assertIn("AGENTS.md", shell._sed_names(piece))
        # A part over 255 characters, or a path over 4096, cannot be opened.
        self.assertIn("a" * 255 + "/AGENTS.md", shell._sed_names("w" + "a" * 255 + "/AGENTS.md"))
        self.assertNotIn("a" * 256 + "/AGENTS.md", shell._sed_names("w" + "a" * 256 + "/AGENTS.md"))
        self.assertNotIn("d/" * 2100, shell._sed_names("w" + "d/" * 2100))

    def test_the_write_checks_answer_in_under_a_second_on_100_kb(self):
        # From review: runs of spaces, `print` and `w` made these checks try every cut.
        for body in (" ", "\t", "a", "1", "w", "W.", "-", "/", "w/", "1 ,", "s/", "s/a/b/", "!",
                     "~", "{", ";", "|", "| ", '"', "print x ", "printf ", "system ",
                     "w" * 254 + "-", "///" + "w" * 300):  # fmt: skip
            filler = (body * 100_000)[:100_000]
            for words in (["sed", "-n", filler + "w"], ["sed", "1" + filler + ",x"],
                          ["awk", "{" + filler + "}"]):  # fmt: skip
                simple = shell.Simple(words, None, [])
                with self.subTest(body=body[:10], words=words[:2]):
                    started = time.perf_counter()
                    shell.read_only(simple)
                    shell.mentions(simple)
                    self.assertLess(time.perf_counter() - started, 1)

    def test_a_long_path_is_placed_in_the_project_without_comparing_every_parent(self):
        root = self.repo.root.resolve()
        for path, expected in (
            (str(root / "docs" / "AGENTS.md"), "docs/AGENTS.md"),
            ("docs/../AGENTS.md", "AGENTS.md"),
            (str(root), "."),
            (str(root.parent / f"{root.name}x" / "AGENTS.md"), None),  # a sibling folder
            (str(root.parent), None),
        ):
            with self.subTest(path):
                self.assertEqual(hooks._relative(path, root), expected or path)
        if os.name != "nt":  # Windows resolves a missing path one part at a time
            name = "a/" * 30_000 + "x"
            started = time.perf_counter()
            self.assertEqual(hooks._relative(name, root), name)
            self.assertLess(time.perf_counter() - started, 1)

    def test_a_write_form_on_ordinary_files_is_allowed(self):
        for command in ("sort -o out.txt README.md", "uniq README.md out.txt"):
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))

    def test_a_sed_or_awk_script_the_reader_cannot_place_counts_as_a_write(self):
        # Not write forms, but not on the short list of read forms either: blocked only
        # because a protected file is named, with advice to use cat or grep.
        for command in ("sed -n '/a}b/p' AGENTS.md", "sed 'y/abc/xyz/' AGENTS.md"):
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn("use the Read tool, `cat`, `grep`", reason)
                self.assertEqual(
                    _decide(self.repo, command.replace("AGENTS.md", "README.md")), (0, "")
                )


if __name__ == "__main__":
    unittest.main()
