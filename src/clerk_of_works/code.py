"""A small reader for source code in any common language.

The code-shape checks need to know where functions start and end, what they
take and how they branch. Parsing every language properly would need a parser
per language, which the standard-library rule rules out. Instead, this reader
uses the structure most languages share, the way cross-language tools such as
lizard do:

- strings and comments are blanked first, so their contents never count;
- brace languages (C, C++, C#, Dart, Go, Java, JavaScript, Kotlin, PHP, Rust,
  Scala, Swift, TypeScript): a function is a ``{`` block whose header has a
  parameter list, a function keyword or an arrow, and control blocks (``if``,
  ``for``, ``catch`` ...) are told apart from functions by their keyword;
- Ruby: ``def`` up to its matching ``end``;
- Python: Python's own parser, which is exact.

It is a reader, not a parser: unusual code can fool it. The checks built on it
look only at what a change adds and warn by default, so a wrong guess costs a
glance, not a blocked commit.
"""

from __future__ import annotations

import ast
import bisect
import io
import re
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

BRACE_SUFFIXES = (
    ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".cs", ".dart", ".go", ".java", ".js",
    ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".kt", ".kts", ".php", ".rs", ".scala", ".swift",
)  # fmt: skip
SUFFIXES = (*BRACE_SUFFIXES, ".py", ".rb")
# Terraform and other HCL: masked like code, but it has no functions to judge.
TERRAFORM_SUFFIXES = (".tf", ".hcl", ".tfvars")
_JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Languages where every function starts with a keyword, so nothing else is mistaken
# for one (a Kotlin call with a trailing lambda, say).
_KEYWORD = {".go": "func", ".rs": "fn", ".kt": "fun", ".kts": "fun", ".swift": "func",
            ".scala": "def", ".php": "function"}  # fmt: skip
_CONTROL = _words(
    "if else for foreach while do switch case catch try finally using lock synchronized "
    "fixed unsafe checked unchecked when match loop select defer go with until unless "
    "elseif return new typeof sizeof await yield throw guard"
)
_SIGNS = re.compile(r"\bfunction\b|[(){}\[\];]")  # all that tells where a block starts or ends
_RUST_CHARACTER = re.compile(r"'(\\u\{[0-9a-fA-F]+\}|\\.|[^\\'\n])'")
# Ruby <<~SQL and PHP <<<EOT heredocs. Upper-case names only, so `list << item` stays code.
_HEREDOC = re.compile(r"<<(?:<\s*|[~-]?)([\"']?)([A-Z_][A-Z0-9_]*)\1")
_REGEX_AFTER = _words("return typeof case in of yield await void delete throw else do")
_TYPE_WORDS = re.compile(r"\b(class|struct|interface|record|enum|namespace|impl|trait|object)\b")
_LEADING_ATTRIBUTES = re.compile(r"^(\s*(@[\w.]+(\([^()]*\))?|#?\[[^\[\]]*\]))+")
_NAMED_ARROW = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:const|let|var|readonly|private|public|protected|static|\s)*"
    r"(\w+)\s*(?::[^=]*)?=\s*(?:async\s*)?(\([^()]*\)|\w+)\s*(?::\s*[^=]+)?=>$"
)
# The parameters of an arrow function: what stands right before the arrow or before a `: type`.
_ARROW_PARAMETERS = re.compile(r"(\([^()]*\)|(?<!\w)\w+)\s*(:(?=[\s\S])|\Z)")
# Between a parameter list and its `{` there can be a return type, `throws`, `where` or
# modifiers, but never brackets, braces, a semicolon or `=`. A character class keeps the
# check linear on any input.
_NOT_AFTER_PARAMS = re.compile(r"[(){};=]")
_DECISIONS = re.compile(
    r"\b(if|for|foreach|while|case|catch|except|rescue|when|elsif|unless|until)\b"
    r"|\bguard\b|&&|\|\||(?<=\s)\?(?=\s)"
)
_RUBY_DECISIONS = re.compile(r"\b(and|or)\b")
_RUBY_START = re.compile(r"^\s*(def|class|module|if|unless|while|until|case|begin|for)\b")
_RUBY_CONTROL = frozenset({"if", "unless", "while", "until", "case", "begin", "for"})
_RUBY_DEF = re.compile(r"^(\s*)def\s+(?:self\.)?([\w?!=]+|\[\]=?)\s*(\(([^)]*)\)|[^=\n]*)?(=)?")
_NESTING = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.Match)
_FSTRING_MIDDLE = getattr(tokenize, "FSTRING_MIDDLE", -1)
_PY_BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.match_case)


@dataclass
class Function:
    name: str  # "" for an anonymous function
    start: int  # 1-based line of the header
    end: int  # 1-based line of the closing brace or `end`
    parameters: int = 0
    complexity: int = 1  # McCabe: 1 + decision points
    nesting: int = 0  # deepest stack of control blocks inside it
    code_lines: int = 0  # lines with code, not blank or comment
    lines: set[int] = field(default_factory=set)

    def touches(self, added: set[int]) -> bool:
        return not added.isdisjoint(range(self.start, self.end + 1))


def supported(path: str) -> bool:
    return path.lower().endswith(SUFFIXES)


def functions(path: str, text: str) -> list[Function]:
    """Outermost functions and methods in the file. Nested functions and lambdas count
    towards the function holding them, as ruff's and lizard's measures do."""
    lower = path.lower()
    if lower.endswith(".py"):
        return _python(text)
    if lower.endswith(".rb"):
        return _ruby(mask(path, text))
    if lower.endswith(BRACE_SUFFIXES):
        return _BraceReader(Path(lower).suffix, mask(path, text)).read()
    return []


# --- masking ------------------------------------------------------------------


def mask(path: str, text: str) -> list[str]:
    """The file with comments blanked to spaces and strings filled with ``_``, line for
    line, so braces, keywords and commas inside them are not read as code, while a
    string still reads as a value."""
    if path.lower().endswith(".py"):
        return _mask_python(text)
    lang = _Lang(Path(path.lower()).suffix)
    places = _Places(text, lang.suffix == ".rs")
    out = list(text)
    i, previous = 0, "\n"  # previous: last code character, to tell a regex from division
    while i < len(text):
        found = _literal_at(places, i, lang, previous)
        if found is None:
            if not text[i].isspace() or (text[i] == "\n" and previous in "{};"):
                previous = text[i]
            i += 1
            continue
        stop, filler = found
        for k in range(i, min(stop, len(text))):
            if out[k] != "\n":
                out[k] = filler
        previous, i = "_", max(stop, i + 1)
    return "".join(out).split("\n")


class _Places:
    """What was found out about places in one text. Where a hole in a string or a regex ends
    depends only on the place where it starts, not on how the reader came there, so no place is
    looked at again for the same question and the time grows in step with the text."""

    def __init__(self, text: str, rust: bool) -> None:
        self.text = text
        self.rust = rust
        self.first = self.last = -1  # the part of a line that `holes` is about
        self.holes: list[int] = []
        self.no_regex = bytearray(len(text))  # 1: tried outside a [class], 2: tried inside one

    def hole_end(self, start: int) -> int:
        """The end of a ${...} or #{...} hole in a string, which can hold strings itself.
        Cautious: if the hole does not close on its line, or holds something that is not a
        plain string (a regex with a stray quote, say), it is read as ordinary string text."""
        if not self.first <= start <= self.last:
            stop = self.text.find("\n", start)
            self.first, self.last = start, len(self.text) if stop < 0 else stop
            self.holes = self._hole_ends(self.text[start : self.last])
        end = self.holes[start - self.first]
        return self.first + end if end else start

    def _hole_ends(self, line: str) -> list[int]:
        """For each place in the line, where a hole ends if the place is code in it, or 0 if it
        does not end. Read from the end back, so all that a place leads to is known. Place 0 is
        filled in last: until then, going on from an end that is 0 gives 0 again."""
        size = len(line)
        # The same for a place that is text in a "string" or in a 'string'.
        holes, doubles, singles = ([0] * (size + 2) for _ in range(3))
        for k in range(size - 1, -1, -1):
            c, after = line[k], k + 1
            hole, double, single = holes[after], doubles[after], singles[after]
            if c == "\\":
                double, single = doubles[k + 2], singles[k + 2]
            elif c == "{":
                hole = holes[hole]
            elif c == "}":
                hole = after
            elif c == '"':
                hole, double = holes[double], after
            elif c == "'":
                if self.rust:
                    match = _RUST_CHARACTER.match(line, k)
                    single = match.end() if match else 0
                hole, single = holes[single], after
            elif c in "$#" and line[after : k + 2] == "{":
                double = doubles[holes[k + 2] or k + 2]
            holes[k], doubles[k], singles[k] = hole, double, single
        return holes

    def regex_end(self, start: int) -> int:
        """Where the regex that starts here ends, or the place after its slash if it does not
        end. Stops at a place tried before: after a regex that ends, the reader never comes
        back inside it, so such a place led to no end."""
        text, tried = self.text, self.no_regex
        j, state = start + 1, 1
        while j < len(text) and text[j] != "\n" and not tried[j] & state:
            tried[j] |= state
            if text[j] == "\\":
                j += 2
                continue
            if text[j] == "[":
                state = 2
            elif text[j] == "]":
                state = 1
            elif text[j] == "/" and state == 1:
                return j + 1
            j += 1
        return start + 1  # not a regex after all, just a slash


@dataclass(frozen=True)
class _Lang:
    suffix: str

    @property
    def slashes(self) -> bool:
        return self.suffix != ".rb"

    @property
    def hashes(self) -> bool:
        return self.suffix in (".rb", ".php", *TERRAFORM_SUFFIXES)

    @property
    def heredocs(self) -> bool:
        return self.suffix in (".rb", ".php", *TERRAFORM_SUFFIXES)

    @property
    def triple_quotes(self) -> tuple[str, ...]:
        """Multi-line string delimiters: Java text blocks, C# raw strings, Kotlin, Scala and
        Swift use \"\"\"; Dart uses both kinds of quote."""
        if self.suffix == ".dart":
            return ('"""', "'''")
        langs = (".java", ".cs", ".kt", ".kts", ".scala", ".swift")
        return ('"""',) if self.suffix in langs else ()

    @property
    def regexes(self) -> bool:
        return self.suffix in (*_JS, ".rb")


def _literal_at(places: _Places, i: int, lang: _Lang, previous: str) -> tuple[int, str] | None:
    """(end, filler) for a comment or string starting at ``i``, else None."""
    text = places.text
    c, pair = text[i], text[i : i + 2]
    if (lang.slashes and pair == "//") or (lang.hashes and c == "#" and pair != "#["):
        stop = text.find("\n", i)
        return (len(text) if stop < 0 else stop), " "
    if lang.slashes and pair == "/*":
        stop = text.find("*/", i + 2)
        return (len(text) if stop < 0 else stop + 2), " "
    if lang.suffix == ".rb" and text.startswith("=begin", i) and (i == 0 or text[i - 1] == "\n"):
        stop = text.find("\n=end", i)
        return (len(text) if stop < 0 else stop + 5), " "
    heredoc = lang.heredocs and c == "<" and _HEREDOC.match(text, i)
    if heredoc:
        end = re.compile(rf"^[ \t]*{heredoc.group(2)}\b.*$", re.M).search(text, heredoc.end())
        return (end.end() if end else len(text)), "_"
    triple = next((q for q in lang.triple_quotes if text.startswith(q, i)), None)
    if triple:
        stop = text.find(triple, i + 3)
        return (len(text) if stop < 0 else stop + 3), "_"
    if lang.suffix == ".cs" and text.startswith('@"', i):
        return _verbatim_end(text, i + 2), "_"
    if c in "\"'`":
        stop = _string_end(places, i, lang.suffix == ".go")
        return None if stop is None else (stop, "_")  # None: a Rust lifetime such as 'a
    if lang.regexes and c == "/" and _regex_can_start(text, i, previous):
        stop = places.regex_end(i)
        return (stop, "_") if stop > i + 1 else None
    return None


def read_masked(root: Path, path: str) -> list[str] | None:
    """A file in the repository, masked as ``mask`` does; None if it cannot be read.
    NUL bytes are dropped, as they are from the changed lines the checks are given."""
    try:
        return mask(path, (root / path).read_text(encoding="utf-8").replace("\0", ""))
    except (OSError, UnicodeDecodeError):
        return None


def _mask_python(text: str) -> list[str]:
    lines = [list(line) for line in text.split("\n")]
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in (tokenize.COMMENT, tokenize.STRING) or token.type == _FSTRING_MIDDLE:
                filler = " " if token.type == tokenize.COMMENT else "_"
                (row, col), (end_row, end_col) = token.start, token.end
                while row <= end_row:
                    line = lines[row - 1]
                    stop = end_col if row == end_row else len(line)
                    line[col:stop] = filler * (stop - col)
                    row, col = row + 1, 0
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # unfinished code: keep what was masked so far
    return ["".join(line) for line in lines]


def _regex_can_start(text: str, i: int, previous: str) -> bool:
    """A slash starts a regex after an operator or a keyword such as return, not after
    a value, where it divides."""
    if previous in "(,=:[!&|?{};+-*%<>~^\n":
        return True
    word = re.search(r"(\w+)\s*$", text[max(0, i - 12) : i])
    return bool(word) and word.group(1) in _REGEX_AFTER


def _string_end(places: _Places, start: int, go: bool) -> int | None:
    text, quote = places.text, places.text[start]
    if places.rust and quote == "'":
        match = _RUST_CHARACTER.match(text, start)
        return match.end() if match else None
    j, n = start + 1, len(text)
    escapes = not (go and quote == "`")
    while j < n and text[j] != quote:
        if text[j] == "\\" and escapes:
            j += 2
            continue
        if quote != "'" and text[j] in "$#" and text[j + 1 : j + 2] == "{":
            j = places.hole_end(j + 2)  # "${join(", ", x)}"
            continue
        if text[j] == "\n" and quote != "`":
            return j  # unterminated: stop at the end of the line
        j += 1
    return j + 1


def _verbatim_end(text: str, j: int) -> int:
    while j < len(text):
        if text[j] == '"':
            if text[j + 1 : j + 2] != '"':
                return j + 1
            j += 1
        j += 1
    return j


# --- brace languages ------------------------------------------------------------


@dataclass
class _Block:
    function: Function | None = None  # the function whose body it is
    owner: Function | None = None  # the function it is in or whose body it is
    controls: int = 0  # control blocks open inside the owner, with this one


@dataclass
class _Header:
    """The text since the last block or statement, and what `function ... (...)` it holds."""

    start: int
    word: bool = False  # a `function` with no `(` after it yet
    opened: bool = False  # the `(` after it, with no other bracket since
    whole: bool = False  # all of it, with no `{` since

    def read(self, sign: str) -> None:
        if sign == "function":
            self.word = True
        elif sign == "(":
            self.opened, self.word = self.word, False
        elif sign == ")":
            self.whole, self.opened = self.whole or self.opened, False
        elif sign == "{":
            self.whole = False


class _BraceReader:
    def __init__(self, suffix: str, lines: list[str]) -> None:
        self.suffix = suffix
        self.lines = lines
        self.text = "\n".join(lines)
        self.starts = [0]
        for line in lines[:-1]:
            self.starts.append(self.starts[-1] + len(line) + 1)
        self.measured: dict[int, tuple[bool, int]] = {}  # many functions can share a line

    def line_of(self, index: int) -> int:
        return bisect.bisect_right(self.starts, index)

    def read(self) -> list[Function]:
        found: list[Function] = []
        stack: list[_Block] = []
        depths: list[int] = []  # bracket depth outside each open block
        header = _Header(0)
        depth = literal = 0
        for match in _SIGNS.finditer(self.text):
            i, c = match.start(), match.group()
            if literal and c in "{}":
                literal += 1 if c == "{" else -1  # inside an object literal in brackets
            elif c in "([":
                depth += 1
            elif c in ")]":
                depth = max(depth - 1, 0)
            elif c == ";" and depth == 0 and self.suffix != ".go":  # Go: `if x := f(); ok {`
                header = _Header(i + 1)
            elif c == "{" and depth and not self._body_follows(header, i):
                literal = 1  # `f(opts = { a: 1 })` or `call({ key })`: data, not a block
            elif c == "{":
                self._push(self.text[header.start : i], header.start, stack, found)
                depths.append(depth)
                header, depth = _Header(i + 1), 0
            elif c == "}" and stack:
                self._close(stack.pop(), i)
                header, depth = _Header(i + 1), depths.pop()
            header.read(c)
        for function in found:
            self._measure(function)
        return found

    def _body_follows(self, header: _Header, end: int) -> bool:
        while end > header.start and self.text[end - 1].isspace():
            end -= 1
        return header.whole or self.text.endswith(("=>", "->", ")"), header.start, end)

    def _close(self, block: _Block, at: int) -> None:
        if block.function is not None:
            block.function.end = self.line_of(at)

    def _push(self, header: str, at: int, stack: list[_Block], found: list[Function]) -> None:
        block = self._open(header, at, stack[-1] if stack else _Block())
        if block.function is not None:
            found.append(block.function)
        stack.append(block)

    def _open(self, header: str, at: int, outer: _Block) -> _Block:
        kind, name, params = classify(header, self.suffix)
        if kind == "control":
            if outer.owner is not None:
                outer.owner.nesting = max(outer.owner.nesting, outer.controls + 1)
            return _Block(None, outer.owner, outer.controls + 1)
        if kind != "function" or outer.owner is not None:
            return _Block(None, outer.owner, outer.controls)
        start = self.line_of(at + _header_start(header, name))
        function = Function(name or "", start, start, count_parameters(params))
        return _Block(function, function)

    def _measure(self, function: Function) -> None:
        for number in range(function.start - 1, function.end):
            if number not in self.measured:
                self.measured[number] = self._measure_line(self.lines[number])
            has_code, decisions = self.measured[number]
            function.code_lines += has_code
            function.complexity += decisions

    def _measure_line(self, line: str) -> tuple[bool, int]:
        """Whether the line holds code, and its decision points."""
        decisions = len(_DECISIONS.findall(line))
        if self.suffix == ".rs":
            decisions += line.count("=>")
        return bool(re.search(r"\w", line)), decisions


def _header_start(header: str, name: str | None) -> int:
    """Where the function's own header starts: its name, or for an anonymous function
    its parameters, not blank lines or a package line above it."""
    if name:
        found = [m.start() for m in re.finditer(rf"\b{re.escape(name)}\b", header)]
        if found:
            line_start = header.rfind("\n", 0, found[-1]) + 1
            return line_start + len(header[line_start:]) - len(header[line_start:].lstrip())
    stripped = header.rstrip()
    line_start = stripped.rfind("\n") + 1
    return line_start + len(stripped[line_start:]) - len(stripped[line_start:].lstrip())


def classify(header: str, suffix: str) -> tuple[str, str | None, str]:
    """("function", name, parameter text), ("control", None, "") or ("other", None, "")
    for the text before a ``{``."""
    h = _LEADING_ATTRIBUTES.sub("", _short_blanks(header)).strip()
    if not h:
        return "other", None, ""
    if h.endswith(("=>", "->")):
        if suffix == ".rs":
            return "other", None, ""  # a match arm: the match is the control block
        named = _NAMED_ARROW.match(h)
        if named:
            return "function", named.group(1), named.group(2).strip("()")
        return "function", None, _arrow_parameters(h[:-2])
    h = re.sub(r"^[\w\s,:<>?()]*->\s*(?=\S)", "", h)  # Kotlin and Swift lambda parameters
    keyword = _KEYWORD.get(suffix) or ("function" if suffix in _JS else None)
    found = _keyword_function(h, keyword, suffix) if keyword else None
    if found:
        return found
    first = re.match(r"\w+", h)
    if first and first.group(0) in _CONTROL:
        return "control", None, ""
    return ("other", None, "") if suffix in _KEYWORD else _c_style(h)


def _short_blanks(header: str) -> str:
    """Each run of blanks as one, or two if it holds a line end: `$` also matches before a last
    line end, so a line end alone could be read differently. Long runs are slow to search."""
    return re.sub(r"\s{2,}", lambda run: "\n " if "\n" in run.group() else " ", header)


def _arrow_parameters(before: str) -> str:
    """The first `(...)` or word that the arrow follows, or a `: type` with no `=` in it."""
    equals = before.rfind("=")
    for found in _ARROW_PARAMETERS.finditer(before):
        if found.start(2) > equals:
            return found.group(1).strip("()")
    return ""


def _keyword_function(h: str, keyword: str, suffix: str) -> tuple[str, str | None, str] | None:
    pattern = re.compile(
        rf"\b{keyword}\b\s*\*?\s*(?:<[^>]*>\s*)?(?:\([^()]*\)\s*)?(?:[\w.<>?]+\.)?&?(\w*)\s*"
        r"(?:<[^{}]*?>|\[[^\]]*\])?\s*\("
    )
    for match in reversed(list(pattern.finditer(h))):
        close = _matching_close(h, match.end() - 1)
        if close is not None and _opens_body(h[close + 1 :], suffix):
            return "function", match.group(1), h[match.end() : close]
    return None


def _opens_body(after: str, suffix: str) -> bool:
    """Whether the text between a parameter list and ``{`` can be a return type, so the
    block is the function's body. Return types in Go, Rust and Swift take many forms,
    so those are only checked for an expression body (`fun f() = x`) or more code on a
    later line, which Kotlin, Swift and Go allow without semicolons."""
    if suffix in _JS:
        return not _NOT_AFTER_PARAMS.search(_after_use(after))
    if re.search(r"=(?![>=])\s*\S", after):
        return False
    return not (suffix in (".kt", ".kts", ".swift", ".go") and re.search(r"\n\s*\S", after))


def _after_use(rest: str) -> str:
    """PHP closures: function ($a) use ($b) { ... }."""
    return re.sub(r"^\s*use\s*\([^()]*\)", "", rest)


def _c_style(h: str) -> tuple[str, str | None, str]:
    h = re.sub(r"\s*:\s*(base|this|super)\s*\([^()]*\)\s*$", "", h)  # C# constructor chaining
    close = _last_top_level_close(h)
    if close is None or _NOT_AFTER_PARAMS.search(h[close + 1 :]):
        return "other", None, ""
    opening = _matching_open(h, close)
    if opening is None:
        return "other", None, ""
    before = re.sub(r"<[^<>]*>\s*$", "", h[:opening].rstrip())
    name = re.search(r"(?<!\w)(\w+)\s*$", before)
    if (
        not name
        or name.group(1) in _CONTROL
        or _TYPE_WORDS.search(before)
        or re.search(r"\bnew\s+\w+$", before)
    ):
        return "other", None, ""
    return "function", name.group(1), h[opening + 1 : close]


def _matching_close(text: str, opening: int) -> int | None:
    depth = 0
    for k in range(opening, len(text)):
        depth += {"(": 1, ")": -1}.get(text[k], 0)
        if depth == 0:
            return k
    return None


def _matching_open(text: str, close: int) -> int | None:
    depth = 0
    for k in range(close, -1, -1):
        depth += {")": 1, "(": -1}.get(text[k], 0)
        if depth == 0:
            return k
    return None


def _last_top_level_close(text: str) -> int | None:
    depth = 0
    for k in range(len(text) - 1, -1, -1):
        if text[k] == ")" and depth == 0:
            return k
        depth += {"]": 1, "[": -1}.get(text[k], 0)
    return None


def count_parameters(text: str) -> int:
    """Parameters in a parameter list, ignoring commas inside types and defaults, and
    the receiver words self and this."""
    parts, depth, current = [], 0, ""
    for c in text:
        if c in "([{<":
            depth += 1
        elif c in ")]}>" and depth:
            depth -= 1
        if c == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += c
    parts.append(current)
    receivers = re.compile(r"(&\s*(mut\s+)?)?(self|this)\b|(void)?$")
    return sum(1 for p in parts if not receivers.match(p.strip()))


# --- Ruby -----------------------------------------------------------------------


def _ruby(lines: list[str]) -> list[Function]:
    found: list[Function] = []
    i = 0
    while i < len(lines):
        match = _RUBY_DEF.match(lines[i])
        if not match:
            i += 1
            continue
        params = match.group(4) if match.group(4) is not None else (match.group(3) or "")
        function = Function(match.group(2), i + 1, i + 1, count_parameters(params))
        if not match.group(5):  # `def x = 1` has no end
            function.end, function.nesting = _ruby_end(lines, i)
        body = lines[function.start - 1 : function.end]
        function.code_lines = sum(1 for line in body if re.search(r"\w", line))
        function.complexity = 1 + sum(
            len(_DECISIONS.findall(line)) + len(_RUBY_DECISIONS.findall(line)) for line in body
        )
        found.append(function)
        i = function.end
    return found


def _ruby_end(lines: list[str], start: int) -> tuple[int, int]:
    """The line of the `end` matching the def at ``start``, and the deepest nesting."""
    open_blocks: list[bool] = []  # True for a control block
    controls = deepest = 0
    for k in range(start, len(lines)):
        line = lines[k]
        for control in _ruby_openers(line):
            open_blocks.append(control)
            controls += control
            deepest = max(deepest, controls)
        for _ in re.finditer(r"\bend\b", line):
            if open_blocks:
                controls -= open_blocks.pop()
            if not open_blocks:
                return k + 1, deepest
    return len(lines), deepest


def _ruby_openers(line: str) -> list[bool]:
    """Blocks a line opens: True for control blocks, False for def, class and do."""
    opened = []
    start = _RUBY_START.match(line)
    if start:
        opened.append(start.group(1) in _RUBY_CONTROL)
    if re.search(r"=\s*(if|unless|case|begin)\b", line):
        opened.append(True)  # x = if ...
    loop_do = re.match(r"^\s*(while|until|for)\b", line)
    if re.search(r"\bdo\b(\s*\|[^|]*\|)?\s*$", line) and not loop_do:
        opened.append(False)
    return opened


# --- Python ---------------------------------------------------------------------


def _python(text: str) -> list[Function]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    found = []
    for node in _python_outermost(tree):
        args = node.args
        names = [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
        names += [a.arg for a in (args.vararg, args.kwarg) if a is not None]
        params = sum(1 for n in names if n not in ("self", "cls"))
        function = Function(node.name, node.lineno, node.end_lineno or node.lineno, params)
        function.complexity = python_complexity(node)
        function.nesting = _python_nesting(node.body, 0)
        function.code_lines = len(_python_code_lines(node))
        found.append(function)
    return found


def _python_outermost(tree: ast.AST):
    stack = list(ast.iter_child_nodes(tree))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield node
        elif isinstance(node, ast.ClassDef):
            stack.extend(ast.iter_child_nodes(node))


def python_complexity(node: ast.AST) -> int:
    """McCabe complexity as ruff's C901 counts it, so the numbers agree with the linter."""
    score = 1
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            score += python_complexity(child)
            continue
        if isinstance(child, ast.Lambda | ast.ClassDef):
            continue
        if isinstance(child, _PY_BRANCHES):
            score += 1
        stack.extend(ast.iter_child_nodes(child))
    return score


def _python_nesting(body: list[ast.stmt], depth: int) -> int:
    deepest = depth
    for statement in body:
        if isinstance(statement, _NESTING):
            inner = depth + 1
            for branch in _python_branches(statement):
                deepest = max(deepest, _python_nesting(branch, inner))
            deepest = max(deepest, inner)
        elif isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            deepest = max(deepest, _python_nesting(statement.body, depth))
    return deepest


def _python_branches(statement: ast.stmt) -> list[list[ast.stmt]]:
    if isinstance(statement, ast.If):
        orelse = statement.orelse
        if len(orelse) == 1 and isinstance(orelse[0], ast.If):  # elif: same depth
            return [statement.body, *_python_branches(orelse[0])]
        return [statement.body, orelse]
    if isinstance(statement, ast.Try):
        return [statement.body, *(h.body for h in statement.handlers), statement.orelse,
                statement.finalbody]  # fmt: skip
    if isinstance(statement, ast.Match):
        return [case.body for case in statement.cases]
    return [statement.body, getattr(statement, "orelse", [])]


def _python_code_lines(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[int]:
    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # the docstring
    lines = {node.lineno}
    for statement in body:
        lines.update(range(statement.lineno, (statement.end_lineno or statement.lineno) + 1))
    return lines


# --- private definitions ----------------------------------------------------------

_JS_PRIVATE = (
    r"^(?:async\s+)?function\s*(?:\*\s*)?(\w+)",
    r"^(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?(?:function\b|\([^()]*\)[^=]*=>|\w+\s*=>)",
    r"^class\s+(\w+)",
)
_MODIFIER_PRIVATE = (r"^(?:private|fileprivate)\s+(?:[\w<>\[\],.?]+\s+)*?(\w+)\s*[(<]",)
_PRIVATE_PATTERNS: dict[tuple[str, ...], tuple[str, ...]] = {
    _JS: _JS_PRIVATE,
    (".go",): (r"^func\s+([a-z_]\w*)\s*[\[(]", r"^type\s+([a-z_]\w*)\s+(?:struct|interface)\b"),
    (".java", ".kt", ".kts", ".cs", ".scala", ".swift", ".php"): _MODIFIER_PRIVATE,
    (".dart",): (r"^\s*(?:[\w<>?]+\s+)+(_\w+)\s*\(",),
    (".rs",): (r"^(?:async\s+|const\s+|unsafe\s+)*fn\s+(\w+)", r"^(?:struct|enum)\s+(\w+)"),
    (".c", ".cc", ".cpp", ".cxx"): (r"^static\s+(?:[\w*]+\s+)+\**(\w+)\s*\(",),
}
_MODIFIERS = re.compile(r"\s*(?:[\w@]+\s+)*")
_PRIVATE_WORD = re.compile(r"(?<!\S)(?:private|fileprivate)\s")
_ALWAYS_USED = re.compile(r"^(main|init|constructor|new|[Tt]est\w*|_?_\w+__)$")


def private_definitions(path: str, text: str) -> list[tuple[str, int]]:
    """(name, line) of functions and classes no other project could call: unexported Go
    names, non-exported JavaScript, `private` members, non-`pub` Rust items, `static` C
    functions and Ruby methods under `private`. Definitions with an annotation or
    attribute are left out, because frameworks call those by name."""
    lower = path.lower()
    lines = mask(path, text)
    if lower.endswith(".rb"):
        return _ruby_private(lines)
    patterns = next(
        (p for suffixes, p in _PRIVATE_PATTERNS.items() if lower.endswith(suffixes)), ()
    )
    found = []
    for number, line in enumerate(lines, start=1):
        if patterns is _MODIFIER_PRIVATE:
            line = _from_private(line)
        for pattern in patterns:
            match = re.match(pattern, line)
            if match and not _ALWAYS_USED.match(match.group(1)) and not _annotated(lines, number):
                found.append((match.group(1), number))
                break
    return found


def _from_private(line: str) -> str:
    """The line from the first `private` that can be the one of a definition: among the words it
    starts with, the first after the last that holds an `@`. "" if there is none."""
    words = _MODIFIERS.match(line).end()
    word = _PRIVATE_WORD.search(line, line.rfind("@", 0, words) + 1, words)
    return line[word.start() :] if word else ""


def _annotated(lines: list[str], number: int) -> bool:
    for previous in range(number - 2, -1, -1):
        text = lines[previous].strip()
        if text:
            return text.startswith(("@", "[", "#["))
    return False


def _ruby_private(lines: list[str]) -> list[tuple[str, int]]:
    found, private_indent = [], None
    for number, line in enumerate(lines, start=1):
        indent = len(line) - len(line.lstrip())
        if private_indent is not None and line.strip() and indent < private_indent:
            private_indent = None  # the class ended
        if re.match(r"^\s*private\s*$", line):
            private_indent = indent
            continue
        # Names without ? or !, so a whole-word search finds the calls.
        inline = re.match(r"^\s*private\s+def\s+(?:self\.)?(\w+)", line)
        method = re.match(r"^\s*def\s+(\w+)", line)
        if inline:
            found.append((inline.group(1), number))
        elif method and private_indent is not None and indent == private_indent:
            found.append((method.group(1), number))
    return found
