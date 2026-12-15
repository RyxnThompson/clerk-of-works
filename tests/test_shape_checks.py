import ast
import unittest

from clerk_of_works import checks, code
from clerk_of_works.checks import shape
from clerk_of_works.config import CONFIG_PATH, load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo


def _all_added(repo: TempRepo, path: str, text: str) -> FileChange:
    repo.write(path, text)
    return FileChange(path, added=list(enumerate(text.splitlines(), start=1)))


def _branchy(n: int) -> str:
    body = "".join(f"    if x == {i}:\n        return {i}\n" for i in range(n))
    return f"def f(x):\n{body}    return -1\n"


class ComplexityTests(unittest.TestCase):
    def test_counts_like_mccabe(self):
        tree = ast.parse(
            "def f(a, b):\n"
            "    if a and b:\n"
            "        pass\n"
            "    for i in a:\n"
            "        try:\n"
            "            pass\n"
            "        except ValueError:\n"
            "            pass\n"
        )
        self.assertEqual(code.python_complexity(tree.body[0]), 4)

    def test_flags_only_changed_functions_over_the_limit(self):
        with TempRepo() as repo:
            text = _branchy(11) + "\n" + _branchy(3).replace("def f", "def g")
            repo.write("app.py", text)
            g_line = text.splitlines().index("def g(x):") + 1
            only_g = FileChange("app.py", added=[(g_line, "def g(x):")])
            config = load(repo.root)
            self.assertEqual(shape.complexity([only_g], config), [])
            only_f = FileChange("app.py", added=[(2, "    if x == 0:")])
            [finding] = shape.complexity([only_f], config)
            self.assertIn("`f` has 12 paths", finding.message)

    def test_limit_is_configurable(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), "[limits]\ncomplexity = 3\n")
            change = _all_added(repo, "app.py", _branchy(3))
            self.assertEqual(len(shape.complexity([change], load(repo.root))), 1)


class DuplicationTests(unittest.TestCase):
    BLOCK = "".join(f"    value_{i} = compute({i}) * rate + offset\n" for i in range(7))

    def test_copy_of_tracked_code_is_flagged_once(self):
        with TempRepo() as repo:
            repo.write("app/a.py", "def a(rate, offset):\n" + self.BLOCK)
            repo.git("add", "-A")
            change = _all_added(
                repo, "app/b.py", "def b(rate, offset):\n" + self.BLOCK + self.BLOCK
            )
            [finding] = shape.duplication([change], load(repo.root))
            self.assertIn("app/a.py:2", finding.message)

    def test_copies_within_the_change_are_flagged(self):
        with TempRepo() as repo:
            change = _all_added(
                repo,
                "app/c.py",
                "def c(rate, offset):\n" + self.BLOCK + "def d(rate, offset):\n" + self.BLOCK,
            )
            [finding] = shape.duplication([change], load(repo.root))
            self.assertIn("app/c.py:2", finding.message)

    def test_imports_brackets_and_comments_do_not_count(self):
        with TempRepo() as repo:
            boiler = "import os\nimport sys\n# setup\n(\n)\n{\n}\n]\n" * 2
            repo.write("app/a.py", boiler)
            repo.git("add", "-A")
            change = _all_added(repo, "app/b.py", boiler)
            self.assertEqual(shape.duplication([change], load(repo.root)), [])


class UnusedCodeTests(unittest.TestCase):
    def test_flags_unreferenced_module_level_definitions(self):
        with TempRepo() as repo:
            text = (
                "def used():\n"
                "    return 1\n"
                "\n"
                "def spare():\n"
                "    return 2\n"
                "\n"
                "class Spare:\n"
                "    def handle(self):\n"
                "        pass\n"
                "\n"
                "X = used()\n"
            )
            change = _all_added(repo, "app/m.py", text)
            names = [f.message.split("`")[1] for f in shape.unused_code([change], load(repo.root))]
            self.assertEqual(names, ["spare", "Spare"])

    def test_leaves_decorated_exported_main_and_tests_alone(self):
        with TempRepo() as repo:
            text = (
                '__all__ = ["public"]\n\n'
                '@app.get("/")\ndef home():\n    pass\n\n'
                "def public():\n    pass\n\n"
                "def main():\n    pass\n"
            )
            self.assertEqual(
                shape.unused_code([_all_added(repo, "app/m.py", text)], load(repo.root)), []
            )
            tests = _all_added(repo, "tests/test_m.py", "def helper():\n    pass\n")
            self.assertEqual(shape.unused_code([tests], load(repo.root)), [])

    def test_runs_on_branches_only(self):
        with TempRepo() as repo:
            change = _all_added(repo, "app/m.py", "def spare():\n    return 2\n")
            commit, _ = checks.run_all([change], load(repo.root))
            branch, _ = checks.run_all([change], load(repo.root), branch=True)
            self.assertNotIn("unused-code", [f.rule for f in commit])
            self.assertIn("unused-code", [f.rule for f in branch])


if __name__ == "__main__":
    unittest.main()
