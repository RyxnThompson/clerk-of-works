"""The verdict. Review and Post both check it here. Text from the model is always untrusted."""

import json
import re
from dataclasses import dataclass

from tools.agent_review import settings
from tools.agent_review.change import Pull, commit
from tools.agent_review.web import Trouble

from clerk_of_works.checks import secrets as known_secrets

WORDS = {"approve": "approve", "request_changes": "request changes", "cannot_say": "cannot say"}
FINDING = {
    "path": {"type": "string"},
    "line": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
    "blocking": {"type": "boolean"},
    "problem": {"type": "string"},
}
NOTICE = (
    "**Advice from an AI that read this change and did not run it.** "
    "It can be wrong or misled, and it approves nothing. A person decides."
)


def _exact(parts: dict) -> dict:
    needed = {"required": list(parts), "additionalProperties": False}
    return {"type": "object", "properties": parts} | needed


ANSWER = {
    "verdict": {"type": "string", "enum": list(WORDS)},
    "summary": {"type": "string"},
    "findings": {"type": "array", "items": _exact(FINDING)},
}
SCHEMA = _exact(ANSWER)


@dataclass(frozen=True)
class Verdict:
    verdict: str
    summary: str
    findings: list[dict]


def cannot_say(trouble: Trouble) -> Verdict:
    summary = str(trouble)
    path = _cut(_clean(trouble.path, " "), 300)
    if path and not _looks_secret(f"{summary}: {path}"):
        summary += f": {path}"
    return Verdict("cannot_say", summary, [])


def parse(text: str) -> Verdict:
    """Claude's answer as a verdict, or Trouble."""
    return _check(_load(text))


def encode(pull: Pull, verdict: Verdict) -> str:
    """One line of ASCII JSON."""
    read = {"pull": pull.number, "head": pull.head, "merge_base": pull.merge_base}
    line = json.dumps(read | vars(verdict))
    if len(line) > settings.MOST_JSON:
        raise Trouble("Claude's answer was too long")
    return line


def decode(line: str, number: int) -> tuple[str, str, Verdict]:
    """The head and merge base that were read, and the verdict, all checked again."""
    if not line or len(line) > settings.MOST_JSON or not line.isascii():
        raise Trouble("the verdict from Review is missing or malformed")
    data = _load(line)
    if not isinstance(data, dict) or data.pop("pull", None) != number:
        raise Trouble("the verdict from Review is for another pull request")
    head, merge_base = commit(data.pop("head", None)), commit(data.pop("merge_base", None))
    return head, merge_base, _check(data)


def _load(text: str):
    def once(pairs: list[tuple]) -> dict:
        if len(dict(pairs)) != len(pairs):
            raise ValueError("a key appears twice")
        return dict(pairs)

    try:
        return json.loads(text, object_pairs_hook=once)
    except (ValueError, RecursionError):
        raise Trouble("the answer was not the JSON that was asked for") from None


def _check(data: object) -> Verdict:
    if not _has_shape(data):
        raise Trouble("the answer did not have the shape that was asked for")
    findings = [
        finding | {"path": _clean(finding["path"], " "), "problem": _clean(finding["problem"])}
        for finding in data["findings"]
    ]
    checked = Verdict(data["verdict"], _clean(data["summary"], " "), findings)
    texts = [checked.summary]
    texts += [finding[name] for finding in findings for name in ("path", "problem")]
    if not all(texts):
        raise Trouble("the answer left a text empty")
    # After cleaning: an invisible character could split a secret that cleaning puts together.
    if any(map(_looks_secret, texts)):
        raise Trouble("the answer held text that looks like a secret")
    blocking = any(finding["blocking"] for finding in findings)
    if checked.verdict == ("approve" if blocking else "request_changes"):
        raise Trouble("the answer contradicted itself")
    return checked


def _has_shape(data: object) -> bool:
    return (
        isinstance(data, dict)
        and data.keys() == ANSWER.keys()
        and data["verdict"] in list(WORDS)  # a list, because the value may not be hashable
        and isinstance(data["summary"], str)
        and isinstance(data["findings"], list)
        and all(map(_is_finding, data["findings"]))
    )


def _is_finding(item: object) -> bool:
    return (
        isinstance(item, dict)
        and item.keys() == FINDING.keys()
        and isinstance(item["path"], str)
        and (item["line"] is None or (type(item["line"]) is int and item["line"] > 0))
        and item["severity"] in FINDING["severity"]["enum"]
        and isinstance(item["blocking"], bool)
        and isinstance(item["problem"], str)
    )


def _clean(text: str, line_break: str = "\n") -> str:
    """Without unprintable characters. Those that change the text's direction are among them."""
    text = text.replace("\t", "    ").replace("\n", line_break)
    return "".join(letter for letter in text if letter.isprintable() or letter == "\n").strip()


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[:most]} [cut]"


def _looks_secret(text: str) -> bool:
    """Clerk's own patterns, without the marker and the examples it lets through in code."""
    known = any(pattern.search(text) for _, pattern in known_secrets.PATTERNS)
    unmarked = text.replace(known_secrets.ALLOW_MARKER, " ")
    return known or any(map(known_secrets.scan_line, unmarked.split("\n")))


def title(verdict: Verdict) -> str:
    blocking = sum(finding["blocking"] for finding in verdict.findings)
    others = len(verdict.findings) - blocking
    return f"AI advice: {WORDS[verdict.verdict]} ({blocking} blocking, {others} other)"


def render(verdict: Verdict, head: str, merge_base: str) -> str:
    """The post. All the model's text is in one code block that it cannot close."""
    lines = [_cut(verdict.summary, 500)]
    for finding in verdict.findings:
        place = _cut(finding["path"], 300)
        if finding["line"]:
            place += f":{finding['line']}"
        kind = "blocking" if finding["blocking"] else "not blocking"
        lines += ["", f"- {place} ({finding['severity']}, {kind})", _cut(finding["problem"], 3000)]
    text = _cut("\n".join(lines), settings.MOST_POSTED)
    longest = max(map(len, re.findall("`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    read = f"It read commit {head} against {merge_base} on {settings.BASE}."
    return f"{NOTICE}\n\n**{title(verdict)}**\n\n{read}\n\n{fence}text\n{text}\n{fence}\n"
