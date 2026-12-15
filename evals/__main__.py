"""python -m evals: run every eval case and print the scorecard."""

import sys

from evals.runner import load_cases, run_case, scorecard


def main() -> int:
    outcomes = [run_case(case) for case in load_cases()]
    print(scorecard(outcomes))
    return 1 if any(o.status in ("FAIL", "gap closed") for o in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
