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
- Go: imports under the module path in ``go.mod`` must be a folder of Go files.
- Java, Kotlin and Scala: imports under the project's own package root (the
  longest prefix all its ``package`` lines share) must name a declared package.
- C#: ``using`` under the project's own namespace root must name a namespace
  the project declares.
- PHP: ``use`` under a PSR-4 prefix in ``composer.json``, and ``require`` or
  ``include`` of ``__DIR__`` paths, must name a file or folder that exists.
- Ruby ``require_relative``, Rust ``mod name;`` and C or C++ ``#include "x.h"``
  must name a file that exists.
- Terraform: a module ``source`` that is a local path (``./modules/net``) must be
  a folder of Terraform files.

Imports from outside the project are left to ``clerk deps``.

Strings and comments are blanked first, so an example inside a docstring is
not mistaken for an import. Added lines only.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from clerk_of_works import git
from clerk_of_works.code import mask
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
_GO_IMPORT = re.compile(r'^\s*(?:import\s+)?(?:[\w.]+\s+)?"([^"]+)"\s*$')
_JVM_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+?)(\.\*)?\s*(?:as\s+\w+)?;?\s*$")
_CS_USING = re.compile(r"^\s*(?:global\s+)?using\s+(static\s+)?([\w.]+)\s*;")
_PHP_USE = re.compile(r"^\s*use\s+\\?([\w\\]+)(?:\s+as\s+\w+)?\s*;")
_PHP_INCLUDE = re.compile(
    r"""\b(?:require|include)(?:_once)?\s*\(?\s*__DIR__\s*\.\s*["']([^"']+)"""
)
_RUBY_RELATIVE = re.compile(r"""^\s*require_relative\s*\(?\s*["']([^"']+)["']""")
_RUST_MOD = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;")
_TF_LOCAL_SOURCE = re.compile(r'^\s*source\s*=\s*"(\.{1,2}/[^"]+)"')
_C_INCLUDE = re.compile(r'^\s*#\s*include\s+"([^"]+)"')
_JVM = (".java", ".kt", ".kts", ".scala")
_C = (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp")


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


class _Project:
    """Facts about the repository that several imports need, read once per run."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @functools.cached_property
    def files(self) -> list[str]:
        return git.ls_files(self.root)

    def declared(self, pattern: str, *globs: str) -> set[str]:
        """Names declared by lines matching a POSIX pattern (git grep has no \\s or \\w)."""
        out = git.run(self.root, "grep", "-h", "-o", "-E", pattern, "--", *globs, check=False)
        return {line.split()[-1].rstrip(";{") for line in out.splitlines() if line.strip()}

    @functools.cached_property
    def packages(self) -> set[str]:
        return self.declared(
            r"^package[[:space:]]+[A-Za-z_][A-Za-z0-9_.]*", *(f"*{s}" for s in _JVM)
        )

    @functools.cached_property
    def namespaces(self) -> set[str]:
        return self.declared(r"^[[:space:]]*namespace[[:space:]]+[A-Za-z_][A-Za-z0-9_.]*", "*.cs")

    @functools.cached_property
    def psr4(self) -> dict[str, str]:
        try:
            data = json.loads((self.root / "composer.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        mapping = {}
        for section in ("autoload", "autoload-dev"):
            for prefix, folder in (data.get(section, {}).get("psr-4", {}) or {}).items():
                if isinstance(folder, str):
                    mapping[prefix] = folder
        return mapping


def _shared_root(names: set[str], minimum: int) -> str | None:
    """The longest dotted prefix every name shares, if it is at least ``minimum`` parts."""
    split = [n.split(".") for n in names]
    if not split:
        return None
    shared = []
    for parts in zip(*split, strict=False):
        if len(set(parts)) != 1:
            break
        shared.append(parts[0])
    return ".".join(shared) if len(shared) >= minimum else None


def _go_missing(project: _Project, path: str, line: str) -> list[str]:
    match = _GO_IMPORT.match(line)
    if not match:
        return []
    here = (project.root / path).parent
    for folder in (here, *here.parents):
        mod = folder / "go.mod"
        if mod.is_file():
            module = re.search(r"^module\s+(\S+)", mod.read_text(encoding="utf-8"), re.M)
            break
        if folder == project.root:
            return []
    else:
        return []
    name = match.group(1)
    if not module or not name.startswith(module.group(1) + "/"):
        return []
    target = folder / name[len(module.group(1)) + 1 :]
    return [] if target.is_dir() and any(target.glob("*.go")) else [name]


def _jvm_missing(project: _Project, path: str, line: str) -> list[str]:
    match = _JVM_IMPORT.match(line)
    root = _shared_root(project.packages, 2)
    if not match or root is None or not match.group(1).startswith(root + "."):
        return []
    parts = match.group(1).split(".")
    upper = next((i for i, p in enumerate(parts) if p[:1].isupper()), None)
    package = parts[:upper] if upper is not None else parts if match.group(2) else parts[:-1]
    return [] if ".".join(package) in project.packages else [match.group(1)]


def _cs_missing(project: _Project, path: str, line: str) -> list[str]:
    match = _CS_USING.match(line)
    root = _shared_root(project.namespaces, 1)
    if not match or root is None:
        return []
    name = match.group(2)
    if match.group(1):
        name = name.rsplit(".", 1)[0]  # using static Namespace.Class;
    if not (name == root or name.startswith(root + ".")):
        return []
    known = name in project.namespaces or any(n.startswith(name + ".") for n in project.namespaces)
    return [] if known else [match.group(2)]


def _php_missing(project: _Project, path: str, line: str) -> list[str]:
    here = (project.root / path).parent
    missing = [
        p
        for p in _PHP_INCLUDE.findall(line)
        if not (here / p.lstrip("/")).exists() and not _ignored(project.root, here / p.lstrip("/"))
    ]
    use = _PHP_USE.match(line)
    prefixes = sorted(project.psr4, key=len, reverse=True)
    prefix = next((p for p in prefixes if use and use.group(1).startswith(p)), None)
    if use and prefix is not None:
        name = use.group(1)
        target = project.root / project.psr4[prefix] / name[len(prefix) :].replace("\\", "/")
        # Other packages can share a prefix (Slim\Http is not in slim/slim), so only a
        # missing class in a namespace folder this project has counts.
        if target.parent.is_dir() and not (target.with_suffix(".php").is_file() or target.is_dir()):
            missing.append(name)
    return missing


def _ruby_missing(project: _Project, path: str, line: str) -> list[str]:
    match = _RUBY_RELATIVE.match(line)
    if not match:
        return []
    target = (project.root / path).parent / match.group(1)
    found = target.is_file() or target.with_name(target.name + ".rb").is_file()
    return [] if found else [match.group(1)]


def _rust_missing(project: _Project, path: str, line: str) -> list[str]:
    match = _RUST_MOD.match(line)
    if not match:
        return []
    file = project.root / path
    folder = file.parent if file.name in ("mod.rs", "lib.rs", "main.rs") else file.with_suffix("")
    name = match.group(1)
    places = (folder, file.parent)
    found = any((f / f"{name}.rs").is_file() or (f / name / "mod.rs").is_file() for f in places)
    return [] if found else [name]


def _c_missing(project: _Project, path: str, line: str) -> list[str]:
    match = _C_INCLUDE.match(line)
    if not match:
        return []
    name = match.group(1)
    if ((project.root / path).parent / name).is_file():
        return []
    found = any(f == name or f.endswith("/" + name) for f in project.files)
    return [] if found else [name]


def _terraform_missing(project: _Project, path: str, line: str) -> list[str]:
    match = _TF_LOCAL_SOURCE.match(line)
    if not match:
        return []
    target = (project.root / path).parent / match.group(1)
    return [] if target.is_dir() and any(target.glob("*.tf")) else [match.group(1)]


_OTHER_LANGUAGES = (
    (".go", _go_missing),
    (_JVM, _jvm_missing),
    (".cs", _cs_missing),
    (".php", _php_missing),
    (".rb", _ruby_missing),
    (".rs", _rust_missing),
    (_C, _c_missing),
    (".tf", _terraform_missing),
)


def invented_imports(changes: list[FileChange], config: Config) -> list[Finding]:
    root = config.root
    project = _Project(root)
    findings = []
    for change in changes:
        other = next((f for s, f in _OTHER_LANGUAGES if change.path.endswith(s)), None)
        if change.deleted:
            continue
        if other is not None:
            findings.extend(_other_language(config, project, change, other))
            continue
        is_python = change.path.endswith(".py")
        if not (is_python or change.path.endswith(_JS_SUFFIXES)):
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


def _other_language(
    config: Config, project: _Project, change: FileChange, missing
) -> list[Finding]:
    try:
        view = mask(change.path, (config.root / change.path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return []
    findings = []
    for number, text in change.added:
        if number <= len(view) and not view[number - 1].strip():
            continue  # a comment
        if number >= 2 and "#[path" in view[number - 2]:
            continue  # Rust: the module's file is named explicitly
        names = missing(project, change.path, text)
        findings.extend(_finding(config, change.path, number, n) for n in names)
    return findings
