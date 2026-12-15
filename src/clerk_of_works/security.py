"""Security analysis: run Semgrep on changed code and report findings like any check.

The research design calls for static analysis for injection, broken access
control and similar flaws. Rather than write a scanner, the clerk runs
Semgrep, which is widely used, has OWASP rule sets and runs locally, and turns
its results into clerk findings:

- only on lines the change adds, so existing issues never block new work
  (``--all`` audits everything);
- Semgrep errors (ERROR, CRITICAL or HIGH) are ``block`` by default, the rest
  ``warn``. The rule is ``security-issue`` in ``[checks]``;
- telemetry is off (``--metrics=off``);
- if Semgrep is not installed or cannot run, the result says so as a warning,
  never as a silent pass.

Rule sets come from ``[security] semgrep_configs``. Registry sets such as
``p/owasp-top-ten`` need access to semgrep.dev; locked-down teams can point it at
rule files in the repository instead.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable

from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

HIGH = {"ERROR", "CRITICAL", "HIGH"}
Runner = Callable[..., subprocess.CompletedProcess]


def _warning(message: str, fix: str) -> Finding:
    return Finding("security-scan", "warn", message, fix=fix)


def command(config: Config, targets: list[str]) -> list[str]:
    settings = config.section("security")
    cmd = ["semgrep", "scan", "--json", "--quiet", "--metrics=off", "--disable-version-check"]
    for rules in settings["semgrep_configs"]:
        cmd += ["--config", rules]
    return [*cmd, "--", *targets]  # a file named like an option stays a file


def parse(output: str, config: Config, added: dict[str, set[int]] | None) -> list[Finding]:
    """Semgrep JSON to findings. ``added`` limits results to changed lines."""
    data = json.loads(output or "{}")
    findings = []
    for result in data.get("results", []):
        path = str(result.get("path", "")).removeprefix("./")
        line = int(result.get("start", {}).get("line", 0))
        if added is not None and line not in added.get(path, set()):
            continue
        extra = result.get("extra", {})
        severity = config.severity("security-issue")
        if severity == "block" and str(extra.get("severity", "")).upper() not in HIGH:
            severity = "warn"
        rule = str(result.get("check_id", "semgrep")).rsplit(".", 1)[-1]
        message = " ".join(str(extra.get("message", "")).split())[:200]
        findings.append(
            Finding(
                "security-issue",
                severity,
                f"{rule}: {message}",
                path,
                line,
                "fix the flaw the rule describes; if it is a false alarm, add "
                "`# nosemgrep` with a reason",
            )
        )
    errors = data.get("errors", [])
    if errors and not data.get("results"):
        first = " ".join(str(errors[0].get("message", errors[0])).split())[:160]
        findings.append(
            _warning(
                f"security analysis could not fully run: {first}",
                "check network access to semgrep.dev, or use local rule files",
            )
        )
    return findings


def scan(
    config: Config,
    changes: list[FileChange],
    audit: bool = False,
    run: Runner = subprocess.run,
) -> list[Finding]:
    if shutil.which("semgrep") is None and run is subprocess.run:
        return [
            _warning(
                "Semgrep is not installed, so no security analysis ran",
                "pip install semgrep (or pipx install semgrep), or run CodeQL in CI",
            )
        ]
    root = config.root
    if audit:
        targets, added = ["."], None
    else:
        live = [c for c in changes if not c.deleted and c.added and (root / c.path).is_file()]
        if not live:
            return []
        targets = [c.path for c in live]
        added = {c.path: {n for n, _ in c.added} for c in live}
    try:
        proc = run(
            command(config, targets),
            cwd=root,
            capture_output=True,
            text=True,
            timeout=config.section("security")["timeout"],
        )
    except subprocess.TimeoutExpired:
        return [_warning("security analysis timed out", "raise [security] timeout")]
    try:
        return parse(proc.stdout, config, added)
    except json.JSONDecodeError:
        detail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["no output"]
        return [_warning(f"security analysis failed: {detail[0][:160]}", "run semgrep directly")]
