"""Check registry. Every check is deterministic code: it costs no model tokens."""

from __future__ import annotations

from collections.abc import Callable

from harness.checks import files, quality, secrets
from harness.config import Config
from harness.findings import Finding
from harness.git import FileChange

ChangeCheck = Callable[[list[FileChange], Config], list[Finding]]

CHANGE_CHECKS: dict[str, ChangeCheck] = {
    "secrets": secrets.check,
    "forbidden-files": files.check_forbidden,
    "change-size": quality.change_size,
    "test-weakening": quality.test_weakening,
    "todo-without-ticket": quality.todo_without_ticket,
    "debug-statements": quality.debug_statements,
}


def run_all(changes: list[FileChange], config: Config) -> tuple[list[Finding], int]:
    findings: list[Finding] = []
    ran = 0
    for name, check in CHANGE_CHECKS.items():
        if config.severity(name) == "off":
            continue
        ran += 1
        findings.extend(check(changes, config))
    if config.severity("agents-md-size") != "off":
        ran += 1
        findings.extend(quality.agents_md_size(config))
    findings = [f for f in findings if f.severity != "off"]
    findings.sort(key=lambda f: (f.severity != "block", f.path, f.line))
    return findings, ran
