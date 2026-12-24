"""What `clerk judge` learns of an approved test file by reading it, before anything runs."""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Callable, Iterator

MARK = b"@unittest.expectedFailure"
# What loads code, or starts a program, in a way that is not `import` or `subprocess`. Any module
# that uses one of these leads to it too, such as `subprocess.os.system`.
TURNED_AWAY = re.compile(
    r"(\w+\.)*(importlib|runpy|pty|multiprocessing|_?ctypes|_posixsubprocess)(\..*)?"
    r"|(\w+\.)*concurrent\.futures\.(process(\..*)?|ProcessPoolExecutor)"
    r"|(\w+\.)*(os|posix)\.(system|\*|(spawn|exec|fork|posix_spawn)\w*)"
    r"|((\w+\.)*builtins\.)?(exec|eval|__import__)|builtins\.\*"
)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def find_marks(source: bytes) -> set[int]:
    """The lines, from 0, that hold nothing but a test's `expectedFailure` mark."""
    lines = source.split(b"\n")
    try:
        nodes = list(ast.walk(ast.parse(source)))
    except (SyntaxError, ValueError):
        return set()
    decorators = [d.lineno - 1 for node in nodes for d in getattr(node, "decorator_list", ())]
    return {at for at in decorators if at < len(lines) and lines[at].strip() == MARK}


def take_marks_off(source: bytes) -> bytes:
    """The same file without its marks. Every other line keeps its number."""
    marks = find_marks(source)
    return b"\n".join(b"" if at in marks else x for at, x in enumerate(source.split(b"\n")))


def only_marks_gone(approved: bytes, build: bytes) -> bool:
    """Whether `build` is `approved`, but for marks that were taken off."""
    marks, left = find_marks(approved), build.split(b"\n")[::-1]
    for at, line in enumerate(approved.split(b"\n")):
        if left and left[-1] == line:
            left.pop()
        elif at not in marks:
            return False
    return not left


def find_tests(source: bytes) -> list[str]:
    """Every `test*` function by its name in the file, such as `Card.test_x`. One that hides
    another of its name is listed twice."""
    found, left = [], [(ast.parse(source), "")]
    for node, within in left:
        for child in ast.iter_child_nodes(node):
            name = f"{within}{child.name}" if isinstance(child, (*FUNCTIONS, ast.ClassDef)) else ""
            if isinstance(child, FUNCTIONS) and child.name.startswith("test"):
                found.append(name)
            left.append((child, f"{name}." if name else within))
    return found


def find_imports(tree: ast.AST, package: str) -> Iterator[tuple[int, str, str, str]]:
    """(line, module, full name, name here) of every import, in functions too."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for one in node.names:
                yield node.lineno, one.name, one.name, one.asname or ""
        elif isinstance(node, ast.ImportFrom):
            above = package.split(".")[: package.count(".") + 2 - node.level] if node.level else []
            module = ".".join([*above, *([node.module] if node.module else [])]) or "."
            for one in node.names:
                yield node.lineno, module, f"{module}.{one.name}", one.asname or one.name


def find_names(tree: ast.AST, known: dict[str, str]) -> Iterator[tuple[int, str]]:
    """(line, full name) of everything the file names, such as `os.system`. Of what is no module,
    only the name itself: `self.pty` is the test's own."""
    for node in ast.walk(tree):
        words, at = [], node
        while isinstance(at, ast.Attribute):
            words, at = [at.attr, *words], at.value
        if isinstance(at, ast.Name):
            yield at.lineno, ".".join([known[at.id], *words] if at.id in known else [at.id])


def read_file(source: bytes, package: str) -> tuple[set[str], str]:
    """What a file of the module `package` imports from its own top folder, and what turns the
    file away, or ""."""
    tree, known, inside = ast.parse(source), {}, set()
    for line, module, full, here in find_imports(tree, package):
        top = module.split(".")[0]
        known |= {here: full} if here else {top: top}
        if top == package.split(".")[0]:
            inside |= {module, full}
        elif TURNED_AWAY.fullmatch(module) or TURNED_AWAY.fullmatch(full):
            return inside, f"uses {full} (line {line})"
        elif top not in sys.stdlib_module_names:
            return inside, f"imports {module} (line {line})"
    for line, name in find_names(tree, known):
        if TURNED_AWAY.fullmatch(name):
            return inside, f"uses {name} (line {line})"
    return inside, ""


def find_files(names: set[str], files: set[str]) -> Iterator[tuple[str, str]]:
    """The module and file of each name, and of each folder it is in below the top one."""
    for name in sorted(names):
        parts = name.split(".")
        for end in range(2, len(parts) + 1):
            path = "/".join(parts[:end])
            if both := [f for f in (f"{path}/__init__.py", f"{path}.py") if f in files]:
                yield ".".join(parts[:end]), both[0]


def read_tests(tests: str, files: set[str], read: Callable[[str], bytes]) -> tuple[dict, str]:
    """Follow the imports of the approved test file through its own top folder. Returns the file
    of each module, and what cannot be judged, by the name of its file, or ""."""
    start = tests.removesuffix(".py").replace("/", ".")
    found: dict[str, str] = {}
    left = [*find_files({start}, files)]
    for module, file in left:
        if module in found:
            continue
        found[module] = file
        package = module if file.endswith("/__init__.py") else module.rpartition(".")[0]
        try:
            inside, problem = read_file(read(file), package)
        except (SyntaxError, ValueError) as error:
            problem = f"cannot be loaded: {error}"
        if problem:
            return found, f"{file} {problem}"
        left += find_files(inside, files)
    return found, ""
