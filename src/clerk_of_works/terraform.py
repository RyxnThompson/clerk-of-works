"""A small reader for Terraform files, for the checks that understand them.

It finds the blocks the checks need, using brace depth on the masked file
(``code.mask``), so braces in strings, heredocs and comments never count:

- ``module "name" { source = ..., version = ... }``
- providers in ``terraform { required_providers { aws = { source, version } } }``
- ``variable "name"`` and the names set in ``locals { ... }``

Values are read from the raw line, because masking blanks strings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from clerk_of_works.code import mask

_HEADER = re.compile(r'^\s*(module|variable|locals|terraform)\b\s*(?:"([^"]*)")?\s*\{')
_ATTRIBUTE = re.compile(r'(?:^|[{,\s])(\w+)\s*=\s*"([^"]*)"')
_OBJECT_START = re.compile(r"^\s*([A-Za-z_][\w-]*)\s*=\s*\{")
_NAME = re.compile(r"^\s*([A-Za-z_][\w-]*)\s*=")
SUFFIXES = (".tf",)


@dataclass
class Block:
    kind: str  # module, provider, variable or local
    name: str
    line: int
    attributes: dict[str, tuple[int, str]] = field(default_factory=dict)  # name -> (line, value)


def read(text: str) -> list[Block]:
    raw = text.split("\n")
    masked = mask("x.tf", text)
    found: list[Block] = []
    stack: list[tuple[str, Block | None]] = []  # open braces: (kind, block)
    for number, (line, code) in enumerate(zip(raw, masked, strict=False), start=1):
        context = stack[-1][0] if stack else ""
        opened = _opened(context, line, code, number, found)
        # Attributes directly inside a block, not inside a nested object such as tags.
        current = stack[-1][1] if stack else None
        if current is not None and opened is None:
            for name, value in _ATTRIBUTE.findall(line):
                current.attributes.setdefault(name, (number, value))
        for char in code:
            if char == "{":
                stack.append(opened or ("", None))
                opened = None
            elif char == "}" and stack:
                stack.pop()
    return found


def _opened(context: str, line: str, code: str, number: int, found: list[Block]):
    """The block a line opens, if it is one the checks need, as a stack entry."""
    header = _HEADER.match(line) if not context else None
    if header:
        kind, name = header.group(1), header.group(2) or ""
        if kind in ("module", "variable"):
            block = Block(kind, name, number)
            found.append(block)
            return kind, block
        return kind, None
    if context == "terraform" and re.match(r"^\s*required_providers\s*\{", code):
        return "required_providers", None
    if context == "required_providers":
        start = _OBJECT_START.match(line)
        if start:
            block = Block("provider", start.group(1), number)
            found.append(block)
            if "}" in code:  # aws = { source = "hashicorp/aws", version = "~> 5.0" }
                block.attributes.update(
                    {k: (number, v) for k, v in _ATTRIBUTE.findall(line[line.index("{") :])}
                )
            return "provider", block
    if context == "locals" and "=" in code:
        name = _NAME.match(code)
        if name:
            found.append(Block("local", name.group(1), number))
    return None


def address(source: str) -> str:
    """The source without a `//folder` inside the module, the part a registry knows."""
    scheme, sep, rest = source.partition("::")
    body = rest if sep else scheme
    head = body.split("//", 1)[0] if "://" not in body else body
    return f"{scheme}::{head}" if sep else head


def is_registry(source: str) -> bool:
    """A Terraform Registry address: namespace/name/provider for modules, optionally
    after a host; namespace/type for providers. A `//folder` suffix is allowed."""
    pattern = r"([\w.-]+\.[a-z]{2,}/)?[\w-]+/[\w-]+(/[\w-]+)?"
    return bool(re.fullmatch(pattern, address(source)))


def is_local(source: str) -> bool:
    return source.startswith(("./", "../"))
