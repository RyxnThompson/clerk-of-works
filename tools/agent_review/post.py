"""Check Review's verdict and the pull request again, then post both as the reviewer's app.

It runs no model. Run by the workflow, from the repository root: python3 -m tools.agent_review.post
"""

import sys
from collections.abc import Mapping

from tools.agent_review import app, change, settings, verdict
from tools.agent_review.web import GitHub, Trouble, token


def run(env: Mapping[str, str], signer: app.Signer = app.sign) -> str:
    """Post one neutral check and one comment review. Returns a line for the log."""
    number = change.number_from(env)
    github = GitHub(env.get("GITHUB_REPOSITORY", ""), token(env, "GITHUB_TOKEN"))
    head, merge_base, result = verdict.decode(env.get("VERDICT", ""), number)
    pull = change.open_pull(github, number)
    if not pull.is_open:
        return f"Pull request {number} is not open, so nothing was posted."
    if (pull.head, pull.merge_base) != (head, merge_base):
        raise Trouble("the pull request moved after it was read, so nothing was posted")
    text = verdict.render(result, head, merge_base)
    reviewer = app.sign_in(github.repository, env, signer)
    problems = []
    try:
        _post(reviewer, number, head, verdict.title(result), text)
    except Trouble as trouble:
        problems.append(f"posting failed ({trouble})")
    finally:
        problems.append(app.sign_out(reviewer))
    if any(problems):
        raise Trouble("; ".join(filter(None, problems)))
    return f"Posted a check and a review on pull request {number} at {head}."


def _post(reviewer: GitHub, number: int, head: str, title: str, text: str) -> None:
    check = {
        "name": settings.CHECK,
        "head_sha": head,
        "status": "completed",
        "conclusion": "neutral",  # any other result would hold up the engineer and reviewer loop
        "output": {"title": title, "summary": text},
    }
    reviewer.post("check-runs", check)
    review = {"commit_id": head, "event": "COMMENT", "body": text}
    reviewer.post(f"pulls/{number}/reviews", review)


if __name__ == "__main__":
    from tools.agent_review import cli

    sys.exit(cli.main(run))
