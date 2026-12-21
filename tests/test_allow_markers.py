"""The secret-allow marker (#135, step 1): agents cannot write it, and every one a
change adds is reported as unapproved information, never as a finding."""

import contextlib
import dataclasses
import io
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from evals import runner

from clerk_of_works import ci_step, cli, hooks
from clerk_of_works.checks import secrets
from clerk_of_works.config import load
from clerk_of_works.findings import AllowMarker, render_junit, render_markers, render_sarif
from clerk_of_works.git import FileChange
from clerk_of_works.session import SessionState
from tests.helpers import FAKE_AWS_KEY, FAKE_GITHUB_TOKEN, TempRepo

MARKER = secrets.ALLOW_MARKER
MARKED_KEY = f'KEY = "{FAKE_AWS_KEY}"  # {MARKER}'
AWS = "AWS access key pattern"


def _check(root: Path, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.chdir(root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["check", *args])
    return code, out.getvalue(), err.getvalue()


def _pre_tool(root: Path, tool: str, tool_input: dict) -> str:
    event = hooks.normalise("claude", {"tool_name": tool, "tool_input": tool_input})
    state = SessionState(root / ".clerk" / "local" / "session.json")
    return hooks.on_pre_tool(event, load(root), state).block_reason


class StrongKindsTests(unittest.TestCase):
    def test_every_distinct_kind_on_a_line_is_named_once(self):
        line = f"{FAKE_AWS_KEY} {FAKE_AWS_KEY} {FAKE_GITHUB_TOKEN}"
        self.assertEqual(
            secrets._strong_kinds(line, docs=False), ["AWS access key", "GitHub token"]
        )

    def test_an_unmarked_line_blocks_as_before_and_a_marked_line_does_not(self):
        self.assertEqual(secrets.scan_line(f'k = "{FAKE_AWS_KEY}"'), "AWS access key")
        self.assertIsNone(secrets.scan_line(MARKED_KEY))
        self.assertEqual(secrets.scan_text("a.py", [(1, MARKED_KEY)]), [])


class AddedMarkersTests(unittest.TestCase):
    def test_an_added_marker_names_its_kinds_and_holds_nothing_of_the_line(self):
        change = FileChange("a.py", added=[(3, MARKED_KEY)])
        self.assertEqual(
            secrets.added_markers([change]), [AllowMarker("a.py", 3, ("AWS access key",))]
        )

    def test_a_marker_with_no_secret_is_still_reported(self):
        (marker,) = secrets.added_markers([FileChange("a.py", added=[(1, f"x = 1  # {MARKER}")])])
        self.assertEqual(marker.render(), "a.py:1 (no pattern detected)")

    def test_a_move_between_files_is_not_an_addition_but_a_second_copy_is(self):
        gone = FileChange("a.py", removed=[MARKED_KEY])
        back = FileChange("b.py", added=[(1, "    " + MARKED_KEY), (2, MARKED_KEY)])
        self.assertEqual([m.line for m in secrets.added_markers([gone, back])], [2])

    def test_a_removed_marker_and_a_deleted_file_report_nothing(self):
        gone = FileChange("a.py", removed=[MARKED_KEY], deleted=True)
        self.assertEqual(
            secrets.added_markers([gone, FileChange("b.py", removed=[MARKED_KEY])]), []
        )

    def test_a_marked_line_whose_value_changed_is_reported(self):
        change = FileChange("a.py", added=[(1, MARKED_KEY)], removed=[f'KEY = "old"  # {MARKER}'])
        self.assertEqual(len(secrets.added_markers([change])), 1)

    def test_a_binary_file_reports_only_the_markers_it_did_not_have_before(self):
        raw = [(1, MARKED_KEY), (2, f"B = 1  # {MARKER}")]
        change = FileChange("d.bin", binary=True, raw=raw)
        self.assertEqual(len(secrets.added_markers([change])), 2)  # no earlier lines known
        added = secrets.added_markers([change], lambda _: [(7, MARKED_KEY)])
        self.assertEqual([m.line for m in added], [2])

    def test_a_marker_kept_in_a_binary_file_does_not_hide_a_copy_added_elsewhere(self):
        kept = FileChange("d.bin", binary=True, raw=[(1, MARKED_KEY)])
        copy = FileChange("a.py", added=[(1, MARKED_KEY)])
        added = secrets.added_markers([kept, copy], lambda c: [(1, MARKED_KEY)] if c.binary else [])
        self.assertEqual([m.path for m in added], ["a.py"])

    def test_a_raw_line_read_two_ways_is_reported_once(self):
        change = FileChange("d.bin", binary=True, raw=[(1, MARKED_KEY), (1, MARKED_KEY)])
        self.assertEqual(len(secrets.added_markers([change])), 1)

    def test_a_raw_file_is_never_read_as_documentation(self):
        # In a .md file a JSON web token is taken for an example; raw lines get no such pass.
        token = (
            "eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0" + ".c2lnbmF0dXJlMTIz"
        )
        line = f"t = {token}  # {MARKER}"
        (raw,) = secrets.added_markers([FileChange("notes.md", binary=True, raw=[(1, line)])])
        self.assertEqual(raw.kinds, ("JSON web token",))
        (text,) = secrets.added_markers([FileChange("notes.md", added=[(1, line)])])
        self.assertEqual(text.kinds, ())

    def test_the_secrets_allow_list_does_not_hide_a_marker(self):
        # added_markers takes no config: nothing a branch or a machine holds can clear one.
        self.assertEqual(Counter(secrets.added_markers.__code__.co_varnames)["config"], 0)


class RenderTests(unittest.TestCase):
    MARKERS = (AllowMarker("app/x.py", 3, ("AWS access key",)), AllowMarker("b.py", 1))

    def test_the_summary_line_counts_and_says_unapproved(self):
        self.assertEqual(
            render_markers([self.MARKERS[0]]),
            f"clerk: 1 secret-allow marker added, unapproved: app/x.py:3 ({AWS})",
        )
        self.assertIn(
            "2 secret-allow markers added, unapproved: ", render_markers(list(self.MARKERS))
        )
        self.assertIn("b.py:1 (no pattern detected)", render_markers(list(self.MARKERS)))
        self.assertEqual(render_markers([]), "")

    def test_a_marker_cannot_be_changed_once_made(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            self.MARKERS[0].line = 9

    def test_a_path_cannot_break_the_line(self):
        self.assertNotIn("\n", render_markers([AllowMarker("a\nclerk: 0 blocking", 1)]))

    def test_sarif_carries_markers_as_notifications_not_results(self):
        run = json.loads(render_sarif([], {}, "0", list(self.MARKERS)))["runs"][0]
        self.assertEqual(run["results"], [])
        notes = run["invocations"][0]["toolExecutionNotifications"]
        self.assertEqual([n["level"] for n in notes], ["note", "note"])
        self.assertIn("unapproved: app/x.py:3", notes[0]["message"]["text"])
        self.assertNotIn("invocations", json.loads(render_sarif([], {}, "0"))["runs"][0])

    def test_junit_carries_the_note_without_a_failure(self):
        xml = render_junit([], 20, note=render_markers(list(self.MARKERS)))
        self.assertIn("<system-out>clerk: 2 secret-allow markers added, unapproved", xml)
        self.assertIn('failures="0"', xml)
        self.assertNotIn("system-out", render_junit([], 20))


class CheckCommandTests(unittest.TestCase):
    def setUp(self):
        self.repo = self.enterContext(TempRepo())
        self.root = self.repo.root

    def _stage(self, files: dict[str, bytes]) -> None:
        for rel, data in files.items():
            (self.root / rel).write_bytes(data)
        self.repo.git("add", "-A", "-f")

    def test_every_format_reports_the_marker_and_none_prints_the_value(self):
        self._stage({"a.py": (MARKED_KEY + "\n").encode()})
        for fmt in runner.FORMATS:
            with self.subTest(fmt):
                code, out, err = _check(self.root, "--staged", "--format", fmt)
                self.assertEqual(code, 0)
                self.assertIn(f"a.py:1 ({AWS})", out + err)
                self.assertIn("a.py", out)
                self.assertIn("unapproved", out)
                self.assertNotIn(FAKE_AWS_KEY, out + err)
                self.assertNotIn(FAKE_AWS_KEY[:8], out + err)
                # The CI log has it too when the report itself goes to a file.
                self.assertEqual("secret-allow marker added" in err, fmt != "text")

    def test_the_marker_changes_no_exit_code(self):
        self._stage({"a.py": (MARKED_KEY + "\n").encode()})
        self.assertEqual(_check(self.root, "--staged", "--strict")[0], 0)
        self._stage({"b.py": f'K = "{FAKE_AWS_KEY}"\n'.encode()})
        code, out, _ = _check(self.root, "--staged")
        self.assertEqual(code, 1)  # the unmarked key blocks as it always did
        self.assertIn("1 secret-allow marker added, unapproved: a.py:1", out)

    def test_no_marker_means_no_line_and_an_empty_json_list(self):
        self._stage({"a.py": b"x = 1\n"})
        self.assertNotIn("secret-allow", _check(self.root, "--staged")[1])
        doc = json.loads(_check(self.root, "--staged", "--format", "json")[1])
        self.assertEqual(doc["allow_markers"], [])

    def test_a_marker_kept_in_a_nul_file_is_not_added_but_a_new_one_is(self):
        self._stage({"d.dat": b"a\0b\n" + MARKED_KEY.encode() + b"\n"})
        self.assertIn(f"d.dat:2 ({AWS})", _check(self.root, "--staged")[1])
        self.repo.git("commit", "-q", "-m", "with marker")
        self.repo.git("checkout", "-q", "-b", "feature")
        self._stage({"d.dat": b"a\0b\n" + MARKED_KEY.encode() + f"\nB = 1  # {MARKER}\n".encode()})
        self.assertIn("unapproved: d.dat:3 (no pattern detected)", _check(self.root, "--staged")[1])
        self.repo.git("commit", "-q", "-m", "second marker")
        out = _check(self.root, "--base", "HEAD~1")[1]
        self.assertIn("1 secret-allow marker added, unapproved: d.dat:3", out)

    def test_an_audit_says_present_not_added(self):
        self._stage({"a.py": (MARKED_KEY + "\n").encode()})
        self.repo.git("commit", "-q", "-m", "marker")
        out = _check(self.root, "--all")[1]
        self.assertIn(f"1 secret-allow marker present, unapproved: a.py:1 ({AWS})", out)
        for fmt in ("sarif", "codequality"):
            with self.subTest(fmt):
                out = _check(self.root, "--all", "--format", fmt)[1]
                self.assertIn(f"1 secret-allow marker present, unapproved: a.py:1 ({AWS})", out)
                self.assertNotIn("marker added", out)

    def test_the_pre_push_ci_step_notes_markers_and_only_markers(self):
        self.repo.git("branch", "-M", "main")
        self.repo.git("checkout", "-q", "-b", "feature")
        self._stage({"a.txt": b"x = 1\n"})
        self.repo.git("commit", "-q", "-m", "plain")
        notes: list[str] = []
        ci_step.judge(self.root, "main", self.repo.git("rev-parse", "HEAD").strip(), notes)
        self.assertEqual(notes, [])
        self._stage({"a.txt": (MARKED_KEY + "\n").encode()})
        self.repo.git("commit", "-q", "-m", "marker")
        head = self.repo.git("rev-parse", "HEAD").strip()
        ci_step.judge(self.root, "main", head, notes)
        self.assertEqual(notes, [f"1 secret-allow marker added, unapproved: a.txt:1 ({AWS})"])
        ci_step.judge(self.root, "main", head)  # with nowhere to note it, it still judges

    def test_the_secrets_allow_list_does_not_clear_the_report(self):
        (self.root / ".clerk").mkdir(exist_ok=True)
        config = b'[paths]\nsecrets_allow = ["a.py"]\n'
        self._stage({".clerk/config.toml": config})
        self.repo.git("commit", "-q", "-m", "allow list")
        self._stage({"a.py": (MARKED_KEY + "\n").encode()})
        self.assertIn(f"unapproved: a.py:1 ({AWS})", _check(self.root, "--staged")[1])


class HookRefusalTests(unittest.TestCase):
    def setUp(self):
        self.repo = self.enterContext(TempRepo())
        self.root = self.repo.root

    def test_every_content_field_is_refused_with_the_marker(self):
        for key in hooks._CONTENT_KEYS:
            with self.subTest(key):
                reason = _pre_tool(self.root, "Write", {"file_path": "a.py", key: f"x  # {MARKER}"})
                self.assertIn("[block] secrets: agents cannot write", reason)
                self.assertIn("ask a person", reason)

    def test_each_edit_of_a_multi_edit_is_read(self):
        for key in ("new_string", "new_str", "content"):
            edits = [{"old_string": "a", key: "b"}, {"old_string": "c", key: f"c  # {MARKER}"}]
            with self.subTest(key):
                call = {"file_path": "a.py", "edits": edits}
                self.assertIn("ask a person", _pre_tool(self.root, "MultiEdit", call))

    def test_the_refusal_comes_before_the_scan_and_prints_no_value(self):
        reason = _pre_tool(self.root, "Write", {"file_path": "a.py", "content": MARKED_KEY})
        self.assertIn("agents cannot write", reason)
        self.assertNotIn("possible AWS", reason)
        self.assertNotIn(FAKE_AWS_KEY, reason)

    def test_a_write_without_the_marker_and_text_being_replaced_are_not_refused(self):
        self.assertEqual(
            _pre_tool(self.root, "Write", {"file_path": "a.py", "content": "x = 1"}), ""
        )
        edit = {"file_path": "a.py", "old_string": f"x = 1  # {MARKER}", "new_string": "x = 1"}
        self.assertEqual(_pre_tool(self.root, "Edit", edit), "")

    def test_a_command_is_not_matched_on_its_text(self):
        call = {"command": f"printf '# {MARKER}' >> a.py"}
        self.assertEqual(_pre_tool(self.root, "Bash", call), "")


class RunnerTests(unittest.TestCase):
    """The eval runner fails a marker case on what the report says, not only on rules."""

    def _run(self, markers: str) -> runner.Outcome:
        text = (
            f'description = "x"\nkind = "commit"\nexpect = []\nmarkers = {markers}\n'
            '[after]\n"app/keys.txt" = """\nKEY = "{FAKE_AWS_KEY}"  # {ALLOW_MARKER}\n"""\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "case.toml").write_text(text, encoding="utf-8")
            return runner.run_case(runner.load_cases(Path(tmp))[0])

    def test_the_right_markers_pass(self):
        self.assertTrue(self._run(f'["app/keys.txt:1 ({AWS})"]').passed)

    def test_an_unreported_marker_or_a_wrong_kind_fails_the_case(self):
        self.assertFalse(self._run("[]").passed)
        self.assertFalse(self._run('["app/keys.txt:1 (no pattern detected)"]').passed)


if __name__ == "__main__":
    unittest.main()
