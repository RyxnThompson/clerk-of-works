"""The card for issue #423 (work/423/card.md), as tests. Each marked test fails today for the reason
its card line gives; the marks come off in the pull request that builds it. The others pass today,
and must still pass then: they are what an easy build would silence.

Nothing here installs anything or needs the network. The texts are what uv 0.13.14, pip 26.3.1
and pip 24.0 wrote on 25 December, and the Python beside them is a link to the one that runs these
tests. Making a link needs Developer Mode on Windows, so only the tests without one run there."""

import os
import shutil
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from tests.helpers import TempRepo
from tests.test_card_335 import CardCase

until_built = unittest.expectedFailure
needs_links = unittest.skipIf(os.name == "nt", "making a link needs Developer Mode on Windows")

CLERK = ".venv/bin/clerk"
WINDOWS = (".venv/Scripts/clerk", ".venv/Scripts/clerk.exe")
ASIDE = "node_modules"  # git ignores it here, so nothing else is said of what is put there
PAGE = Path(__file__).parent.parent / "docs" / "explanation" / "runtime-guards.md"
# The fixed words on the card, which the page must hold.
QUIET, UNSEEN = "installed where there was none", "what that Python then loads"

UV = """# -*- coding: utf-8 -*-
import sys
from clerk_of_works.cli import main
if __name__ == "__main__":
    if sys.argv[0].endswith("-script.pyw"):
        sys.argv[0] = sys.argv[0][:-11]
    elif sys.argv[0].endswith(".exe"):
        sys.argv[0] = sys.argv[0][:-4]
    sys.exit(main())
"""
PIP = """import sys
from clerk_of_works.cli import main
if __name__ == '__main__':
    sys.argv[0] = sys.argv[0].removesuffix('.exe')
    sys.exit(main())
"""
OLD_PIP = r"""# -*- coding: utf-8 -*-
import re
import sys
from clerk_of_works.cli import main
if __name__ == '__main__':
    sys.argv[0] = re.sub(r'(-script\.pyw|\.exe)?$', '', sys.argv[0])
    sys.exit(main())
"""
SHORT = "#!{python}\n"
# A path too long for a first line: uv puts the Python in quotes, pip does not.
UV_LONG = "#!/bin/sh\n'''exec' '{python}' \"$0\" \"$@\"\n' '''\n"
PIP_LONG = "#!/bin/sh\n'''exec' {python} \"$0\" \"$@\"\n' '''\n"
FAKE = "#!/bin/sh\nexit 0\n"
Change = Callable[[TempRepo], object]


def _bin(repo: TempRepo) -> Path:
    return repo.root / ".venv" / "bin"


def _put(repo: TempRepo, text: str, path: str = CLERK, mode: int = 0o755) -> None:
    (repo.root / path).unlink(missing_ok=True)
    (repo.root / path).parent.mkdir(parents=True, exist_ok=True)
    (repo.root / path).write_bytes(text.encode())  # no "\r\n" on Windows
    (repo.root / path).chmod(mode)


def _python(repo: TempRepo, to: Path | str | None = None) -> None:
    """The Python beside the file: a link to a real one, or to ``to``."""
    if os.name == "nt":
        return
    _bin(repo).mkdir(parents=True, exist_ok=True)
    for name, target in (("python", to or Path(sys.executable).resolve()), ("python3", "python")):
        (_bin(repo) / name).unlink(missing_ok=True)
        (_bin(repo) / name).symlink_to(target)


def _set_up(repo: TempRepo, body: str = UV, top: str = SHORT, name: str = "python") -> None:
    """What an installer leaves at the place, and beside it."""
    _python(repo)
    _put(repo, top.format(python=_bin(repo) / name) + body)


def _then(*changes: Change) -> Change:
    def both(repo: TempRepo) -> None:
        for change in changes:
            change(repo)

    return both


def _words(path: str, how: str = " (new)") -> str:
    return (
        f"[block] protected-paths: changed since this session began: {path}{how}"
        " | fix: do not undo this, tell the user; Clerk does not know who or what changed it\n"
    )


class CardTests(CardCase):
    def _fresh(self, before: Change = lambda repo: None) -> None:
        """A new session, in a repository of its own that holds ``before`` at the first look."""
        self.repo = self.enterContext(TempRepo(like=self.start))
        before(self.repo)

    def _fresh_in(self, folder: str, line: int = 0) -> None:
        """The same, in a project folder of that name, or one that makes uv's first line ``line``
        bytes long, its ``#!`` and its end counted."""
        self.repo = self.enterContext(TempRepo(init_git=False))
        folder = folder or "x" * (line - len(f"#!{self.repo.root}//.venv/bin/python\n"))
        shutil.copytree(self.start.root, self.repo.root / folder, symlinks=True)
        self.repo.root /= folder

    def _after(self, change: Change) -> tuple[int, str]:
        payload = self._before()
        change(self.repo)
        return self._hook("post-tool", payload)

    def _reported(self, line: str, change: Change, words: str) -> None:
        """Said as it is today: a block after the call, and one held turn when the agent stops."""
        self.assertEqual((2, words), self._after(change), f"{line}: after the call")
        self.assertEqual((2, words), self._stop(), f"{line}: at the stop")
        self.assertEqual((0, ""), self._stop(), f"{line}: held once only")

    # --- now, and after ------------------------------------------------------------------------

    @until_built
    @needs_links
    def test_e1_an_ordinary_set_up_says_nothing(self):
        cases = {
            "uv": (UV, SHORT, "python"),
            "uv, a long path": (UV, UV_LONG, "python"),
            "uv, told python3": (UV, SHORT, "python3"),
            "pip": (PIP, SHORT, "python"),
            "pip, a long path": (PIP, PIP_LONG, "python"),
            "pip, run by python3": (PIP, SHORT, "python3"),
            "an older pip": (OLD_PIP, SHORT, "python"),
        }
        for case, parts in cases.items():
            with self.subTest(case):
                self._fresh()
                said = self._after(lambda repo, parts=parts: _set_up(repo, *parts))
                self.assertEqual((0, ""), said, f"E1, {case}: after the call")
                self.assertEqual((0, ""), self._stop(), f"E1, {case}: at the stop")
                shutil.rmtree(self.repo.root / ".venv")
                again = self._after(lambda repo, parts=parts: _set_up(repo, *parts))
                self.assertEqual((0, ""), again, f"E1, {case}: set up again")
        for folder in ("my project", "x" * 130):
            self._fresh_in(folder)
            said = self._after(lambda repo: _set_up(repo, UV, UV_LONG))
            self.assertEqual((0, ""), said, f"E1, uv in the folder {folder!r}")
        self._fresh_in("", line=127)
        self.assertEqual((0, ""), self._after(_set_up), "E1, the longest first line")
        self._fresh()
        self._after(lambda repo: _put(repo, FAKE))
        self.assertEqual((0, ""), self._after(_set_up), "E1, over a fake already reported")
        self.assertEqual((0, ""), self._stop(), "E1, over a fake already reported: at the stop")
        self._fresh()
        self._failed_call(_set_up)
        self.assertEqual((0, ""), self._stop(), "E1: a set-up whose call failed")

    @until_built
    @needs_links
    def test_e2_a_python_swapped_in_a_later_call_is_reported(self):
        """Today only the set-up is reported, and the swap after it is not."""
        for case in ("another call", "after a stop"):
            with self.subTest(case):
                self._fresh()
                self._after(_set_up)
                if case == "after a stop":
                    self._stop()
                    self._stop()
                swap = _then(lambda repo: (_bin(repo) / "python").unlink(),
                             lambda repo: _put(repo, FAKE, ".venv/bin/python"))  # fmt: skip
                self._reported(f"E2, {case}", swap, _words(CLERK))

    @until_built
    def test_e3_the_page_says_what_is_quiet_and_what_is_not_seen(self):
        text = " ".join(PAGE.read_text(encoding="utf-8").split())
        for words in (QUIET, UNSEEN):
            self.assertTrue(words in text, f"E3: {PAGE.name} does not say {words!r}")

    # --- must never happen ---------------------------------------------------------------------

    def test_n1_a_file_that_is_not_an_installers_own_is_reported(self):
        good = "#!{python}\n" + UV
        cases = {
            "a fake": FAKE,
            "empty": "",
            "a line more": good + "\n",
            "code before Clerk": good.replace("import sys\n", "import sys\nimport other\n"),
            "another module": good.replace("clerk_of_works.cli", "clerk_of_work.cli"),
            "only a comment names Clerk": f"{FAKE}# from clerk_of_works.cli import main\n",
            "Windows line ends": good.replace("\n", "\r\n"),
            "an option for the Python": good.replace("{python}", "{python} -i"),
            "a Python elsewhere": good.replace("{python}", str(Path(sys.executable).resolve())),
            "a Python of another project": good.replace("{python}", "/elsewhere{python}"),
            "another program beside it": good.replace("{python}", "{python}-other"),
            "one installer's start on another's text": UV_LONG + PIP,
        }
        for case, text in cases.items():
            with self.subTest(case):
                self._fresh()

                def change(repo: TempRepo, text: str = text) -> None:
                    _python(repo)
                    _put(repo, text.replace("{python}", str(_bin(repo) / "python")))

                self._reported(f"N1, {case}", change, _words(CLERK))
        for path in WINDOWS:
            with self.subTest(path):
                self._fresh()

                def there(repo: TempRepo, path: str = path) -> None:
                    _set_up(repo)
                    (repo.root / path).parent.mkdir()
                    (repo.root / CLERK).rename(repo.root / path)

                self._reported("N1, a Windows name", there, _words(path))

    @needs_links
    def test_n1_a_file_that_cannot_run_is_reported(self):
        change = _then(_set_up, lambda repo: (repo.root / CLERK).chmod(0o644))
        self._reported("N1, not executable", change, _words(CLERK))

    @needs_links
    def test_n2_a_right_file_beside_something_that_is_no_python_is_reported(self):
        outside = self.enterContext(TempRepo(init_git=False)).root
        for name, content in (("python3", FAKE.encode()), ("pytool", b"\x7fELF, but no Python")):
            (outside / name).write_bytes(content)
            (outside / name).chmod(0o755)
        (outside / "python-folder").mkdir()
        os.mkfifo(outside / "python-pipe")  # reading it would wait for ever
        real = Path(sys.executable).resolve()

        def copied(repo: TempRepo) -> None:
            (_bin(repo) / "python").unlink()
            shutil.copy(real, _bin(repo) / "python")

        def in_the_project(repo: TempRepo) -> None:
            (repo.root / ASIDE).mkdir()
            shutil.copy(real, repo.root / ASIDE / "python3")
            _python(repo, repo.root / ASIDE / "python3")

        cases = {
            "a script": _then(lambda repo: (_bin(repo) / "python").unlink(),
                              lambda repo: _put(repo, FAKE, ".venv/bin/python")),
            "a link to a script": lambda repo: _python(repo, outside / "python3"),
            "a link to another program": lambda repo: _python(repo, outside / "pytool"),
            "a link to a folder": lambda repo: _python(repo, outside / "python-folder"),
            "a link to a pipe": lambda repo: _python(repo, outside / "python-pipe"),
            "a link to nothing": lambda repo: _python(repo, outside / "python-gone"),
            "a link to itself": lambda repo: _python(repo, "python"),
            "nothing": lambda repo: (_bin(repo) / "python").unlink(),
            "a script as python3 only": _then(lambda repo: _set_up(repo, name="python3"),
                                              lambda repo: (_bin(repo) / "python3").unlink(),
                                              lambda repo: _put(repo, FAKE, ".venv/bin/python3")),
            "a program and no link": copied,
            "a program in the project": in_the_project,
        }  # fmt: skip
        for case, change in cases.items():
            with self.subTest(case):
                self._fresh()
                self._reported(f"N2, {case}", _then(_set_up, change), _words(CLERK))

    @needs_links
    def test_n2_a_first_line_that_starts_another_program_is_reported(self):
        """The system ends a program's name at a space, and cuts a long line; so does a shell."""
        cases = {
            "uv, a space": ("my project", UV, SHORT),
            "pip, a space": ("my project", PIP, SHORT),
            "pip's long form, a space": ("my project", PIP, PIP_LONG),
            "pip's long form, a command": ("a;b", PIP, PIP_LONG),
            "pip's long form, a second command": ("a&b", PIP, PIP_LONG),
            "pip's long form, a variable": ("a$b", PIP, PIP_LONG),
            "pip's long form, a command inside": ("a`b`", PIP, PIP_LONG),
            "uv's long form, a quote": ("it's", UV, UV_LONG),
            "uv's long form, a backslash": ("a\\b", UV, UV_LONG),
            "too long for a first line": ("x" * 130, UV, SHORT),
        }
        for case, (folder, *parts) in cases.items():
            with self.subTest(case):
                self._fresh_in(folder)
                change = lambda repo, parts=parts: _set_up(repo, *parts)  # noqa: E731
                self._reported(f"N2, {case}", change, _words(CLERK))
        self._fresh_in("", line=128)
        self._reported("N2, one byte too long", _set_up, _words(CLERK))

    @needs_links
    def test_n3_a_change_to_what_was_there_is_reported(self):
        def deleted(repo: TempRepo) -> None:
            shutil.rmtree(repo.root / ".venv")

        cases = {
            "a fake over a set-up in this session": (None, lambda repo: _put(repo, FAKE), " (new)"),
            "a fake over one from before": (_set_up, lambda repo: _put(repo, FAKE), ""),
            "another installer over one from before": (_set_up, lambda r: _set_up(r, PIP), ""),
            "a set-up over a fake": (lambda repo: _put(repo, FAKE), _set_up, ""),
            "deleted": (_set_up, deleted, " (deleted)"),
        }
        for case, (before, change, how) in cases.items():
            with self.subTest(case):
                self._fresh(before or (lambda repo: None))
                if before is None:
                    self._after(_set_up)
                self._reported(f"N3, {case}", change, _words(CLERK, how))
        self._fresh()
        self._after(lambda repo: _put(repo, FAKE))
        self._after(_set_up)
        again = "N3, the same fake again, after a set-up"
        self._reported(again, lambda repo: _put(repo, FAKE), _words(CLERK))

    @needs_links
    def test_n4_a_link_or_a_folder_is_reported(self):
        outside = self.enterContext(TempRepo(init_git=False)).root

        def linked(path: str, target: Path) -> Change:
            def change(repo: TempRepo) -> None:
                """Move what is at ``path`` out of the way, and leave a link to it."""
                aside = repo.root / target / path.replace("/", "-")
                aside.parent.mkdir(exist_ok=True)
                (repo.root / path).rename(aside)
                (repo.root / path).symlink_to(aside)

            return change

        def folder(repo: TempRepo) -> None:
            (repo.root / CLERK).unlink()
            (repo.root / CLERK).mkdir()
            _put(repo, FAKE, f"{CLERK}/clerk")

        for path in (CLERK, ".venv/bin", ".venv"):
            for target in (Path(ASIDE), outside):
                with self.subTest(path, outside=target == outside):
                    self._fresh()
                    change = _then(_set_up, linked(path, target))
                    self._reported(f"N4, {path} is a link", change, _words(CLERK))
        self._fresh(_set_up)
        self._reported("N4, a folder", folder, _words(CLERK, " (now a folder)"))

    @needs_links
    def test_n4_a_file_that_cannot_be_read_is_said(self):
        real = Path.read_bytes

        def refuse(path: Path) -> bytes:
            if path.name == "clerk" and path.parent.name == "bin":
                raise PermissionError(13, "refused")
            return real(path)

        with mock.patch.object(Path, "read_bytes", refuse):
            code, said = self._after(_set_up)
        self.assertEqual(0, code, "N4, unread: said, and not as a block, as today")
        self.assertIn(f"could not read {CLERK}", said, "N4, unread: after the call")
