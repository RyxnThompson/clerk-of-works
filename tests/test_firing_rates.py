"""The history replay in scripts/measure_firing_rates.py: blocks per rule, report only."""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from clerk_of_works.config import load
from tests.helpers import FAKE_GITHUB_TOKEN

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_firing_rates.py"
_spec = importlib.util.spec_from_file_location("measure_firing_rates", SCRIPT)
rates = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = rates  # dataclasses look their module up here
_spec.loader.exec_module(rates)


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)
    return out.stdout.strip()


def _commit(root: Path, files: dict[str, bytes], message: str) -> str:
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "config", "user.email", "eval@example.com")
        _git(self.root, "config", "user.name", "Eval")

    def tearDown(self):
        self.tmp.cleanup()

    def test_blocks_are_counted_per_rule_apart_from_warnings(self):
        first = _commit(self.root, {"README.md": b"# x\n"}, "first")
        leak = _commit(
            self.root, {"app/conf.py": f'TOKEN = "{FAKE_GITHUB_TOKEN}"\n'.encode()}, "leak"
        )
        marker = _commit(self.root, {"app/b.py": ("x = 1  # TO" + "DO tidy\n").encode()}, "marker")
        tally = rates.replay(self.root, [marker, leak, first], load(self.root))
        self.assertEqual(tally.blocked["secrets"], 1)
        self.assertEqual(
            (tally.fired["todo-without-ticket"], tally.blocked["todo-without-ticket"]), (1, 0)
        )
        self.assertEqual(tally.commits_blocked, 1)
        self.assertEqual(tally.checked, 3)
        self.assertEqual(tally.skipped, [])

    def test_a_commit_two_rules_block_counts_once(self):
        files = {"app/conf.py": f'TOKEN = "{FAKE_GITHUB_TOKEN}"\n'.encode(), ".env": b"DEBUG=1\n"}
        tally = rates.replay(self.root, [_commit(self.root, files, "two")], load(self.root))
        self.assertEqual((tally.blocked["secrets"], tally.blocked["forbidden-files"]), (1, 1))
        self.assertEqual(tally.commits_blocked, 1)

    def test_a_first_commit_is_replayed_against_the_empty_tree(self):
        first = _commit(
            self.root, {"app/conf.py": f'TOKEN = "{FAKE_GITHUB_TOKEN}"\n'.encode()}, "first"
        )
        tally = rates.replay(self.root, [first], load(self.root))
        self.assertEqual(tally.blocked["secrets"], 1)

    def test_bytes_that_are_not_utf8_and_nul_do_not_stop_the_replay(self):
        sha = _commit(
            self.root, {"app/a.py": b"name = '\xff\xfe caf\xe9'\n", "data.bin": b"\0\1\2"}, "odd"
        )
        tally = rates.replay(self.root, [sha], load(self.root))
        self.assertEqual((tally.checked, tally.skipped), (1, []))

    def test_a_commit_whose_parent_is_outside_a_shallow_clone_is_skipped_not_replayed_whole(self):
        _commit(self.root, {"app/conf.py": f'TOKEN = "{FAKE_GITHUB_TOKEN}"\n'.encode()}, "old")
        _commit(self.root, {"README.md": b"# x\n"}, "new")
        with tempfile.TemporaryDirectory() as dest:
            clone = Path(dest, "c")
            url = self.root.as_uri()
            subprocess.run(["git", "clone", "-q", "--depth", "1", url, str(clone)], check=True)
            head = _git(clone, "rev-parse", "HEAD")
            tally = rates.replay(clone, [head], load(clone))
        self.assertEqual((tally.checked, tally.skipped), (0, [head]))
        self.assertEqual(tally.blocked["secrets"], 0)

    def test_files_are_read_as_the_commit_had_them_not_as_they_are_now(self):
        body = "".join(f"    v{i} = {i}\n" for i in range(70))
        added = _commit(
            self.root, {"app/big.py": f"def big():\n{body}    return 0\n".encode()}, "big"
        )
        (self.root / "app" / "big.py").unlink()
        _commit(self.root, {}, "gone")
        tally = rates.replay(self.root, [added], load(self.root))
        self.assertEqual(tally.fired["long-function"], 1)

    def test_git_colour_settings_do_not_hide_the_changes(self):
        _git(self.root, "config", "color.ui", "always")
        _git(self.root, "config", "color.diff", "always")
        leak = _commit(
            self.root, {"app/conf.py": f'TOKEN = "{FAKE_GITHUB_TOKEN}"\n'.encode()}, "leak"
        )
        tally = rates.replay(self.root, [leak], load(self.root))
        self.assertEqual(tally.blocked["secrets"], 1)

    def test_a_secret_in_a_file_with_nul_bytes_is_counted_as_the_hook_counts_it(self):
        blob = b"\0\1" + f'TOKEN = "{FAKE_GITHUB_TOKEN}"\n'.encode()
        leak = _commit(self.root, {"blob.bin": blob}, "leak")
        tally = rates.replay(self.root, [leak], load(self.root))
        self.assertEqual(tally.blocked["secrets"], 1)

    def test_the_table_prints_blocks_per_rule_and_the_block_rate(self):
        tally = rates.Tally(checked=4, commits_blocked=1)
        tally.blocked["secrets"] = 1
        tally.fired["secrets"] = 1
        tally.fired["todo-without-ticket"] = 2
        text = rates.table(tally)
        self.assertIn("| secrets | 1 (25.0%) | 1 (25.0%) |", text)
        self.assertIn("| todo-without-ticket | 0 (0.0%) | 2 (50.0%) |", text)
        self.assertIn("1 of 4 commits would have been blocked (25.0%).", text)


if __name__ == "__main__":
    unittest.main()
