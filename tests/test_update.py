import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import update

TAGS = "\n".join(
    f"{i}abc\trefs/tags/{tag}"
    for i, tag in enumerate(["v0.2.0", "V0.3.0", "v.0.2.0", "v0.10.1", "nightly"])
)


class Tty(io.StringIO):
    def isatty(self):
        return True


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(
            os.environ, {"XDG_CACHE_HOME": self.tmp.name, "LOCALAPPDATA": self.tmp.name}
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_latest_tag_is_the_highest_release_and_never_prompts(self):
        seen = {}

        def run(cmd, **kwargs):
            seen.update(kwargs["env"])
            return subprocess.CompletedProcess(cmd, 0, TAGS, "")

        self.assertEqual(update.latest_tag("ssh://git@example/x.git", run), "0.10.1")
        self.assertEqual(seen["GIT_TERMINAL_PROMPT"], "0")
        self.assertIn("BatchMode=yes", seen["GIT_SSH_COMMAND"])

    def test_offline_is_silent(self):
        def run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, 10)

        self.assertEqual(update.latest_tag("ssh://git@example/x.git", run), "")

    def test_message_compares_versions_numerically(self):
        src = "ssh://git@github.com/o/r.git"
        self.assertEqual(update.message("0.3.0", src, current="0.3.0"), "")
        self.assertEqual(update.message("0.9.0", src, current="0.10.0"), "")
        text = update.message("0.10.0", src, current="0.9.0")
        self.assertIn("0.9.0 -> 0.10.0", text)
        self.assertIn(
            'pip install --upgrade "clerk-of-works @ git+ssh://git@github.com/o/r.git"', text
        )

    def test_pypi_installs_read_github_tags_and_upgrade_with_plain_pip(self):
        seen = []

        def run(cmd, **kwargs):
            seen.append(cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, TAGS, "")

        self.assertEqual(update.latest_tag(update.PYPI, run), "0.10.1")
        self.assertEqual(seen, [update.DEFAULT_SOURCE])
        text = update.message("0.10.0", update.PYPI, current="0.9.0")
        self.assertIn("pip install --upgrade clerk-of-works\n", text)

    def test_off_in_ci_hooks_pipes_and_by_choice(self):
        self.assertTrue(update.enabled("check", {}, Tty()))
        self.assertFalse(update.enabled("check", {}, io.StringIO()))
        self.assertFalse(update.enabled("check", {"GITHUB_ACTIONS": "true"}, Tty()))
        self.assertFalse(update.enabled("check", {"CLERK_NO_UPDATE_CHECK": "1"}, Tty()))
        self.assertFalse(update.enabled("hook", {}, Tty()))

    def test_notice_reads_the_cache_and_refreshes_in_the_background(self):
        src = "ssh://git@github.com/o/r.git"
        cache = update.cache_file()
        cache.parent.mkdir(parents=True)
        cache.write_text(json.dumps({"checked": 0, "source": src, "latest": "99.0.0"}))
        with (
            mock.patch.object(update, "install", return_value=(src, False)),
            mock.patch.object(update, "enabled", return_value=True),
            mock.patch.object(update, "_refresh_in_background") as background,
        ):
            text = update.notice("check")
        background.assert_called_once_with(src)
        self.assertIn("-> 99.0.0", text)

    def test_refresh_keeps_the_last_known_release_when_offline(self):
        src = "ssh://git@github.com/o/r.git"
        with mock.patch.object(update, "latest_tag", return_value="0.4.0"):
            update.refresh(src)
        with mock.patch.object(update, "latest_tag", return_value=""):
            self.assertEqual(update.refresh(src), "0.4.0")
        self.assertTrue(Path(update.cache_file()).exists())

    def test_editable_installs_are_not_checked(self):
        with mock.patch.object(update, "install", return_value=("", True)):
            self.assertIn("editable", update.status())


if __name__ == "__main__":
    unittest.main()
