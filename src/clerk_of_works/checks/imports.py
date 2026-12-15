"""Invented imports: code that imports a module the repository does not have.

AI tools often call a helper that sounds right but was never written. This
check resolves imports against the files in the repository:

- Python: relative imports (``from .utils import x``), and absolute imports of
  the project's own packages (``from app.utils import x`` when ``app/`` exists
  at the root or under ``src/``). Third-party packages are left to
  ``clerk deps``.
- JavaScript and TypeScript: relative imports (``./helpers``, ``../lib/x``),
  trying the usual extensions, ``index`` files and TypeScript's ``.js``-means-
  ``.ts`` convention. Path aliases such as ``@/`` are not resolved.

Strings and comments are blanked first, so an example inside a docstring is
not mistaken for an import. Added lines only.
"""

from __future__ import annotations

import re
from pathlib import Path

from clerk_of_works import git
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from clerk_of_works.mutation import code_view

_PY_FROM = re.compile(r"^\s*from\s+(\.*)([\w.]*)\s+import\s+\(?\s*([\w\s,]*)")
_PY_IMPORT = re.compile(r"^\s*import\s+([\w.]+(?:\s*,\s*[\w.]+)*)")
_JS_SPEC = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\(\s*|^\s*import\s+)["'](\.{1,2}/[^"'?#]+)"""
)
_JS_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte")
_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json", ".vue", ".svelte", ".d.ts")
GENERATED = re.compile(r"(_pb2|_pb2_grpc|_generated)$")


def _python_module_exists(base: Path, parts: list[str]) -> bool:
    target = base.joinpath(*parts) if parts else base
    return (
        target.with_suffix(".py").is_file()
        or target.is_dir()
        or target.with_suffix(".pyi").is_file()
    )


def _first_party_base(root: Path, top: str) -> Path | None:
    for base in (root, root / "src"):
        if (base / top).is_dir() or (base / f"{top}.py").is_file():
            return base
    return None


def _python_missing(root: Path, path: str, line: str) -> str | None:
    """The module name if this import line names a missing first-party module."""
    here = (root / path).parent
    match = _PY_FROM.match(line)
    if match and any(GENERATED.search(n.strip()) for n in match.group(3).split(",")):
        return None  # e.g. "from app.proto import user_pb2": made at build time
    if match:
        dots, module = match.group(1), match.group(2)
        if dots:
            base = here
            for _ in range(len(dots) - 1):
                base = base.parent
            if not module:  # "from . import x": x may be a name in __init__.py
                return None
            parts = module.split(".")
            target = base.joinpath(*parts)
            found = _python_module_exists(base, parts) or _ignored(root, target)
            return None if found else dots + module
        names = [module]
    else:
        plain = _PY_IMPORT.match(line)
        if not plain:
            return None
        names = [n.strip() for n in plain.group(1).split(",")]
    for name in names:
        parts = name.split(".")
        base = _first_party_base(root, parts[0])
        if base is None or GENERATED.search(parts[-1]):
            continue  # third-party, standard library or generated: not ours to judge
        if not _python_module_exists(base, parts) and not _ignored(root, base.joinpath(*parts)):
            return name
    return None


def _js_exists(target: Path) -> bool:
    if target.is_file():
        return True
    stem = target.with_suffix("") if target.suffix in (".js", ".jsx", ".mjs", ".cjs") else target
    candidates = [Path(f"{stem}{ext}") for ext in _JS_EXTENSIONS]
    candidates += [target / f"index{ext}" for ext in _JS_EXTENSIONS]
    return any(c.is_file() for c in candidates)


def _js_missing(root: Path, path: str, line: str) -> list[str]:
    here = (root / path).parent
    return [
        spec
        for spec in _JS_SPEC.findall(line)
        if not _js_exists(here / spec) and not _ignored(root, here / spec)
    ]


def _ignored(root: Path, target: Path) -> bool:
    """Build output (generated code, compiled assets) is usually git-ignored."""
    try:
        rel = target.resolve().relative_to(root).as_posix()
    except ValueError:
        return False
    return git.succeeds(root, "check-ignore", "-q", "--no-index", "--", rel)


def _finding(config: Config, path: str, line: int, name: str) -> Finding:
    return Finding(
        "invented-import",
        config.severity("invented-import"),
        f"imports `{name}`, which does not exist in this repository",
        path,
        line,
        "check the module name and path; write the module if it is meant to be new",
    )


def invented_imports(changes: list[FileChange], config: Config) -> list[Finding]:
    root = config.root
    findings = []
    for change in changes:
        is_python = change.path.endswith(".py")
        if change.deleted or not (is_python or change.path.endswith(_JS_SUFFIXES)):
            continue
        try:
            view = code_view(change.path, (root / change.path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        for number, text in change.added:
            masked = view[number - 1] if number <= len(view) else text
            if is_python:
                if masked.strip() != text.strip():
                    continue  # part of a string or comment
                missing = _python_missing(root, change.path, text)
                names = [missing] if missing else []
            else:
                names = _js_missing(root, change.path, text)
            findings.extend(_finding(config, change.path, number, n) for n in names)
    return findings
