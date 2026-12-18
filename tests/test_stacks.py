"""Tests for clerk_of_works.stacks."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from clerk_of_works import stacks


def _only_python3(name: str) -> str | None:
    return "/usr/bin/python3" if name == "python3" else None


def _only_python(name: str) -> str | None:
    return "/usr/bin/python" if name == "python" else None


class PythonInterpreterTests(unittest.TestCase):
    """_python() uses shutil.which to pick an interpreter name."""

    def _make_project(self, tmp: Path, *, pytest: bool = False) -> None:
        (tmp / "pyproject.toml").write_text("[tool.pytest]\n" if pytest else "[project]\n")

    def test_uses_python3_when_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_project(root)
            with patch("shutil.which", side_effect=_only_python3):
                result = stacks._python(root)
        assert result is not None
        self.assertEqual(result.test, "python3 -m unittest discover")

    def test_falls_back_to_python_when_no_python3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_project(root)
            with patch("shutil.which", side_effect=_only_python):
                result = stacks._python(root)
        assert result is not None
        self.assertEqual(result.test, "python -m unittest discover")

    def test_falls_back_to_python3_string_when_neither_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_project(root)
            with patch("shutil.which", return_value=None):
                result = stacks._python(root)
        assert result is not None
        self.assertEqual(result.test, "python3 -m unittest discover")

    def test_pytest_skips_interpreter_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_project(root, pytest=True)
            with patch("shutil.which"):
                result = stacks._python(root)
        assert result is not None
        self.assertEqual(result.test, "pytest")

    def test_test_command_never_contains_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._make_project(root)
            result = stacks._python(root)
        assert result is not None
        self.assertFalse(
            "/" in result.test.split()[0],
            f"test command starts with an absolute path: {result.test}",
        )


if __name__ == "__main__":
    unittest.main()
