"""Security analysis: run Semgrep on changed code and report findings like any check.

The research design calls for static analysis for injection, broken access
control and similar flaws. Rather than write a scanner, the clerk runs
Semgrep, which is widely used, has OWASP rule sets and runs locally, and turns
its results into clerk findings:

- only the flaws the change caused, so existing issues never block new work (``--all``
  audits everything): one with a new line in it, or a line taken out of it, or that a scan
  of the old version of the file does not find (see ``_Before``);
- a changed file that could hold code and was not read is named (see ``unread``);
- Semgrep errors (ERROR, CRITICAL or HIGH) are ``block`` by default, the rest
  ``warn``. The rule is ``security-issue`` in ``[checks]``;
- telemetry is off (``--metrics=off``);
- if Semgrep is not installed, cannot start, times out, exits with an error or
  prints something that is not a report, a warning says so, beside any findings
  it did return. Only a scan that finished can come back clean;
- where a scan is ``required`` (`clerk scan` in CI), that warning is a ``block``,
  which no setting turns down.

Rule sets come from ``[security] semgrep_configs``. Registry sets such as
``p/owasp-top-ten`` need access to semgrep.dev; locked-down teams can point it at
rule files in the repository instead.
"""

from __future__ import annotations

import functools
import json
import shutil
import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from clerk_of_works import formats, git, unread
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding, mask
from clerk_of_works.git import FileChange, Hunk

HIGH = {"ERROR", "CRITICAL", "HIGH"}
NO_REASON = "no reason given"
LOCAL_RULES = (
    "if this network blocks semgrep.dev, keep rule files in the repository and list them in "
    "[security] semgrep_configs (with --base, the base branch's config is used)"
)
Runner = Callable[..., subprocess.CompletedProcess]


def _warning(message: str, fix: str) -> Finding:
    return Finding("security-scan", "warn", message, fix=fix)


def _did_not_run(required: bool, message: str, fix: str, fix_in_ci: str) -> Finding:
    """A scan that did not run or finish: a warning, or a block where one is required."""
    if not required:
        return _warning(message, fix)
    why = "This fails the job: in CI, a security scan has to run and finish"
    return Finding("security-scan", "block", f"{message}. {why}", fix=fix_in_ci)


def command(config: Config, targets: list[str], elsewhere: bool = False) -> list[str]:
    """The scan of ``targets``. Run ``elsewhere``, it names the repository's rule files in full."""
    settings = config.section("security")
    cmd = ["semgrep", "scan", "--json", "--quiet", "--metrics=off", "--disable-version-check"]
    for rules in settings["semgrep_configs"]:
        if elsewhere and (config.root / rules).exists():
            rules = str((config.root / rules).resolve())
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


def _errors(report: dict) -> list:
    errors = report.get("errors") or []
    return errors if isinstance(errors, list) else [errors]


def _said(error: object) -> str:
    message = error.get("message") if isinstance(error, dict) else None
    return _one_line(str(message or error)) or NO_REASON


def _could_not_fully_run(reason: str) -> Finding:
    return _warning(
        f"security analysis could not fully run: {reason}",
        "check network access to semgrep.dev, or use local rule files",
    )


def _problem(proc: subprocess.CompletedProcess, report: dict, required: bool) -> Finding | None:
    """The finding for a scan that did not run or did not finish."""
    error = next(map(_said, _errors(report)), "")
    has_results = _has_results(report)
    if proc.returncode == 0 and has_results:
        return None
    if last := proc.stderr.strip().splitlines()[-1:]:
        error = error or _one_line(last[0])
    if not proc.stdout.strip():
        error = error or "no output"
    error = error or (NO_REASON if has_results else "its output was not a report")
    return _did_not_run(
        required,
        "security analysis failed: it did not run or did not finish "
        f"(Semgrep exit code {proc.returncode}): {error}",
        "run semgrep directly to see why; if it cannot reach semgrep.dev, use local rule files",
        f"run semgrep directly in the job to see why; {LOCAL_RULES}",
    )


def _number(place: object, key: str = "line") -> int:
    value = place.get(key) if isinstance(place, dict) else None
    return value if isinstance(value, int) else 0


def _lines(result: dict) -> tuple[int, int]:
    """The first and the last line; with no end in the report, it is one line long."""
    first = _number(result.get("start"))
    return first, max(first, _number(result.get("end")))


def _path(result: dict) -> str:
    path = result.get("path")
    return Path(path).as_posix() if path and isinstance(path, str) else ""


def _has_results(report: dict) -> bool:
    results = report.get("results")
    return isinstance(results, list) and all(isinstance(r, dict) for r in results)


def _results(report: dict) -> list[dict]:
    return report["results"] if _has_results(report) else []


def _extra(result: dict) -> dict:
    extra = result.get("extra")
    return extra if isinstance(extra, dict) else {}


class _Before:
    """The old versions of the changed files, in ``folder``, to tell whose a flaw is."""

    def __init__(self, config: Config, changes: list[FileChange], folder: Path) -> None:
        self.root = config.root
        self.folder = folder
        self._added = {c.path: {n for n, _ in c.added} for c in changes}
        self._changes = {c.path: c for c in changes}
        self._hunks: dict[str, list[Hunk] | None] = {}

    def knows(self, path: str) -> bool:
        return path in self._changes

    def old_path(self, path: str) -> str:
        return self._changes[path].old_path or path

    def _write(self, change: FileChange) -> Path | None:
        """The old version, under its old name and mode; None if this system cannot hold it."""
        old = self.folder / self.old_path(change.path)
        if not old.resolve().is_relative_to(self.folder.resolve()):
            return None
        data = git.read_blob(self.root, change.entry.old_id)
        if b"\r\n" not in data and b"\r\n" in (self.root / change.path).read_bytes():
            # Git writes Windows line ends here, and a rule can take one into its message.
            data = data.replace(b"\n", b"\r\n")
        try:
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_bytes(data)
            old.chmod(0o755 if change.entry.old_mode == "100755" else 0o644)
        except OSError:
            return None
        return old

    def hunks(self, path: str) -> list[Hunk] | None:
        """Where the file differs from its old version, or None if there is none to compare."""
        if path not in self._hunks:
            change, found = self._changes[path], None
            entry = change.entry
            old = self._write(change) if entry and not (entry.added or entry.was_link) else None
            if old and entry.old_id == entry.new_id:
                found = []
            elif old:
                found = git.hunks(self.root, old, self.root / path)
            self._hunks[path] = found
        return self._hunks[path]

    def changed(self, path: str, first: int, last: int, beside: int = 0) -> bool:
        """True when a line from ``first`` to ``last`` is new, or one was taken out between
        them; with ``beside`` 1, right before or after them too. All of a new file is new."""
        if any(first <= n <= last for n in self._added[path]):
            return True
        if self._changes[path].entry is None:  # made by hand: its added lines are all there is
            return False
        hunks = self.hunks(path)
        if hunks is None:
            return True
        return any(
            (new <= last and first < new + count)
            if count
            else (first - beside <= new < last + beside)
            for _, _, new, count in hunks
        )

    def compared(self, path: str) -> bool:
        return self._changes[path].entry is not None

    def old_line(self, path: str, line: int) -> int:
        """Where an unchanged line was."""
        gone = [(o - c) for _, o, new, c in self.hunks(path) or [] if new + max(c, 1) <= line]
        return line + sum(gone)


def _place(result: dict, path: str, first: int, last: int) -> tuple:
    """What makes two findings the same one. The rule goes by the last part of its id: the
    rest is the way to its file, which differs between the two scans."""
    rule = str(result.get("check_id", "")).rsplit(".", 1)[-1]
    message = str(_extra(result).get("message", ""))
    columns = [_number(result.get(side), "col") for side in ("start", "end")]
    return (rule, message, path, first, last, *columns)


def _caused(
    results: list[dict], before: _Before, old_scan: Callable[[list[str]], tuple[dict, list]]
) -> tuple[list[dict], list[Finding]]:
    """The results that are the change's own, and what stopped the comparison.
    The old versions are scanned once, for only the files with a result still to settle."""
    # A path that is not in the change is kept: dropping it would hide what it says.
    owns = [not before.knows(_path(r)) or before.changed(_path(r), *_lines(r)) for r in results]
    settle = [
        r for r, own in zip(results, owns, strict=True) if not own and before.compared(_path(r))
    ]
    caused = [r for r, own in zip(results, owns, strict=True) if own]
    if not settle:
        return caused, []
    report, stopped = old_scan(sorted({before.old_path(_path(r)) for r in settle}))
    if stopped:
        where = ", ".join(dict.fromkeys(f"{_path(r)}:{_lines(r)[0]}" for r in settle))
        also = f"the scan of the old files, which tells whether these flaws are new: {where[:300]}"
        return caused, [replace(f, message=f"{f.message}. This was {also}") for f in stopped]
    old = Counter(_place(r, _path(r), *_lines(r)) for r in _results(report))
    for result in settle:
        path = _path(result)
        lines = (before.old_line(path, n) for n in _lines(result))
        place = _place(result, before.old_path(path), *lines)
        if old[place]:
            old[place] -= 1
        else:
            caused.append(result)
    return sorted(caused, key=lambda r: (_path(r), _lines(r))), []


def _findings(results: list[dict], config: Config) -> list[Finding]:
    findings = []
    for result in results:
        extra = _extra(result)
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
                _path(result),
                _lines(result)[0],
                "fix the flaw the rule describes; if it is a false alarm, add "
                "`# nosemgrep` with a reason",
            )
        )
    return findings


def _spans(error: dict) -> list[tuple[int, int]]:
    """The lines an error says were not read, each from first to last."""
    kind = error.get("type")
    listed = kind[1] if isinstance(kind, list) and len(kind) > 1 else None
    spans = error.get("spans") or listed
    spans = [s for s in spans if isinstance(s, dict)] if isinstance(spans, list) else []
    return [lines for s in spans if (lines := _lines(s))[0]]


def _gave_up(change: FileChange, errors: list[dict], before: _Before, code: bool) -> Finding:
    """The finding for a file that the scanner could not read to the end. Its lines are a
    span: a flaw anywhere in it is lost, not only on the line that could not be parsed."""
    spans = [_spans(e) for e in errors]
    edited = [s[0] for some in spans for s in some if before.changed(change.path, *s, beside=1)]
    why = f"the scanner gave up on it: {_said(errors[0])}"
    if code and (edited or not all(spans)):
        cure = "rewrite those lines in a way the scanner can parse"
        if not all(spans):
            cure = "run the scan again, or split or simplify the file"
        return unread.finding(change, why, cure, min(edited, default=0))
    first = min((s[0] for some in spans for s in some), default=0)
    return unread.finding(change, why, line=first)


def _not_read(
    changes: list[FileChange],
    data: dict[str, bytes | None],
    report: dict,
    before: _Before,
    versions: list[str],
) -> list[Finding]:
    """What the scanner says it could not read, by file. An error that names no changed file
    is a finding of its own, in the words for a scan that could not fully run. It is accepted
    for these ``versions``, the object ids of every changed file."""
    failed: dict[str, list[dict]] = {}
    other = []
    for error in _errors(report):
        path = _path(error) if isinstance(error, dict) else ""
        if before.knows(path):
            failed.setdefault(path, []).append(error)
        else:
            other.append(_said(error))
    listed = report.get("paths")
    listed = listed.get("scanned") if isinstance(listed, dict) else None
    scanned = {str(p).removeprefix("./") for p in listed} if isinstance(listed, list) else None
    findings = []
    for change in changes:
        text = data[change.path]
        code = text is not None and unread.holds_code(change.path, text)
        if change.path in failed:
            findings.append(_gave_up(change, failed[change.path], before, code))
        elif code and scanned is not None and change.path not in scanned:
            why = "the scanner left it out: no loaded rule is for this kind of file or its path"
            findings.append(unread.finding(change, why))
    for said in dict.fromkeys(other):
        found = _could_not_fully_run(said)
        ident = unread.fingerprint("", "\0".join([found.message, *versions])) if versions else ""
        findings.append(replace(found, fingerprint=ident))
    return findings


def _read(root: Path, change: FileChange) -> bytes | None:
    if not unread.is_file(root, change):
        return None
    try:
        return (root / change.path).read_bytes()
    except OSError:
        return None


def _given(change: FileChange, data: bytes | None) -> bool:
    """Whether the scanner gets this file: an ordinary one that is no picture, and for a
    document only one with new lines. ``added`` is empty where git's attributes hide them."""
    if data is None:
        return False
    if change.added or change.entry is None:
        return bool(change.added)
    if not data or unread.holds_code(change.path, data):
        return bool(data)
    hidden = change.binary and not formats.known(change.path, data)
    return hidden or not (unread.is_document(change.path) or formats.known(change.path, data))


def _run(
    config: Config, targets: list[str], run: Runner, required: bool, folder: Path | None = None
) -> tuple[dict, list[Finding]]:
    """One scan: its report, and the finding if it did not run or finish. In ``folder``, or
    else in the repository."""
    try:
        proc = run(
            command(config, targets, elsewhere=folder is not None),
            cwd=folder or config.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            # A byte that is not UTF-8 breaks the JSON, so it is reported, and shows in a reason.
            errors="backslashreplace",
            timeout=config.section("security")["timeout"],
        )
    except subprocess.TimeoutExpired:
        fix = "raise [security] timeout"
        message = "security analysis timed out"
        return {}, [_did_not_run(required, message, fix, f"{fix}; {LOCAL_RULES}")]
    except OSError as exc:  # found, but not something this system can start
        reason = _one_line(str(exc)) or type(exc).__name__
        return {}, [
            _did_not_run(
                required,
                f"security analysis failed: Semgrep could not be started: {reason}",
                "run `semgrep --version` to see why, then reinstall it, or run CodeQL in CI",
                "run `semgrep --version` in the job to see why, then reinstall it",
            )
        ]
    report = _load(proc.stdout)
    unfinished = _problem(proc, report, required)
    return report, [unfinished] if unfinished else []


def _audit(config: Config, run: Runner, required: bool) -> list[Finding]:
    report, stopped = _run(config, ["."], run, required)
    errors = [] if stopped else _errors(report)[:1]
    said = [_could_not_fully_run(_said(error)) for error in errors]
    return _findings(_results(report), config) + stopped + said


def scan(
    config: Config,
    changes: list[FileChange],
    audit: bool = False,
    run: Runner = subprocess.run,
    required: bool = False,
) -> list[Finding]:
    """Semgrep's findings. ``required`` makes a scan that did not run or finish a block."""
    live = [] if audit else [c for c in changes if not c.deleted]
    data = {c.path: _read(config.root, c) for c in live}
    unreadable = {}
    for change in live:
        if change.entry is None and data[change.path] is None:
            continue  # made by hand, for a file that is not there
        if found := unread.by_nature(config.root, change, data[change.path]):
            unreadable[change.path] = found
    named = list(unreadable.values())
    targets = [c.path for c in live if _given(c, data[c.path])]
    missing = shutil.which("semgrep") is None and run is subprocess.run
    if not audit and not targets and (required or not missing):
        return named
    if missing:
        return [
            *named,
            _did_not_run(
                required,
                "Semgrep is not installed, so no security analysis ran",
                "pip install semgrep (or pipx install semgrep), or run CodeQL in CI",
                "add `pip install semgrep` to the job, before `clerk scan`",
            ),
        ]
    if audit:
        return _audit(config, run, required)
    report, stopped = _run(config, targets, run, required)
    with tempfile.TemporaryDirectory(prefix="clerk-scan-") as folder:
        before = _Before(config, live, Path(folder))
        old_scan = functools.partial(_run, config, run=run, required=required, folder=Path(folder))
        caused, uncompared = _caused(_results(report), before, old_scan)
        versions = sorted(c.entry.new_id for c in changes if c.entry)
        rest = [c for c in live if c.path not in unreadable]
        gave_up = [] if stopped else _not_read(rest, data, report, before, versions)
    return _findings(caused, config) + named + gave_up + stopped + uncompared
