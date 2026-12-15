"""Runs every eval case as part of the test suite. See evals/runner.py."""

import unittest

from evals import runner


class EvalTests(unittest.TestCase):
    def test_every_case(self):
        cases = runner.load_cases()
        self.assertTrue(any(c.expect and not c.known_gap for c in cases), "no problem cases")
        self.assertTrue(any(not c.expect for c in cases), "no clean cases")
        for case in cases:
            with self.subTest(case.name):
                outcome = runner.run_case(case)
                if case.known_gap:
                    self.assertFalse(
                        outcome.passed,
                        f"{case.name} is now caught: remove its known_gap note",
                    )
                else:
                    self.assertTrue(
                        outcome.passed,
                        f"{case.description}: expected {sorted(case.expect)}, "
                        f"fired {sorted(outcome.fired)}",
                    )

    def test_a_false_alarm_fails_a_case(self):
        case = runner.Case("x", "clean", "commit", expect=[], after={"app/a.py": "print(1)\n"})
        self.assertFalse(runner.run_case(case).passed)


if __name__ == "__main__":
    unittest.main()
