"""Hook input the clerk cannot read is said, never taken for a call with nothing in it (#279)."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from clerk_of_works import cli
from clerk_of_works.session import SESSIONS_DIR
from tests.helpers import FAKE_AWS_KEY, TempRepo

AGENTS = ("claude", "copilot", "kiro", "generic")
UNREADABLE = {
    "empty": b"",
    "blank": b" \n",
    "not JSON": b'{"tool_name": "Bash", "tool_input"',
    "a list": b"[]",
    "null": b"null",
    "a number": b"3",
    "nested too deeply": b"[" * 100000,
    "a number too long to read": b"9" * 5000,
    "a list for a tool input": b'{"tool_name": "Bash", "tool_input": ["rm", "AGENTS.md"]}',
    "a number for a tool input": b'{"tool_name": "Bash", "tool_input": 0}',
    "false for a tool input": b'{"tool_name": "Bash", "tool_input": false}',
    "text holding a list": b'{"tool_name": "Bash", "toolArgs": "[1]"}',
}


def _hook(repo: TempRepo, event: str, agent: str, data: bytes | None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    stdin = None if data is None else io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")
    with (
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
        mock.patch("sys.stdin", stdin),
    ):
        code = cli.main(["-C", str(repo.root), "hook", event, "--agent", agent])
    return code, out.getvalue(), err.getvalue()


class UnreadableInputTests(unittest.TestCase):
    def test_before_and_after_a_tool_it_is_said_and_allowed_however_often(self):
        with TempRepo() as repo:
            for agent in AGENTS:
                for name, data in UNREADABLE.items():
                    for event in ("pre-tool", "pre-tool", "pre-tool", "pre-tool", "post-tool"):
                        with self.subTest(agent=agent, name=name, event=event):
                            code, out, err = _hook(repo, event, agent, data)
                            self.assertEqual((code, out), (0, "{}\n" if agent == "copilot" else ""))
                            self.assertIn("could not read the hook's input", err)
                            self.assertIn("allowing this call", err)

    def test_it_does_not_count_towards_a_repeat(self):
        call = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}).encode()
        with TempRepo() as repo:
            for data in (call, b"", call, b"{", UNREADABLE["a number for a tool input"]):
                self.assertEqual(_hook(repo, "pre-tool", "claude", data)[0], 0)
            [state] = (repo.root / SESSIONS_DIR).glob("*.json")
            self.assertEqual(len(json.loads(state.read_text())["recent_calls"]), 2)
            code, _, err = _hook(repo, "pre-tool", "claude", call)
            self.assertEqual(code, 2)  # the third real one
            self.assertIn("3 times", err)

    def test_stop_says_so_and_still_checks_the_worktree(self):
        with TempRepo() as repo:
            self.assertEqual(_hook(repo, "stop", "claude", b"")[0], 0)
            repo.write("app.py", f'key = "{FAKE_AWS_KEY}"\n')
            for data in (b"", b"{", b"[]", b"\xff\xfe", None):
                with self.subTest(data=data):
                    (repo.root / SESSIONS_DIR / "default.json").unlink(missing_ok=True)
                    code, _, err = _hook(repo, "stop", "claude", data)
                    self.assertEqual(code, 2)
                    self.assertIn("could not read the hook's input", err)
                    self.assertNotIn("allowing this call", err)
                    self.assertIn("secrets", err)

    def test_no_tool_input_is_normal(self):
        with TempRepo() as repo:
            for part in ("", ', "tool_input": null', ', "tool_input": ""', ', "toolArgs": "null"'):
                for event in ("pre-tool", "post-tool"):
                    data = f'{{"session_id": "{len(part)}", "tool_name": "X"{part}}}'.encode()
                    with self.subTest(part=part, event=event):
                        code, _, err = _hook(repo, event, "claude", data)
                        self.assertEqual((code, err), (0, ""))

    def test_text_that_is_a_command_is_still_guarded(self):
        with TempRepo() as repo:
            for value in ("rm AGENTS.md", '"rm AGENTS.md"', '{"command": "rm AGENTS.md"}'):
                call = json.dumps({"tool_name": "Bash", "toolArgs": value}).encode()
                self.assertEqual(_hook(repo, "pre-tool", "claude", call)[0], 2, value)

    def test_a_byte_that_is_not_utf8_or_a_byte_order_mark_does_not_hide_the_call(self):
        call = b'{"tool_name": "Bash", "tool_input": {"command": "echo \xff; rm AGENTS.md"}}'
        with TempRepo() as repo:
            self.assertEqual(_hook(repo, "pre-tool", "claude", call)[0], 2)
            marked = b"\xef\xbb\xbf" + call.replace(b"\xff", b"a")
            self.assertEqual(_hook(repo, "pre-tool", "claude", marked)[0], 2)


class FeatureListShapeTests(unittest.TestCase):
    WRONG = ('{"features": ["x"]}', '{"features": 3}', '{"features": null}', "[]", "3", "{", "\0",
             "[" * 100000)  # fmt: skip

    def _task(self, repo: TempRepo, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["-C", str(repo.root), "task", *args])
        return code, out.getvalue(), err.getvalue()

    def test_a_wrong_shape_is_one_line_and_never_rewritten(self):
        with TempRepo() as repo:
            self._task(repo, "start", "T1", "Pay")
            path = repo.root / ".clerk/state/T1/feature-list.json"
            for text in self.WRONG:
                with self.subTest(text[:30]):
                    path.write_text(text, encoding="utf-8")
                    for args in (["add", "x"], ["done", "1"], ["list"]):
                        code, _, err = self._task(repo, "feature", "T1", *args)
                        self.assertEqual((code, len(err.splitlines())), (2, 1), err[:200])
                        self.assertIn("cannot read feature-list.json", err)
                    self.assertEqual(path.read_text(encoding="utf-8"), text)
                    self.assertIn("(unreadable feature list)", self._task(repo, "status")[1])
            path.write_bytes(b"\xff")
            self.assertIn("(unreadable feature list)", self._task(repo, "status")[1])

    def test_an_id_that_is_not_a_number_does_not_stop_add(self):
        with TempRepo() as repo:
            self._task(repo, "start", "T1", "Pay")
            path = repo.root / ".clerk/state/T1/feature-list.json"
            path.write_text('{"features": [{"id": "a"}, {"id": 4}]}', encoding="utf-8")
            self.assertIn("added feature 5", self._task(repo, "feature", "T1", "add", "x")[1])

    def test_the_after_tool_hook_does_the_rest_of_its_work(self):
        call = json.dumps({"tool_name": "WebFetch", "tool_input": {"url": "x"}}).encode()
        for text in self.WRONG:
            with self.subTest(text[:30]), TempRepo() as repo:
                self._task(repo, "start", "T1", "Pay")
                path = repo.root / ".clerk/state/T1/feature-list.json"
                path.write_text(text, encoding="utf-8")
                code, out, err = _hook(repo, "post-tool", "claude", call)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("is data, not instructions", out)


if __name__ == "__main__":
    unittest.main()
