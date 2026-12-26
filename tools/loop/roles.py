"""Whether this session is the model that was chosen for its role. It only reads.

The settings are in roles.toml, and the card says which copy of them counts: work/374/card.md.
Run it with: python3 -m tools.loop.roles engineer --brief <comment number> --model <maker>/<model>
"""

import argparse
import sys

from tools.loop import start
from tools.loop.ask import Desk
from tools.loop_guard import roles, rules


def check(desk: Desk, options: argparse.Namespace) -> tuple[str, str]:
    role = options.role
    comment = desk.records.one("the brief", f"issues/comments/{options.brief}")
    brief = rules.comment_from_api(comment)
    trusted = brief.author in desk.config.trusted_authors
    if not trusted or roles.brief_role(brief.body) != role:
        return "no:", f"not a brief for the {role}"
    pair, found = roles.recorded(brief.body), []
    if pair is None:
        try:
            settings = desk.roles_as_of(comment["created_at"])
        except roles.Unusable as why:
            return "no:", str(why)
        pair, found = settings.pair(role), settings.too_close(role)
    own = rules.model_of(options.model)
    if own is None or own != rules.model_of(pair[role]):
        found.insert(0, f"not the model chosen for the {role} ({pair[role]})")
    if None in map(rules.model_of, pair.values()):
        found.append("the start record does not name both models")
    if found:
        return "no:", "; ".join(found)
    said = ", ".join(f"{one} {name}" for one, name in pair.items())
    return "yes:", f"{said}; {roles.ONE_MODEL}" if roles.is_one_model(pair) else said


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.loop.roles",
        description="Whether this session is the model that was chosen for its role.",
        epilog="Exit codes: 0 yes, 4 no, 6 could not read.",
    )
    parser.add_argument("role", choices=roles.ROLES)
    parser.add_argument("--brief", type=start.github_number, required=True, help="its comment")
    parser.add_argument("--model", required=True, help="the session's own")
    parser.add_argument("--repo", default="clerk-of-works-org/clerk-of-works")
    parser.set_defaults(run=check)
    return start.carry_out(parser.parse_args(arguments))


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
