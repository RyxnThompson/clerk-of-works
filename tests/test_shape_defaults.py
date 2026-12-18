"""Shape checks (complexity, long-function, deep-nesting, many-parameters)
default to off and can be re-enabled in project config.

Evidence: across 170 commits of this repository these checks fired 0-1 times,
and research shows frontier models rarely exceed these thresholds.  Keeping
them available in config serves teams that want them.
"""

import unittest

from clerk_of_works.checks import CHANGE_CHECKS, run_all
from clerk_of_works.config import CONFIG_PATH, DEFAULTS, load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

SHAPE_CHECKS = ("complexity", "long-function", "deep-nesting", "many-parameters")


def _shape_triggering_source() -> str:
    """Python source that exceeds every shape threshold at once."""
    big_body = "\n".join(f"    x{i} = {i}" for i in range(70))
    params = "def fee(a, b, c, d, e, f):\n    return a + b\n"
    long = "def process():\n" + big_body + "\n    return x0\n"
    nested = (
        "def deep(x):\n"
        "    if x > 1:\n"
        "        if x > 2:\n"
        "            if x > 3:\n"
        "                if x > 4:\n"
        "                    if x > 5:\n"
        "                        return x\n"
        "    return 0\n"
    )
    branches = "".join(
        f"    {'el' if i else ''}if kind == '{chr(65 + i)}':\n        return {i}\n"
        for i in range(12)
    )
    complex_ = "def route(kind):\n" + branches + "    return -1\n"
    return params + "\n" + long + "\n" + nested + "\n" + complex_


class ShapeDefaultsTests(unittest.TestCase):
    """Shape checks are off by default and produce no findings without opt-in."""

    def test_shape_checks_default_to_off(self):
        for name in SHAPE_CHECKS:
            with self.subTest(name=name):
                self.assertEqual(DEFAULTS["checks"][name], "off")

    def test_shape_checks_produce_no_findings_with_defaults(self):
        """A change that would trigger shape checks stays clean with defaults."""
        source = _shape_triggering_source()
        with TempRepo() as repo:
            repo.write("app/fees.py", source)
            changes = [
                FileChange(
                    path="app/fees.py",
                    added=list(enumerate(source.splitlines(), 1)),
                )
            ]
            config = load(repo.root)
            findings, _ = run_all(changes, config)
            shape_findings = [f for f in findings if f.rule in SHAPE_CHECKS]
            self.assertEqual(shape_findings, [])

    def test_shape_checks_fire_when_enabled_in_config(self):
        """Projects that opt in get the findings."""
        source = _shape_triggering_source()
        toml = "\n".join(f'{name} = "warn"' for name in SHAPE_CHECKS)
        with TempRepo() as repo:
            repo.write("app/fees.py", source)
            repo.write(str(CONFIG_PATH), f"[checks]\n{toml}\n")
            changes = [
                FileChange(
                    path="app/fees.py",
                    added=list(enumerate(source.splitlines(), 1)),
                )
            ]
            config = load(repo.root)
            findings, _ = run_all(changes, config)
            shape_findings = {f.rule for f in findings if f.rule in SHAPE_CHECKS}
            self.assertEqual(shape_findings, set(SHAPE_CHECKS))

    def test_shape_checks_still_registered(self):
        """The check functions still exist in the registry."""
        for name in SHAPE_CHECKS:
            with self.subTest(name=name):
                self.assertIn(name, CHANGE_CHECKS)


if __name__ == "__main__":
    unittest.main()
