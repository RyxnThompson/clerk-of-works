"""Findings and their compact rendering.

Output is deliberately terse to keep model token use low, but every
finding keeps what is needed to act: file, line, rule, reason and fix.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # "block" or "warn"
    message: str
    path: str = ""
    line: int = 0
    fix: str = ""

    def render(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        prefix = f"{where} " if where else ""
        fix = f" | fix: {self.fix}" if self.fix else ""
        return f"{prefix}[{self.severity}] {self.rule}: {self.message}{fix}"


def render_text(findings: list[Finding], checks_run: int) -> str:
    if not findings:
        return f"harness: {checks_run} checks passed"
    blocks = sum(1 for f in findings if f.severity == "block")
    warns = len(findings) - blocks
    lines = [f.render() for f in findings]
    lines.append(f"harness: {blocks} blocking, {warns} warnings")
    return "\n".join(lines)


def render_json(findings: list[Finding], checks_run: int) -> str:
    return json.dumps(
        {"checks_run": checks_run, "findings": [asdict(f) for f in findings]},
        indent=2,
    )


def has_blocking(findings: list[Finding]) -> bool:
    return any(f.severity == "block" for f in findings)
