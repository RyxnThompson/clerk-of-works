"""Check registry. Every check is deterministic code: it costs no model tokens."""

from __future__ import annotations

from collections.abc import Callable

from clerk_of_works import accept, deps, team
from clerk_of_works.checks import comments, errors, files, imports, quality, secrets, shape, web
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

ChangeCheck = Callable[[list[FileChange], Config], list[Finding]]

CHANGE_CHECKS: dict[str, ChangeCheck] = {
    "secrets": secrets.check,
    "forbidden-files": files.check_forbidden,
    "change-size": quality.change_size,
    "test-weakening": quality.test_weakening,
    "todo-without-ticket": quality.todo_without_ticket,
    "debug-statements": quality.debug_statements,
    "commented-out-code": comments.commented_out_code,
    "untested-change": quality.untested_change,
    "swallowed-error": errors.swallowed_errors,
    "invented-import": imports.invented_imports,
    "complexity": shape.complexity,
    "long-function": shape.long_function,
    "deep-nesting": shape.deep_nesting,
    "many-parameters": shape.many_parameters,
    "duplication": shape.duplication,
    "unused-code": shape.unused_code,
    "decision-log": team.decision_log_edits,
    "dependency-unpinned": deps.unpinned,
    "dependency-source": deps.sources,
    "lockfile-drift": deps.lockfile_drift,
    "a11y-img-alt": web.img_alt,
    "a11y-html-lang": web.html_lang,
    "a11y-positive-tabindex": web.positive_tabindex,
    "tracking-consent": web.tracking_consent,
    "insecure-http": web.insecure_http,
}


# Checks that only make sense for a change, not for an audit of existing code.
DIFF_ONLY = frozenset(
    {"change-size", "test-weakening", "untested-change", "decision-log", "lockfile-drift"}
)


# Checks that need the whole branch: a function added in one commit is often used
# in the next, so judging each commit alone would fight "small and often".
BRANCH_ONLY = frozenset({"unused-code"})


def run_all(
    changes: list[FileChange],
    config: Config,
    audit: bool = False,
    branch: bool = False,
    verbose: bool = False,
) -> tuple[list[Finding], int] | tuple[list[Finding], int, list[str], list[str]]:
    """Run every enabled check.

    With ``verbose=True``, returns a 4-tuple adding the names of checks
    that ran and checks that were skipped.
    """
    findings: list[Finding] = []
    ran = 0
    ran_names: list[str] = []
    skipped_names: list[str] = []
    for name, check in CHANGE_CHECKS.items():
        if config.severity(name) == "off":
            skipped_names.append(name)
            continue
        if audit and name in DIFF_ONLY:
            skipped_names.append(name)
            continue
        if name in BRANCH_ONLY and not branch:
            skipped_names.append(name)
            continue
        ran += 1
        ran_names.append(name)
        findings.extend(check(changes, config))
    if config.severity("agents-md-size") != "off":
        ran += 1
        ran_names.append("agents-md-size")
        findings.extend(quality.agents_md_size(config))
    else:
        skipped_names.append("agents-md-size")
    findings = accept.label([f for f in findings if f.severity != "off"], changes)
    findings.sort(key=lambda f: (f.severity != "block", f.path, f.line))
    if verbose:
        return findings, ran, ran_names, skipped_names
    return findings, ran
