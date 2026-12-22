"""Runs named tests in this process and records what became of each, as JSON.

Started by evidence_steps.py inside a throwaway copy of the repository:
python -P evidence_runner.py <tests.json> <answer.json>
"""

import importlib
import itertools
import json
import sys
import unittest
from pathlib import Path

FAILS, PASSES, NOT_LOADED, SKIPPED, OTHER = GROUPS = (
    "fail there",
    "pass there",
    "cannot be loaded there",
    "skipped",
    "other",
)
Outcome = tuple[str, str]  # a group, and why when the group alone does not say


class _Result(unittest.TestResult):
    """The outcome of each test method. The class's own set-up is kept under an empty name."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: dict[str, Outcome] = {}

    def _note(self, test, group: str, why: str = "") -> None:
        case = getattr(test, "test_case", test)  # a subtest belongs to its test
        name = getattr(case, "_testMethodName", "")
        if group == FAILS:  # a failure outweighs whatever a subtest or clean-up said
            self.seen[name] = (group, why)
        self.seen.setdefault(name, (group, why))

    def addSuccess(self, test) -> None:
        self._note(test, PASSES)

    def addFailure(self, test, err) -> None:
        self._note(test, FAILS)

    def addError(self, test, err) -> None:
        self._note(test, FAILS)

    def addSubTest(self, test, subtest, err) -> None:
        if err is not None:
            self._note(test, FAILS)

    def addSkip(self, test, reason) -> None:
        self._note(test, SKIPPED)

    def addExpectedFailure(self, test, err) -> None:
        self._note(test, OTHER, "an expected failure")

    def addUnexpectedSuccess(self, test) -> None:
        self._note(test, OTHER, "an unexpected success")


def _run_class(module, name: str, methods: list[str]) -> list[Outcome]:
    kind = getattr(module, name, None)
    if not (isinstance(kind, type) and issubclass(kind, unittest.TestCase)):
        return [(OTHER, "its class is not a test case there")] * len(methods)
    result = _Result()
    unittest.TestSuite(kind(method) for method in methods if hasattr(kind, method)).run(result)
    silent = result.seen.get("", (OTHER, "it reported nothing"))
    return [result.seen.get(method, silent) for method in methods]


def run(tests: list[list[str]]) -> tuple[list[Outcome], dict[str, str]]:
    """Each test's outcome, in order, and why each module that cannot be loaded cannot."""
    outcomes: list[Outcome] = []
    broken: dict[str, str] = {}
    for (module_name, class_name), group in itertools.groupby(tests, key=lambda test: test[:2]):
        methods = [method for _, _, method in group]
        try:
            module = importlib.import_module(module_name)
        except KeyboardInterrupt:
            raise
        except unittest.SkipTest:
            outcomes += [(SKIPPED, "")] * len(methods)
        except BaseException as error:  # a module may even call sys.exit()
            broken[module_name] = f"{type(error).__name__}: {error}"
            outcomes += [(NOT_LOADED, "")] * len(methods)
        else:
            outcomes += _run_class(module, class_name, methods)
    return outcomes, broken


def main(tests_file: str, answer_file: str) -> None:
    import clerk_of_works  # here, so that the copy's own is found and its place recorded

    place = clerk_of_works.__file__
    outcomes, broken = run(json.loads(Path(tests_file).read_text(encoding="utf-8")))
    answer = {"clerk": place, "outcomes": outcomes, "broken": broken}
    Path(answer_file).write_text(json.dumps(answer), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
