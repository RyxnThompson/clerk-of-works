"""Read one pull request from GitHub, as text and in memory. Nothing in it is ever run."""

import base64
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass

from tools.agent_review import settings
from tools.agent_review.web import GitHub, Trouble

FILE_MODES = {"100644", "100755"}  # anything else is a submodule or a link

Tree = dict[str, dict]


@dataclass(frozen=True)
class Pull:
    number: int
    head: str
    merge_base: str
    is_open: bool
    words: str  # the title and the description
    files: list[dict]


def number_from(env: Mapping[str, str]) -> int:
    """The pull request to read. Also refuses a re-run and a run off main, as the workflow does."""
    run = env.get("GITHUB_REF"), env.get("GITHUB_RUN_ATTEMPT")
    if run != (f"refs/heads/{settings.BASE}", "1"):
        raise Trouble(f"this is a re-run, or not on {settings.BASE}: start a new run there")
    if not re.fullmatch(r"[1-9][0-9]{0,8}", env.get("PR_NUMBER", "")):
        raise Trouble("PR_NUMBER is not a pull request number")
    return int(env["PR_NUMBER"])


def commit(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise Trouble("a commit id is missing or malformed")
    return value


def open_pull(github: GitHub, number: int) -> Pull:
    """The pull request, with the head and merge base that everything else is read by."""
    data = github.get(f"pulls/{number}")
    base, head = data["base"], data["head"]
    if base["ref"] != settings.BASE:
        raise Trouble(f"the pull request is not into {settings.BASE}")
    if not head["repo"] or head["repo"]["id"] != base["repo"]["id"]:
        raise Trouble("the pull request's branch is not in this repository")
    compare = github.get(f"compare/{settings.BASE}...{commit(head['sha'])}")
    merge_base = commit(compare["merge_base_commit"]["sha"])
    words = f"Title: {data['title']}\nDescription:\n{data['body'] or ''}"
    is_open = data["state"] == "open"
    return Pull(number, head["sha"], merge_base, is_open, words, compare["files"])


def read(github: GitHub, pull: Pull) -> str:
    """Everything Claude is sent about the change, or Trouble when some of it cannot be shown."""
    old, new = _tree(github, pull.merge_base), _tree(github, pull.head)
    _check_list(pull.files, old, new)
    # Our headings carry a word the change's author cannot know, so a file cannot fake one.
    word = secrets.token_hex(8)
    text = (
        f"Lines that start with [{word}] are headings from the program. All else is the change.\n"
        f"[{word}] title and description\n{pull.words}\n"
    )
    for file in pull.files:
        path, status = file["filename"], file["status"]
        text += f"[{word}] patch of {path!r} ({status})\n{_patch(file)}\n"
        if status != "removed":
            entry = new[path]
            _check_length(text, entry["size"])
            text += f"[{word}] full text of {path!r} (mode {entry['mode']})\n"
            text += f"{_text(github, path, file['sha'])}\n"
    _check_length(text)
    return text


def _check_length(text: str, next_bytes: int = 0) -> None:
    # No character takes more than 4 bytes, so a file 4 times over the limit is not fetched.
    if len(text) > settings.MOST_TEXT or next_bytes > 4 * settings.MOST_TEXT:
        raise Trouble("the change is too long to send")


def _tree(github: GitHub, at: str) -> Tree:
    answer = github.get(f"git/trees/{at}?recursive=1")
    if answer["truncated"] is not False:
        raise Trouble("GitHub's list of the repository's files was cut short")
    return {entry["path"]: entry for entry in answer["tree"] if entry["type"] != "tree"}


def _check_list(files: list[dict], old: Tree, new: Tree) -> None:
    """Compare says nothing about modes, links or a list it cut short. The trees show all three."""
    changed = {path for path in old.keys() | new.keys() if _entry(old, path) != _entry(new, path)}
    renamed = {
        file["filename"]: file["previous_filename"] for file in files if file["status"] == "renamed"
    }
    for path in sorted(changed):
        before = _entry(old, renamed.get(path, path))
        modes = {entry[0] for entry in (before, _entry(old, path), _entry(new, path)) if entry}
        if modes - FILE_MODES:
            raise Trouble("the change touches a submodule or a link", path)
        if len(modes) > 1:
            raise Trouble("a file changed its mode", path)
    listed = {file["filename"] for file in files} | set(renamed.values())
    if len(files) >= settings.MOST_FILES or listed != changed:
        raise Trouble("GitHub's list of changed files may be cut short")


def _entry(tree: Tree, path: str) -> tuple[str, str] | None:
    return (tree[path]["mode"], tree[path]["sha"]) if path in tree else None


def _patch(file: dict) -> str:
    patch = file.get("patch")
    if not patch:
        raise Trouble("GitHub gave no patch for a file", file["filename"])
    signs = [line[:1] for line in patch.split("\n")]
    if (signs.count("+"), signs.count("-")) != (file["additions"], file["deletions"]):
        raise Trouble("GitHub gave only part of a file's patch", file["filename"])
    return patch


def _text(github: GitHub, path: str, blob: str) -> str:
    try:
        content = github.get(f"git/blobs/{blob}")["content"]
    except Trouble as trouble:
        raise Trouble(f"a file could not be read ({trouble})", path) from None
    try:
        text = base64.b64decode(content).decode("utf-8")
    except ValueError:  # UnicodeDecodeError is one too
        text = "\0"
    if "\0" in text:
        raise Trouble("a file is not text", path)
    return text
