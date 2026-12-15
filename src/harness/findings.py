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


def render_summary(findings: list[Finding], checks_run: int, top: int = 3) -> str:
    """Grouped view for large audits, so a legacy codebase is not a wall of text."""
    if not findings:
        return render_text(findings, checks_run)
    by_rule: dict[str, list[Finding]] = {}
    for finding in findings:
        by_rule.setdefault(finding.rule, []).append(finding)
    lines = []
    for rule, items in sorted(by_rule.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        files: dict[str, int] = {}
        for item in items:
            files[item.path or "(change)"] = files.get(item.path or "(change)", 0) + 1
        worst = sorted(files.items(), key=lambda kv: -kv[1])[:top]
        where = ", ".join(f"{path} ({n})" for path, n in worst)
        lines.append(f"[{items[0].severity}] {rule}: {len(items)} findings, most in {where}")
    blocks = sum(1 for f in findings if f.severity == "block")
    lines.append(f"harness: {blocks} blocking, {len(findings) - blocks} warnings (summary view)")
    return "\n".join(lines)


def render_json(findings: list[Finding], checks_run: int) -> str:
    return json.dumps(
        {"checks_run": checks_run, "findings": [asdict(f) for f in findings]},
        indent=2,
    )


def has_blocking(findings: list[Finding]) -> bool:
    return any(f.severity == "block" for f in findings)
