"""The only place that prints. A failure is shown in our own words, never as Python raised it."""

import os
import sys
from collections.abc import Callable, Mapping

from tools.agent_review.web import Trouble


def main(run: Callable[[Mapping[str, str]], str]) -> int:
    try:
        print(run(os.environ))
        return 0
    except Trouble as trouble:
        print(f"agent review stopped: {trouble}", file=sys.stderr)
    except (Exception, KeyboardInterrupt):  # its text could hold a key or the change
        print("agent review stopped: something unexpected went wrong", file=sys.stderr)
    return 1
