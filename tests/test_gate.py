import json
import subprocess
import sys
import unittest

from clerk_of_works import gate, hooks, team
from clerk_of_works.config import load
from tests.helpers import TempRepo

PY = sys.executable


def _config(repo: TempRepo, commands: list[str]) -> None:
    listed = ", ".join(json.dumps(c) for c in commands)
    repo.write(".clerk/config.toml", f"[team]\ngate_commands = [{listed}]\n")


def _commit(repo: TempRepo, rel: str, text: str, message: str) -> None:
    repo.write(rel, text)
    repo.git("add", rel)
    repo.git("commit", "-q", "-m", message)


class MergeGateTests(unittest.TestCase):
    def test_passes_when_merged_result_is_green(self):
        with TempRepo() as repo:
            _config(repo, [f"{PY} -c pass"])
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, "app.py", "x = 1\n", "feature")
            self.assertEqual(gate.run(repo.root, load(repo.root)), [])

    def test_catches_clash_that_each_branch_passes_alone(self):
        with TempRepo() as repo:
            _commit(repo, "lib.py", "def greet():\n    return 'hi'\n", "lib")
            # Double quotes work in both sh and Windows cmd.exe.
            _config(repo, [f'"{PY}" -c "import app"'])
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, "app.py", "from lib import greet\n", "use greet")
            repo.git("checkout", "-q", "main")
            _commit(repo, "lib.py", "def welcome():\n    return 'hi'\n", "rename")
            repo.git("checkout", "-q", "feature")
            findings = gate.run(repo.root, load(repo.root))
            self.assertEqual([f.rule for f in findings], ["merge-gate"])
            self.assertEqual(findings[0].severity, "block")
            self.assertIn("ImportError", findings[0].message)

    def test_reports_conflicting_files(self):
        with TempRepo() as repo:
            _config(repo, [f"{PY} -c pass"])
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, "README.md", "# feature\n", "feature")
            repo.git("checkout", "-q", "main")
            _commit(repo, "README.md", "# main\n", "main")
            repo.git("checkout", "-q", "feature")
            findings = gate.run(repo.root, load(repo.root))
            self.assertEqual([(f.path, f.severity) for f in findings], [("README.md", "block")])

    def test_cleans_up_its_worktree(self):
        with TempRepo() as repo:
            _config(repo, [f"{PY} -c 'raise SystemExit(1)'"])
            repo.git("checkout", "-q", "-b", "feature")
            gate.run(repo.root, load(repo.root))
            self.assertEqual(len(repo.git("worktree", "list").splitlines()), 1)

    def test_warns_without_test_command(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            findings = gate.run(repo.root, load(repo.root))
            self.assertEqual([f.severity for f in findings], ["warn"])


class StaleContextTests(unittest.TestCase):
    def test_warns_once_when_agents_md_changes_on_main(self):
        with TempRepo() as repo:
            _commit(repo, "AGENTS.md", "# rules\n", "rules")
            repo.write(".clerk/config.toml", "[team]\ncontext_check_every = 1\n")
            repo.git("checkout", "-q", "-b", "feature")
            config = load(repo.root)
            state = hooks.SessionState(repo.root / "state.json")
            self.assertEqual(hooks.stale_context_advice(config, state), "")
            self.assertEqual(hooks.stale_context_advice(config, state), "")
            repo.git("checkout", "-q", "main")
            _commit(repo, "AGENTS.md", "# new rules\n", "change rules")
            repo.git("checkout", "-q", "feature")
            self.assertIn("AGENTS.md", hooks.stale_context_advice(config, state))
            self.assertEqual(hooks.stale_context_advice(config, state), "")

    def test_fingerprint_is_stable_across_processes(self):
        # Each hook call is a new process, so the fingerprint must not vary between them.
        with TempRepo() as repo:
            _commit(repo, "AGENTS.md", "# rules\n", "rules")
            code = (
                "import sys; from clerk_of_works import team; "
                "from clerk_of_works.config import load; "
                "c = load(sys.argv[1]); print(team.context_fingerprint(c.root, c))"
            )
            runs = {
                subprocess.run(
                    [PY, "-c", code, str(repo.root)], capture_output=True, text=True
                ).stdout.strip()
                for _ in range(2)
            }
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs.pop(), team.context_fingerprint(repo.root, load(repo.root)))


if __name__ == "__main__":
    unittest.main()
