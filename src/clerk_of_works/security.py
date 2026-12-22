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
- if Semgrep is not installed, cannot start, times out, exits with an error or
  prints something that is not a report, a warning says so, beside any findings
  it did return. Only a scan that finished can come back clean.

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
from clerk_of_works.findings import Finding, mask
from clerk_of_works.git import FileChange

HIGH = {"ERROR", "CRITICAL", "HIGH"}
NO_REASON = "no reason given"
Runner = Callable[..., subprocess.CompletedProcess]


def _warning(message: str, fix: str) -> Finding:
    return Finding("security-scan", "warn", message, fix=fix)


def command(config: Config, targets: list[str]) -> list[str]:
    settings = config.section("security")
    cmd = ["semgrep", "scan", "--json", "--quiet", "--metrics=off", "--disable-version-check"]
    for rules in settings["semgrep_configs"]:
        cmd += ["--config", rules]
    return [*cmd, "--", *targets]  # a file named like an option stays a file


def _one_line(text: str) -> str:
    """Another program's text, safe to quote. Masked before it is cut, so that a cut
    through a password cannot hide it from the mask."""
    return " ".join(mask(text).split())[:160]


def _load(output: str) -> dict:
    """The JSON object Semgrep printed, or an empty one if it printed anything else."""
    try:
        report = json.loads(output)
    except (ValueError, RecursionError):
        return {}
    return report if isinstance(report, dict) else {}


def _first_error(report: dict) -> str:
    errors = report.get("errors")
    if not errors:
        return ""
    first = errors[0] if isinstance(errors, list) else errors
    message = first.get("message") if isinstance(first, dict) else None
    return _one_line(str(message or first)) or NO_REASON


def _problem(proc: subprocess.CompletedProcess, report: dict) -> Finding | None:
    """The warning for a scan that did not run, did not finish or reported errors."""
    error = _first_error(report)
    has_results = isinstance(report.get("results"), list)
    if proc.returncode == 0 and has_results:
        if not error:
            return None
        return _warning(
            f"security analysis could not fully run: {error}",
            "check network access to semgrep.dev, or use local rule files",
        )
    if last := proc.stderr.strip().splitlines()[-1:]:
        error = error or _one_line(last[0])
    if not proc.stdout.strip():
        error = error or "no output"
    error = error or (NO_REASON if has_results else "its output was not a report")
    return _warning(
        "security analysis failed: it did not run or did not finish "
        f"(Semgrep exit code {proc.returncode}): {error}",
        "run semgrep directly to see why; if it cannot reach semgrep.dev, use local rule files",
    )


def parse(report: dict, config: Config, added: dict[str, set[int]] | None) -> list[Finding]:
    """Semgrep's results as findings. ``added`` limits them to changed lines."""
    results = report.get("results")
    findings = []
    for result in results if isinstance(results, list) else []:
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
            encoding="utf-8",
            # A byte that is not UTF-8 breaks the JSON, so it is reported, and shows in a reason.
            errors="backslashreplace",
            timeout=config.section("security")["timeout"],
        )
    except subprocess.TimeoutExpired:
        return [_warning("security analysis timed out", "raise [security] timeout")]
    except OSError as exc:  # found, but not something this system can start
        reason = _one_line(str(exc)) or type(exc).__name__
        return [
            _warning(
                f"security analysis failed: Semgrep could not be started: {reason}",
                "run `semgrep --version` to see why, then reinstall it, or run CodeQL in CI",
            )
        ]
    report = _load(proc.stdout)
    problem = _problem(proc, report)
    return parse(report, config, added) + ([problem] if problem else [])
