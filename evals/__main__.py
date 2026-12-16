"""python -m evals: run every eval case and print the scorecard."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor

from evals.runner import load_cases, run_case, scorecard


def main() -> int:
    cases = load_cases()
    workers = max(1, os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(run_case, cases))
    print(scorecard(outcomes))
    return 1 if any(o.status in ("FAIL", "gap closed") for o in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
