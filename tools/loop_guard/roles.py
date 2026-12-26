"""Which model does which role: reads and judges the settings, and the models that a brief holds.

Nothing here touches the network. What counts, and why, is on the card: work/374/card.md.
"""

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass

from tools.loop_guard import rules

FILE = "tools/loop/roles.toml"
PLAN, BUILD = ("planner", "challenger"), ("engineer", "reviewer")
ROLES = PLAN + BUILD
APART = ("model", "maker", "none")
SAME_MODEL, SAME_MAKER = "the same model twice", "the same maker twice"
ONE_MODEL = "one model does both roles"
NOT_CHOSEN = (
    "**Model rule:** `model` in the newest `{kind}` is not the one chosen for the {role}. The "
    "choice is in the start record or, without one, in `tools/loop/roles.toml` on main, which "
    "may have changed since the loop began.{unusable}"
)

Pair = dict[str, str]  # the model of each of two roles that work together


class Unusable(Exception):
    """The settings name no models that count. The words are ours, never the file's."""

    def __init__(self, why: str):
        super().__init__(f"the settings cannot be used ({why})")


@dataclass(frozen=True)
class Settings:
    apart: str
    models: dict[str, str]

    def pair(self, role: str) -> Pair:
        return {one: self.models[one] for one in pair_of(role)}

    def too_close(self, role: str) -> list[str]:
        """Why the two models of this role's pair may not work together."""
        pair = self.pair(role)
        makers = {rules.maker_and_model(name)[0] for name in pair.values()}
        found = [SAME_MODEL] if self.apart != "none" and is_one_model(pair) else []
        return found + ([SAME_MAKER] if self.apart == "maker" and len(makers) == 1 else [])


def load(text: str) -> Settings:
    try:
        found = tomllib.loads(text)
    except ValueError:
        raise Unusable("it is not TOML") from None
    if set(found) != {"apart", "roles"}:
        raise Unusable("its keys must be apart and roles")
    apart, models = found["apart"], found["roles"]
    if apart not in APART:
        raise Unusable(f"apart must be one of {', '.join(APART)}")
    if not isinstance(models, dict) or set(models) != set(ROLES):
        raise Unusable(f"its roles must be {', '.join(ROLES)}")
    for role in ROLES:
        if not _is_whole(models[role]):
            raise Unusable(f"the {role} needs a readable maker/model")
    return Settings(apart, models)


def _is_whole(name: object) -> bool:
    if not isinstance(name, str) or re.search(r"\s", name):
        return False
    return "/" in name and rules.model_of(name) is not None


def pair_of(role: str) -> tuple[str, str]:
    return PLAN if role in PLAN else BUILD


def is_one_model(pair: Pair) -> bool:
    return rules.may_be_one(*pair.values())


def brief_role(text: str) -> str:
    """The role in a brief's id, or nothing."""
    return _role_and_start(text)[0]


def recorded(text: str) -> Pair | None:
    """The models of a build's start record, or None for any other brief: those choose nothing."""
    blocks = rules.blocks_in(text, "loop-start") if _role_and_start(text)[1] else []
    return {role: blocks[0].get(role, "") for role in BUILD} if len(blocks) == 1 else None


def _role_and_start(text: str) -> tuple[str, bool]:
    names = "|".join(ROLES)
    found = re.search(rf"brief-[0-9a-z]+-({names})(-start-)?\b", rules.brief_id(text))
    return (found[1], bool(found[2]) and found[1] in BUILD) if found else ("", False)


def notes(
    blocks: dict[str, rules.Fields],
    settings: Settings | Unusable,
    find_brief: Callable[[rules.Fields], str],
) -> list[str]:
    """A note for each of the newest blocks whose model nobody chose for that role."""
    found = []
    for place, kind in enumerate(("loop-report", "loop-review")):
        block = blocks.get(kind, {})
        own = rules.model_of(block.get("model", ""))
        if own is None:
            continue  # it has a note of its own
        brief = find_brief(block)
        role = pair_of(brief_role(brief))[place]
        chosen, unusable = recorded(brief), ""
        if chosen is None and isinstance(settings, Unusable):
            unusable = f" Now {settings}."
        elif chosen is None:
            chosen = settings.pair(role)
        if unusable or own != rules.model_of(chosen[role]):
            found.append(NOT_CHOSEN.format(kind=kind, role=role, unusable=unusable))
    return found
