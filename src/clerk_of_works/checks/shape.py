"""Code shape: complexity, duplication and unused code in what a change adds.

Over-engineering, copy-paste and speculative code are common in AI-written
changes. These checks are narrow so they are right when they fire, and they
look only at what the change adds:

- ``complexity`` (Python): a new or changed function with cyclomatic complexity
  above ``[limits] complexity`` (10, McCabe's threshold), measured with Python's
  own parser. For other languages, use the linter's rule, such as ESLint's
  ``complexity``.
- ``duplication`` (any language): a run of ``[limits] duplicate_lines`` (6) or
  more added lines that repeats a block already in the repository. Blank lines,
  comments, imports and brackets are ignored. Tests are not judged.
- ``unused-code`` (Python): a new function or class that nothing in the
  repository refers to. Tests, decorated definitions (routes, fixtures,
  commands), dunder methods, ``main`` and names in ``__all__`` are left alone.
"""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Iterator
from pathlib import Path

from clerk_of_works import git
from clerk_of_works.checks.quality import CODE_SUFFIXES
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from clerk_of_works.paths import matches_any

# Decision points as the McCabe tool and ruff's C901 count them, so the numbers agree
# with the linters teams already run.
_BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.match_case)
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


def _functions(tree: ast.AST) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield node


def _is_test(path: str, config: Config) -> bool:
    return matches_any(path, config.section("paths")["tests"])


# --- complexity ---------------------------------------------------------------


def cyclomatic(node: ast.AST) -> int:
    """McCabe complexity: 1 + decision points. Nested functions add their own score,
    as ruff's C901 does, so the numbers agree with the linter."""
    score = 1
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            score += cyclomatic(child)
            continue
        if isinstance(child, ast.Lambda | ast.ClassDef):
            continue
        if isinstance(child, _BRANCHES):
            score += 1
        stack.extend(ast.iter_child_nodes(child))
    return score


def complexity(changes: list[FileChange], config: Config) -> list[Finding]:
    limit = config.section("limits")["complexity"]
    findings = []
    for change in changes:
        tree = _python_tree(config, change)
        if tree is None:
            continue
        added = {n for n, _ in change.added}
        for fn in _functions(tree):
            end = fn.end_lineno or fn.lineno
            if not added.intersection(range(fn.lineno, end + 1)):
                continue  # untouched function
            score = cyclomatic(fn)
            if score > limit:
                findings.append(
                    Finding(
                        "complexity",
                        config.severity("complexity"),
                        f"`{fn.name}` has {score} paths through it (limit {limit}), "
                        "hard to test and review",
                        change.path,
                        fn.lineno,
                        "split it into smaller functions, or flatten nested conditions",
                    )
                )
    return findings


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
    for rel in git.run(config.root, "ls-files", check=False).splitlines():
        if rel in skip or not rel.endswith(CODE_SUFFIXES) or _is_test(rel, config):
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
        and not _is_test(c.path, config)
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
        if _is_test(change.path, config) or Path(change.path).name == "__init__.py":
            continue
        tree = _python_tree(config, change)
        if tree is None:
            continue
        exported = _exported(tree)
        added = {n for n, _ in change.added}
        for node in _new_definitions(tree, added):
            if node.name in exported or _references(config, node.name) > 1:
                continue
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            findings.append(
                Finding(
                    "unused-code",
                    config.severity("unused-code"),
                    f"new {kind} `{node.name}` is not used anywhere in the repository",
                    change.path,
                    node.lineno,
                    "use it, or leave it out until it is needed",
                )
            )
    return findings
