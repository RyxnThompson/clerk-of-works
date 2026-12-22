"""Read one pull request, ask Claude once, and write down the verdict. It posts nothing.

Run by the workflow, from the repository root: python3 -m tools.agent_review.review
"""

import sys
from collections.abc import Mapping
from pathlib import Path

from tools.agent_review import change, claude, verdict
from tools.agent_review.web import GitHub, Trouble, token


def run(env: Mapping[str, str]) -> str:
    """Write the verdict to the run's summary and the job's output. Returns a line for the log."""
    number = change.number_from(env)
    github = GitHub(env.get("GITHUB_REPOSITORY", ""), token(env, "GITHUB_TOKEN"))
    key = token(env, "ANTHROPIC_API_KEY")
    pull = change.open_pull(github, number)
    result = _judge(github, key, pull)
    _add(env["GITHUB_STEP_SUMMARY"], verdict.render(result, pull.head, pull.merge_base))
    _add(env["GITHUB_OUTPUT"], f"verdict={verdict.encode(pull, result)}\n")
    return f"Read pull request {number} at {pull.head}. The verdict is in this run's summary."


def _judge(github: GitHub, key: str, pull: change.Pull) -> verdict.Verdict:
    """Claude's verdict, or "cannot say" with the reason. Never an approval by default."""
    try:
        result = verdict.parse(claude.ask(key, change.read(github, pull)))
        verdict.encode(pull, result)  # fails when it is too long to pass on
        return result
    except Trouble as trouble:
        return verdict.cannot_say(trouble)
    except (LookupError, TypeError, ValueError, AttributeError, RecursionError):
        return verdict.cannot_say(Trouble("an answer had an unexpected shape"))


def _add(path: str, text: str) -> None:
    with Path(path).open("a", encoding="utf-8", newline="\n") as file:
        file.write(text)


if __name__ == "__main__":
    from tools.agent_review import cli

    sys.exit(cli.main(run))
