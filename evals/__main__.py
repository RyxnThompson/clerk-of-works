"""python -m evals: run every eval case, check the list of them, print the scorecard."""

import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from evals import index
from evals.runner import load_cases, run_case, scorecard


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals")
    parser.add_argument(
        "--write-index", action="store_true", help=f"rewrite {index.SHOWN} from the cases"
    )
    if parser.parse_args(argv).write_index:
        print(index.write())
        return 0
    mismatch = index.problems()
    try:
        cases = load_cases()
        workers = max(1, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(run_case, cases))
        print(scorecard(outcomes))
    finally:  # said last, and said even when a broken case stops the run
        if mismatch:
            print(f"\n{mismatch}")
    return 1 if mismatch or any(o.status in ("FAIL", "gap closed") for o in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
