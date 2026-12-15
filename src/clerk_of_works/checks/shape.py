"""Code shape: function size, complexity, duplication and unused code in what a
change adds, in every common language.

Over-engineering, copy-paste and speculative code are common in AI-written
changes. These checks are narrow so they are right when they fire, and they
look only at what the change adds. Functions are found by the language-agnostic
reader in ``code.py`` (Python's own parser for Python). Test files are not
judged: long, repetitive tests are often the clearest.

- ``complexity``: a new or changed function with more paths through it than
  ``[limits] complexity`` (10, McCabe's threshold). Python scores match ruff's C901.
- ``long-function``: more lines of code than ``[limits] function_lines`` (60).
- ``deep-nesting``: control blocks nested deeper than ``[limits] nesting`` (4).
- ``many-parameters``: more parameters than ``[limits] parameters`` (5).
- ``duplication``: a run of ``[limits] duplicate_lines`` (6) or more added lines
  that repeats a block already in the repository. Blank lines, comments, imports
  and brackets are ignored.
- ``unused-code``: a new private function or class that nothing in the
  repository refers to, or a Terraform variable or local that nothing in its
  module uses. See ``unused_code`` for what counts as private.

Terraform has no functions, so the function rules do not apply to it.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import re
from collections.abc import Callable, Iterator
from pathlib import Path

from clerk_of_works import code, git, terraform
from clerk_of_works.checks.quality import CODE_SUFFIXES, is_test
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

_TRIVIAL = re.compile(r"^([\])}({\[;,]*|(import|from|#|//|/\*|\*|@|package|using)\b.*|)$")


# --- shared -------------------------------------------------------------------


def _source(config: Config, path: str) -> str | None:
    try:
        return (config.root / path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _python_tree(config: Config, change: FileChange) -> ast.AST | None:
    if change.deleted or not change.path.endswith(".py") or not change.added:
        return None
    text = _source(config, change.path)
    try:
        return ast.parse(text) if text is not None else None
    except SyntaxError:
        return None


# --- function shape ----------------------------------------------------------


@functools.lru_cache(maxsize=128)
def _functions_in(path: str, text: str) -> tuple[code.Function, ...]:
    return tuple(code.functions(path, text))


def _changed_functions(
    changes: list[FileChange], config: Config
) -> Iterator[tuple[str, code.Function]]:
    """(path, function) for each new or changed function outside tests."""
    for change in changes:
        if change.deleted or not change.added or not code.supported(change.path):
            continue
        if is_test(change.path, config):
            continue
        text = _source(config, change.path)
        if text is None:
            continue
        added = {n for n, _ in change.added}
        for function in _functions_in(change.path, text):
            if function.touches(added):
                yield change.path, function


def _label(function: code.Function) -> str:
    return f"`{function.name}`" if function.name else "an anonymous function"


# (rule, limit key, measure, message, fix)
_SHAPES = {
    "complexity": (
        "complexity",
        lambda f: f.complexity,
        "has {n} paths through it (limit {limit}), hard to test and review",
        "split it into smaller functions, return early, or replace long if/else chains "
        "with a lookup",
    ),
    "long-function": (
        "function_lines",
        lambda f: f.code_lines,
        "is {n} lines of code (limit {limit}), too much to understand at once",
        "split it into smaller functions that each do one thing",
    ),
    "deep-nesting": (
        "nesting",
        lambda f: f.nesting,
        "nests control blocks {n} deep (limit {limit}), hard to follow",
        "return early, or move the inner blocks into their own functions",
    ),
    "many-parameters": (
        "parameters",
        lambda f: f.parameters,
        "takes {n} parameters (limit {limit}), easy to call wrongly",
        "group related parameters into one object, or split the function",
    ),
}


def _shape_check(rule: str) -> Callable[[list[FileChange], Config], list[Finding]]:
    key, measure, message, fix = _SHAPES[rule]

    def check(changes: list[FileChange], config: Config) -> list[Finding]:
        limit = config.section("limits")[key]
        findings = []
        for path, function in _changed_functions(changes, config):
            n = measure(function)
            if n > limit:
                text = f"{_label(function)} " + message.format(n=n, limit=limit)
                findings.append(
                    Finding(rule, config.severity(rule), text, path, function.start, fix)
                )
        return findings

    check.__name__ = rule.replace("-", "_")
    check.__doc__ = f"The {rule} rule for new or changed functions in any language."
    return check


complexity = _shape_check("complexity")
long_function = _shape_check("long-function")
deep_nesting = _shape_check("deep-nesting")
many_parameters = _shape_check("many-parameters")


# --- duplication ----------------------------------------------------------------


def _meaningful(text: str) -> str | None:
    stripped = " ".join(text.split())
    return None if _TRIVIAL.match(stripped) else stripped


def _windows(lines: list[tuple[int, str]], size: int) -> Iterator[tuple[int, str]]:
    """Hashes of every run of ``size`` meaningful lines, with the run's first line."""
    kept = [(n, m) for n, t in lines if (m := _meaningful(t)) is not None]
    for i in range(len(kept) - size + 1):
        window = [m for _, m in kept[i : i + size]]
        if len(set(window)) < 3:
            continue  # a run of near-identical lines is a pattern, not copied logic
        block = "\n".join(window)
        yield kept[i][0], hashlib.sha1(block.encode()).hexdigest()


def _existing_blocks(config: Config, size: int, skip: set[str]) -> dict[str, str]:
    """Block hash -> where it is, for every tracked code file except ``skip``."""
    blocks: dict[str, str] = {}
    for rel in git.ls_files(config.root):
        if rel in skip or not rel.endswith(CODE_SUFFIXES) or is_test(rel, config):
            continue
        text = _source(config, rel)
        if text is None or len(text) > 500_000:
            continue
        numbered = list(enumerate(text.splitlines(), start=1))
        for line, digest in _windows(numbered, size):
            blocks.setdefault(digest, f"{rel}:{line}")
    return blocks


def duplication(changes: list[FileChange], config: Config) -> list[Finding]:
    size = config.section("limits")["duplicate_lines"]
    candidates = [
        c
        for c in changes
        if not c.deleted
        and c.path.endswith(CODE_SUFFIXES)
        and not is_test(c.path, config)
        and len(c.added) >= size
    ]
    if not candidates:
        return []
    existing = _existing_blocks(config, size, {c.path for c in candidates})
    findings = []
    for change in candidates:
        seen: dict[str, int] = {}
        for line, digest in _windows(change.added, size):
            # A repeat inside the change counts only if it does not overlap the first
            # copy, so a run of identical lines is not "duplicated" against itself.
            earlier = seen.get(digest)
            inside = earlier is not None and line - earlier >= size
            where = existing.get(digest) or (f"{change.path}:{earlier}" if inside else None)
            seen.setdefault(digest, line)
            if where:
                findings.append(
                    Finding(
                        "duplication",
                        config.severity("duplication"),
                        f"{size}+ lines repeat code already at {where}",
                        change.path,
                        line,
                        "reuse or extract the existing code instead of copying it",
                    )
                )
                break  # one finding per file is enough to act on
    return findings


# --- unused code --------------------------------------------------------------


def _exported(tree: ast.AST) -> set[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets
        ):
            try:
                return set(ast.literal_eval(node.value))
            except ValueError:
                return set()
    return set()


def _new_definitions(tree: ast.Module, added: set[int]) -> Iterator[ast.AST]:
    # Module level only: methods are often called by frameworks (a view's `get`, a
    # command's `handle`) without being named anywhere in the repository.
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        name = node.name
        if node.lineno not in added or node.decorator_list:
            continue
        if name.startswith("__") or name == "main" or name.startswith(("test", "Test")):
            continue
        yield node


def _references(config: Config, name: str) -> int:
    """How many tracked lines mention the name as a whole word (definition included)."""
    out = git.run(
        config.root, "grep", "--untracked", "-w", "-c", "-I", "-e", name, "--", ".", check=False
    )
    return sum(int(line.rsplit(":", 1)[1]) for line in out.splitlines() if ":" in line)


def unused_code(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for change in changes:
        if change.deleted or not change.added or is_test(change.path, config):
            continue
        added = {n for n, _ in change.added}
        for kind, name, line in _new_unused_candidates(config, change, added):
            if not kind.startswith("Terraform") and _references(config, name) > 1:
                continue
            findings.append(
                Finding(
                    "unused-code",
                    config.severity("unused-code"),
                    f"new {kind} `{name}` is not used anywhere in the repository",
                    change.path,
                    line,
                    "use it, or leave it out until it is needed",
                )
            )
    return findings


def _terraform_unused(
    config: Config, change: FileChange, added: set[int]
) -> Iterator[tuple[str, str, int]]:
    """(kind, name, line) for new Terraform variables and locals nothing in the module
    uses as var.name or local.name."""
    text = _source(config, change.path)
    folder = str(Path(change.path).parent)
    for block in terraform.read(text or ""):
        if block.kind not in ("variable", "local") or block.line not in added:
            continue
        prefix = "var" if block.kind == "variable" else "local"
        out = git.run(
            config.root, "grep", "--untracked", "-F", "-w", "-l", "-e",
            f"{prefix}.{block.name}", "--", f"{folder}/*.tf", check=False,
        )  # fmt: skip
        if not out.strip():
            yield f"Terraform {block.kind}", block.name, block.line


def _python_unused(
    config: Config, change: FileChange, added: set[int]
) -> Iterator[tuple[str, str, int]]:
    if Path(change.path).name == "__init__.py":
        return
    tree = _python_tree(config, change)
    if tree is None:
        return
    exported = _exported(tree)
    for node in _new_definitions(tree, added):
        if node.name not in exported:
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            yield kind, node.name, node.lineno


def _private_unused(
    config: Config, change: FileChange, added: set[int]
) -> Iterator[tuple[str, str, int]]:
    text = _source(config, change.path) if code.supported(change.path) else None
    for name, line in code.private_definitions(change.path, text) if text else ():
        if line in added:
            yield "private definition", name, line


def _new_unused_candidates(
    config: Config, change: FileChange, added: set[int]
) -> Iterator[tuple[str, str, int]]:
    """(kind, name, line) for new definitions that only this repository could call."""
    if change.path.endswith(".tf"):
        return _terraform_unused(config, change, added)
    if change.path.endswith(".py"):
        return _python_unused(config, change, added)
    return _private_unused(config, change, added)
