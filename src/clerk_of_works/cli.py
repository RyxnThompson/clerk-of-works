"""Command-line entry point: `clerk <command>`."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from clerk_of_works import (
    __version__,
    accept,
    adapters,
    caught,
    checks,
    ci_step,
    coverage,
    deps,
    gate,
    git,
    guards,
    hooks,
    mutation,
    people,
    rules,
    security,
    setup,
    tasks,
    team,
    trailers,
    update,
)
from clerk_of_works.checks import files, provenance, secrets
from clerk_of_works.config import Config, available_packs, find_root, load, merged
from clerk_of_works.findings import (
    ACCEPTED,
    NOT_CHECKED,
    NOTICE,
    AllowMarker,
    Finding,
    fails,
    has_blocking,
    render_codequality,
    render_json,
    render_junit,
    render_markers,
    render_sarif,
    render_summary,
    render_text,
    shown,
)

AGENTS = ("claude", "kiro", "copilot")
AGENT_NAMES = adapters.AGENT_NAMES
UNVERIFIED = {"kiro", "copilot"}
SUMMARY_THRESHOLD = 25


@dataclass
class CheckReport:
    ran: int
    fail_on: str
    mode: str
    config: Config  # the one the findings were judged by: it says which are red lines
    verbose_plan: tuple[list[str], dict[str, str]] | None = None
    files_checked: int = 0
    lines_checked: int = 0
    markers: tuple[AllowMarker, ...] = ()  # information, not findings: no exit code
    skipped_note: str = ""  # commits unchecked-commit did not report: information too

    @property
    def marker_note(self) -> str:
        return render_markers(list(self.markers), "present" if self.mode == "all" else "added")


def _add_task_parser(sub: argparse._SubParsersAction) -> None:
    task = sub.add_parser("task", help="save progress so the next session can pick up")
    task_sub = task.add_subparsers(dest="task_command", required=True, metavar="action")
    start = task_sub.add_parser("start", help="start a task")
    start.add_argument("task_id")
    start.add_argument("title")
    start.add_argument(
        "--worktree", action="store_true", help="own branch, folder and slot (team mode)"
    )
    start.add_argument("--from", dest="base", default="HEAD", help="branch to start from")
    start.add_argument("--force", action="store_true", help="ignore the active agent limit")
    start.add_argument(
        "--scope", action="append", default=[], help="paths the agent may change (glob, repeatable)"
    )
    scope_cmd = task_sub.add_parser("scope", help="(people only) change a task's allowed paths")
    scope_cmd.add_argument("task_id")
    scope_cmd.add_argument("paths", nargs="*", help="globs; none removes the fence")
    finish = task_sub.add_parser(
        "finish",
        help="finish a task (remove worktree if any, clear scope)",
    )
    finish.add_argument("task_id")
    finish.add_argument("--force", action="store_true", help="even with uncommitted work")
    note = task_sub.add_parser("log", help="add a progress note")
    note.add_argument("task_id")
    note.add_argument("note")
    task_sub.add_parser("status", help="list tasks")
    task_summary = task_sub.add_parser("summary", help="markdown summary for CI or review")
    task_summary.add_argument("task_id", nargs="?", default="", help="task id (optional)")
    task_summary.add_argument("--base", help="base branch (default: [team] base)")
    feature = task_sub.add_parser("feature", help="track features: add, done, undo, list")
    feature.add_argument("task_id")
    feature.add_argument("action", choices=("add", "done", "undo", "list"))
    feature.add_argument("value", nargs="?", help="description (add) or number (done, undo)")


def _add_team_parser(sub: argparse._SubParsersAction) -> None:
    team_cmd = sub.add_parser("team", help="see what the whole team is doing")
    team_sub = team_cmd.add_subparsers(dest="team_command", required=True, metavar="action")
    team_status = team_sub.add_parser("status", help="show active branches and conflicts")
    team_status.add_argument("--fetch", action="store_true", help="fetch from remote first")
    team_status.add_argument(
        "--json", action="store_true", dest="as_json", help="machine-readable output"
    )
    team_gate = team_sub.add_parser(
        "merge-gate",
        help="merge all active branches and run tests (opt-in, runs other people's code)",
    )
    team_gate.add_argument(
        "--pair", nargs=2, metavar=("A", "B"), help="test a specific pair of branches"
    )
    over = sub.add_parser("overlap", help="warn if other branches change the same files")
    over.add_argument("--base", help="base branch (default: [team] base, usually main)")
    merge = sub.add_parser("merge-check", help="test this branch merged onto the latest main")
    merge.add_argument("--base", help="base branch (default: [team] base, usually main)")
    decide = sub.add_parser("decide", help="add a line to the team decisions log")
    decide.add_argument("text", help="what was decided and why, in one sentence")
    decide.add_argument("--task", default="", help="task id the decision belongs to")


def _add_analysis_parsers(sub: argparse._SubParsersAction) -> None:
    cov = sub.add_parser("coverage", help="how much of the changed code the tests run")
    cov.add_argument("--report", help="coverage report (Cobertura, JaCoCo or LCOV)")
    cov_scope = cov.add_mutually_exclusive_group()
    cov_scope.add_argument("--base", help="compare with this branch (default: [team] base)")
    cov_scope.add_argument("--worktree", action="store_true", help="uncommitted changes only")
    cau = sub.add_parser("caught", help="count what the clerk caught before CI, by layer and rule")
    cau.add_argument(
        "--since", metavar="REF", default="", help="only lines logged since this branch left REF"
    )
    mut = sub.add_parser("mutate", help="would the tests notice if changed code were wrong?")
    mut.add_argument("--base", help="compare with this branch (default: [team] base)")
    mut.add_argument("--max", type=int, help="most mutants to try (default 10)")
    dep = sub.add_parser("deps", help="check new dependencies exist and are not brand new")
    dep.add_argument("--base", help="compare with this branch (default: [team] base)")
    dep.add_argument("--worktree", action="store_true", help="uncommitted changes only")
    sec = sub.add_parser("scan", help="security analysis of changed code (runs Semgrep)")
    sec_scope = sec.add_mutually_exclusive_group()
    sec_scope.add_argument("--base", help="compare with this branch (default: [team] base)")
    sec_scope.add_argument("--worktree", action="store_true", help="uncommitted changes only")
    sec_scope.add_argument("--all", action="store_true", help="audit the whole repository")


def _add_judge_parser(sub: argparse._SubParsersAction) -> None:
    jud = sub.add_parser("judge", help="does a build pass the approved copy of its tests?")
    jud.add_argument("--approved", required=True, metavar="COMMIT", help="holds the approved tests")
    jud.add_argument("--tests", required=True, metavar="FILE", help="the approved test file")
    jud.add_argument("--build", default="HEAD", metavar="COMMIT", help="default: HEAD")
    jud.add_argument(
        "--base", default="origin/main", metavar="REF", help="must hold --approved (%(default)s)"
    )
    jud.add_argument("--limit", type=int, default=900, help="seconds (default %(default)s)")
    jud.add_argument(
        "--allow-sudo", action="store_true", help="isolate with administrator rights if need be"
    )


def _add_init_parser(sub: argparse._SubParsersAction) -> None:
    init = sub.add_parser("init", help="set up the clerk in this project (start here)")
    init.add_argument(
        "--agents", help="any of claude, kiro, copilot, comma-separated (default: detect)"
    )
    init.add_argument(
        "--ci",
        choices=("github", "gitlab", "azure"),
        help="also add a pipeline: GitHub Actions, GitLab CI or Azure Pipelines",
    )
    init.add_argument(
        "--dry-run", action="store_true", help="show what would change, change nothing"
    )
    init.add_argument("--init-git", action="store_true", help="create a git repository if needed")
    init.add_argument(
        "--pack", action="append", default=[], help="add a standards pack, e.g. uk-public-sector"
    )


def _add_setup_parsers(sub: argparse._SubParsersAction) -> None:
    explain = sub.add_parser("explain", help="explain a rule: what, why and how to fix")
    explain.add_argument("rule", nargs="?", help="rule name, e.g. secrets")

    sub.add_parser("doctor", help="show what is set up and what is missing")
    sub.add_parser("uninstall", help="remove the clerk hooks and generated files")


def _add_check_parser(sub: argparse._SubParsersAction) -> None:
    check = sub.add_parser("check", help="check your changes")
    scope = check.add_mutually_exclusive_group()
    scope.add_argument("--staged", action="store_true", help="staged changes (default)")
    scope.add_argument("--worktree", action="store_true", help="everything not yet committed")
    scope.add_argument("--base", metavar="REF", help="changes since REF, e.g. origin/main")
    scope.add_argument("--all", action="store_true", help="audit every file in the repository")
    check.add_argument(
        "--format", choices=("text", "json", "sarif", "codequality", "junit"), default="text"
    )
    check.add_argument(
        "--strict",
        action="store_true",
        help="warnings fail too (same as [checks] fail_on = 'warn')",
    )
    check.add_argument("--full", action="store_true", help="list every finding, even in big audits")
    check.add_argument(
        "--verbose", action="store_true", help="show which checks ran and which were skipped"
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clerk",
        description="Guardrails for AI-assisted coding. Start with `clerk init`.",
    )
    parser.add_argument("--version", action="version", version=f"clerk {__version__}")
    parser.add_argument("-C", dest="root", default=".", help="project folder (default: here)")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    _add_init_parser(sub)
    _add_check_parser(sub)
    _add_setup_parsers(sub)
    _add_task_parser(sub)
    _add_team_parser(sub)
    _add_analysis_parsers(sub)
    _add_judge_parser(sub)

    sub.add_parser("pre-push", help="(used by the git hook) checks before a push")
    trailer = sub.add_parser("trailers", help="(used by the git hook) label AI-assisted commits")
    trailer.add_argument("message_file")
    trailer.add_argument("source", nargs="?", default="")

    accept_cmd = sub.add_parser(
        "accept", help="(people only) let the next commit past one wrong finding, on record"
    )
    accept_cmd.add_argument("id", nargs="?", help="the finding's id; leave out to list")
    accept_cmd.add_argument("--reason", help="why the finding is wrong; goes in the commit")
    approve = sub.add_parser("approve", help="(people only) let agents edit a shared-core file")
    approve.add_argument("path", nargs="?", help="file or glob; leave out to list approvals")
    approve.add_argument("--revoke", action="store_true", help="remove the approval")

    hook = sub.add_parser("hook", help="(used by agent hooks) handle an event from stdin")
    hook.add_argument("event", choices=sorted(hooks.HANDLERS))
    hook.add_argument("--agent", choices=(*AGENTS, "generic"), default="generic")
    return parser


def parsed(argv: list[str]) -> argparse.Namespace | None:
    """``argv`` as ``main`` would read it, or None where it would only print help or a
    usage error. Prints nothing."""
    quiet = io.StringIO()
    with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        try:
            return _parser().parse_args(argv)
        except SystemExit:
            return None


def _mode(args: argparse.Namespace) -> str:
    if args.all:
        return "all"
    if args.worktree:
        return "worktree"
    if args.base:
        return "base"
    return "staged"


_CI_VARIABLES = caught.CI_VARIABLES


def _in_ci() -> bool:
    return caught.in_ci()


def _fail_on(config, strict: bool, mode: str) -> str:
    """Warnings fail with --strict, with fail_on = "warn", or on a branch in CI with
    ci_fail_on = "warn"."""
    checks_config = config.section("checks")
    in_ci = mode == "base" and _in_ci()
    warn = strict or checks_config["fail_on"] == "warn"
    return "warn" if warn or (in_ci and checks_config["ci_fail_on"] == "warn") else "block"


def _change_counts(changes: list[git.FileChange]) -> tuple[int, int]:
    return len(changes), sum(len(c.added) for c in changes)


def _commits_ahead(root: Path, base: str) -> int:
    """How many commits the current branch has ahead of *base*, or 0 on error."""
    count = git.run(root, "rev-list", "--count", f"{base}..HEAD", check=False).strip()
    return int(count) if count.isdigit() else 0


def _empty_worktree(args: argparse.Namespace, config: Config) -> int:
    base = team.resolve_base(config.root, None, config)
    ahead = _commits_ahead(config.root, base)
    commits = f"nothing uncommitted, but {ahead} commit{'s' if ahead != 1 else ''} ahead of {base}"
    note = "clerk: nothing to check in the worktree."
    if ahead:
        note = f"clerk: {commits}. Try `clerk check --base {base}` to check the branch."
    if args.format == "text":
        print(note)
    elif args.format == "json":
        doc = {
            "checks_run": 0,
            "files_checked": 0,
            "lines_checked": 0,
            "commits_ahead": ahead,
            "hint": commits if ahead else "nothing to check in the worktree",
            "findings": [],
        }
        print(json.dumps(doc, indent=2))
    else:  # a report file must be valid with nothing in it
        report = CheckReport(0, _fail_on(config, args.strict, "worktree"), "worktree", config)
        _print_findings(args, [], report)
        print(note, file=sys.stderr)
    return 0


def _policy(root: Path, base: str | None) -> Config:
    """The config a branch is judged by: its base's when checking against a base, so a
    branch cannot relax the rules for itself; otherwise the working tree's."""
    return load(root, ref=base) if base else load(root)


def _load(root: Path, ref: str | None = None) -> Config:
    """``load`` for a command that reports no config findings: what could not be used in
    the config goes to stderr, so a result reached on the defaults never looks complete."""
    config = load(root, ref=ref)
    for problem in config.problems:
        print(f"clerk: {shown(problem.message)}", file=sys.stderr)
    return config


def _branch_policy(root: Path, base: str | None) -> Config:
    """For commands that diff against ``team.resolve_base``: read the config from that
    same ref, so `--base main` uses origin/main's config where only that exists. With no
    --base (--all, --worktree, or the default base), the working config."""
    if not base:
        return _load(root)
    return _load(root, ref=team.resolve_base(root, base, load(root)))


def _say_warnings(config: Config, kept: Config) -> None:
    """The config's warnings, on stderr, but for those ``kept`` reports as findings."""
    reported = {p.message for p in kept.problems}
    for warning in config.warnings:
        if warning not in reported:
            print(f"clerk: {shown(warning)}", file=sys.stderr)


def _check(args: argparse.Namespace, root: Path) -> int:
    mode = _mode(args)
    config = _policy(root, args.base if mode == "base" else None)
    # The config whose problems are reported: on a branch, the one a merge would leave.
    kept = merged(config)
    _say_warnings(config, kept)
    changes = git.collect(config.root, mode, args.base)
    fail_on = _fail_on(config, args.strict, mode)
    files_checked, lines_checked = _change_counts(changes)
    idle = not changes and not kept.problems
    if mode == "staged" and idle and args.format == "text":
        print("clerk: nothing staged. Try `clerk check --worktree` for uncommitted work.")
        return 0
    if mode == "worktree" and idle:
        return _empty_worktree(args, config)
    is_audit = mode == "all"
    is_branch = mode == "base"
    findings, ran = checks.run_all(changes, config, audit=is_audit, branch=is_branch)
    by = accept.accepted_by(config, mode, args.base, ci=_in_ci())
    accepted = {ident: rule for ident, (rule, _) in by.items()}
    # An accepted finding stays in the report, in every format, with what accepted it.
    findings, _ = accept.apply(findings, accepted, config, by)
    findings = checks.with_config(findings, kept)
    if mode == "staged":  # what the commit hook runs; one only listed was not caught
        stopped = [f for f in findings if f.severity not in (ACCEPTED, NOTICE)]
        caught.record(config.root, stopped, "commit")
    elif not _in_ci():  # a person or agent checking their own work; accepted ones are skipped
        caught.record_new(config.root, findings, "manual")
    verbose_plan: tuple[list[str], dict[str, str]] | None = None
    if args.verbose:
        verbose_plan = checks.check_plan(config, audit=is_audit, branch=is_branch)
    report = CheckReport(ran, fail_on, mode, config, verbose_plan, files_checked, lines_checked)
    # Collected apart from the findings, so no allow list, trailer or acceptance clears one.
    old = None
    if not is_audit:
        old = git.old_marked(config.root, args.base, changes, secrets.ALLOW_MARKER)
    report.markers = tuple(secrets.added_markers(changes, old))
    if is_branch:
        report.skipped_note = provenance.skipped_note(config)
    _print_findings(args, findings, report)
    if verbose_plan and args.format == "text":
        will_run, skipped_checks = verbose_plan
        print(f"clerk: ran: {', '.join(will_run)}")
        if skipped_checks:
            skipped_detail = ", ".join(f"{n} ({r})" for n, r in skipped_checks.items())
            print(f"clerk: skipped: {skipped_detail}")
    return 1 if has_blocking(findings, fail_on) else 0


def _print_findings(
    args: argparse.Namespace,
    findings: list,
    report: CheckReport,
) -> None:
    markers, note = list(report.markers), report.marker_note
    notes = "\n".join(n for n in (note, report.skipped_note) if n)
    verb = "present" if report.mode == "all" else "added"

    def _json() -> str:
        counts = (report.ran, report.files_checked, report.lines_checked)
        doc = json.loads(render_json(findings, *counts, markers=markers))
        if report.verbose_plan:
            doc["ran"] = report.verbose_plan[0]
            doc["skipped"] = report.verbose_plan[1]
        return json.dumps(doc, indent=2)

    formats = {
        "json": _json,
        "sarif": lambda: render_sarif(findings, rules.RULES, __version__, markers, verb),
        "codequality": lambda: render_codequality(findings, markers, verb),
        "junit": lambda: render_junit(findings, report.ran, report.fail_on, note),
    }
    if args.format in formats:
        print(formats[args.format]())
        if notes:  # in the CI log as well, where the report itself goes to a file
            print(notes, file=sys.stderr)
        return
    # What the summary would list in full anyway is no reason to group the rest.
    grouped = sum(not f.always_listed for f in findings)
    if grouped > SUMMARY_THRESHOLD and not args.full:
        print(render_summary(findings, report.ran))
        print("Add --full to list every finding, or --format json for tools.")
    else:
        print(
            render_text(
                findings,
                report.ran,
                show_ids=True,
                files_checked=report.files_checked,
                lines_checked=report.lines_checked,
            )
        )
    if notes:
        print(notes)
    if not findings:
        return
    print("Run `clerk explain <rule>` to see why a rule exists and how to fix it.")
    if report.mode in ("staged", "worktree"):
        # Nobody can accept or allow-list a not-checked finding: its own fix says what to do.
        blocking = [f.rule for f in findings if fails(f, "block") and f.rule != NOT_CHECKED]
        _print_exception_hints(blocking, report.config)
    if has_blocking(findings, report.fail_on) and not has_blocking(findings):
        print("Strict mode: warnings fail this check.")
    print(f"Finding wrong? Report it: {REPORT_URL}")


def _print_exception_hints(blocking_rules: list[str], config: Config) -> None:
    """Say how a person gets past a wrong blocking finding, which differs for red lines."""
    if any(accept.acceptable(rule, config) for rule in blocking_rules):
        print(
            "If a blocking finding is wrong, a person can accept it for the next commit: "
            'clerk accept <id> --reason "why". It is recorded in the commit.'
        )
    if any(not accept.acceptable(rule, config) for rule in blocking_rules):
        print(
            "Red lines cannot be accepted. For a value that is not a real secret, add the "
            "comment `clerk:allow-secret` to its line in YAML, scripts and code; elsewhere, list "
            "the file in [paths] secrets_allow. For a safe forbidden file, use [paths] "
            "forbidden_allow."
        )


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _ask(question: str) -> bool:
    if not sys.stdin.isatty():
        return False
    answer = input(f"{question} [Y/n] ").strip().lower()
    return answer in ("", "y", "yes")


def _init(args: argparse.Namespace, root: Path) -> int:
    given = Path(args.root).resolve()
    if root != given:
        print(f"Using the top folder of this repository, {root}, not {given}.")
    return _set_up(args, root)


def _set_up(args: argparse.Namespace, root: Path) -> int:
    if args.agents:
        agents = [a.strip() for a in args.agents.split(",") if a.strip()]
        unknown = [a for a in agents if a not in AGENTS]
        if unknown:
            print(f"clerk: unknown agent(s): {', '.join(unknown)}. Use claude, kiro or copilot.")
            return 2
    else:
        agents = setup.detect_agents(root)
    profile, reason = setup.detect_profile(root)
    init_git = args.init_git
    if profile == "C" and not init_git:
        init_git = not args.dry_run and _ask("No git repository here. Create one?")
        if not init_git:
            print("clerk: this folder is not a git repository yet.")
            print("Run `clerk init --init-git` (or `git init`) so every change can be undone.")
            return 2
    unknown_packs = [p for p in args.pack if p not in available_packs()]
    if unknown_packs:
        choices = ", ".join(available_packs())
        print(f"clerk: unknown pack(s): {', '.join(unknown_packs)}. Available: {choices}.")
        return 2
    actions = setup.plan(root, agents, args.ci, init_git, args.pack)
    names = _join([AGENT_NAMES[a] for a in agents]) or "git hooks only"
    print(f"Setting up for {names}. Project: {reason}.")
    if not args.agents and len(agents) < len(AGENTS):
        print("(Detected automatically. Use --agents claude,kiro,copilot to choose.)")
    untested = [AGENT_NAMES[a] for a in agents if a in UNVERIFIED]
    if untested:
        print(f"Note: {_join(untested)} support follows the published hook format but has")
        print("not yet been tested in a live session. Commit checks and CI still apply.")
    print()
    for action in actions:
        print(f"  {action.describe()}")
    if args.dry_run:
        print("\nDry run: nothing was changed.")
        return 0
    setup.apply(root, actions)
    print(_next_steps(root, profile))
    return 0


def _next_steps(root: Path, profile: str) -> str:
    existing = profile != "C" and git.has_head(root)
    lines = [
        "\nDone. Next:",
        "  1. Read AGENTS.md and check the test and lint commands are right.",
        "  2. Commit the new files: git add -A && git commit -m 'Add Clerk of Works'",
        "  3. Start your coding agent as usual. The clerk works in the background.",
        "  4. Run `clerk doctor` any time to see what is set up.",
    ]
    if existing:
        lines.append(
            "\nYour existing code will not block you: checks only look at what you change."
            "\nFor a one-off health check of the whole codebase, run `clerk check --all`."
        )
    return "\n".join(lines)


def _feature(args: argparse.Namespace, root: Path) -> None:
    if args.action == "list":
        lines = tasks.list_features(root, args.task_id)
        print("\n".join(lines) if lines else "clerk: no features yet")
        return
    if not args.value:
        raise tasks.TaskError(f"`feature {args.action}` needs a value")
    if args.action == "add":
        number = tasks.add_feature(root, args.task_id, args.value)
        print(f"clerk: added feature {number}")
        return
    if not args.value.isdigit():
        raise tasks.TaskError("give the feature number, e.g. `clerk task feature T1 done 2`")
    done = args.action == "done"
    tasks.set_passing(root, args.task_id, int(args.value), passes=done)
    print(f"clerk: feature {args.value} marked {'passing' if done else 'not passing'}")


def _task(args: argparse.Namespace, root: Path) -> int:
    if args.task_command == "start":
        _start(args, root)
    elif args.task_command == "finish":
        path, cleared = team.finish(root, args.task_id, force=args.force)
        if path is not None:
            print(f"clerk: removed {path}; branch {team.BRANCH_PREFIX}{args.task_id} kept")
        else:
            msg = f"clerk: task {args.task_id} finished"
            if cleared:
                msg += "; scope fence cleared"
            print(msg)
    elif args.task_command == "scope":
        guards.set_scope(root, args.task_id, args.paths)
        fence = ", ".join(args.paths) if args.paths else "anywhere in the project"
        print(f"clerk: task {args.task_id} may now change {fence}")
    elif args.task_command == "log":
        tasks.log(root, args.task_id, args.note)
        print("clerk: progress noted")
    elif args.task_command == "feature":
        _feature(args, root)
    elif args.task_command == "summary":
        config = load(root)
        base = args.base or team.resolve_base(root, None, config)
        task_id = args.task_id or tasks.detect_task(root, base)
        print(tasks.summary(root, task_id, base))
    else:
        lines = tasks.status(root)
        print("\n".join(lines) if lines else "clerk: no tasks yet")
    return 0


def _start(args: argparse.Namespace, root: Path) -> None:
    config = load(root)
    if not args.worktree:
        folder = tasks.start(root, args.task_id, args.title)
        guards.set_scope(root, args.task_id, args.scope)
        print(f"clerk: task state in {folder.relative_to(root)}")
        if args.scope:
            print(f"clerk: agents may only change {', '.join(args.scope)}")
            view = team.team_view(root, config)
            for w in team.scope_overlap(view, args.scope):
                print(f"clerk: warning: {w}")
        return
    path, slot = team.create(root, args.task_id, config, args.base, args.force)
    tasks.start(path, args.task_id, args.title)
    guards.set_scope(path, args.task_id, args.scope)
    _initial_commit(path, args.task_id)
    if args.scope:
        view = team.team_view(path, config)
        for w in team.scope_overlap(view, args.scope):
            print(f"clerk: warning: {w}")
    print(
        f"clerk: task {args.task_id} ready in {path}\n"
        f"  branch {team.BRANCH_PREFIX}{args.task_id}, slot {slot}\n"
        f"  ports, database suffix and temp folder: {team.ENV_FILE}\n"
        f"Next: cd {path} and start your agent there. "
        f"`clerk task finish {args.task_id}` when merged."
    )


def _initial_commit(path: Path, task_id: str) -> None:
    """Commit task state so teammates see the scope as soon as the branch is pushed."""
    try:
        git.run(path, "add", ".clerk/state/", check=False)
        if git.succeeds(path, "diff", "--cached", "--quiet"):
            return
        code, _ = git.run_with_code(path, "commit", "-q", "-m", f"chore: start task {task_id}")
        if code == 0:
            print("clerk: first commit ready to push")
        else:
            print("clerk: could not make initial commit; push task state manually")
    except git.GitError:
        print("clerk: could not make initial commit; push task state manually")


def _report(findings: list, ok: str) -> int:
    """Print findings, or the all-clear message. Exit 1 if anything blocks."""
    print("\n".join(f.render() for f in findings) if findings else f"clerk: {ok}")
    return 1 if has_blocking(findings) else 0


def _branch_changes(root: Path, config, base: str | None, worktree: bool = False) -> list:
    """What this branch changes compared with its base, or uncommitted work only."""
    if worktree:
        whose, changes = "uncommitted", git.collect(root, "worktree")
    else:
        whose = "the branch's"
        changes = git.collect(root, "base", team.resolve_base(root, base, config))
    if unread := [c.unchecked for c in changes if c.unchecked]:
        raise git.GitError(f"{whose} changes could not be read ({unread[0]})")
    return changes


def _team(args: argparse.Namespace, root: Path) -> int:
    config = load(root)
    if args.team_command == "status":
        if args.fetch:
            remote = team.upstream_remote(root)
            git.run(root, "fetch", "--quiet", "--prune", remote, check=False)
        if args.as_json:
            data = team.dashboard_json(root, config)
            print(json.dumps(data, indent=2))
        else:
            print(team.dashboard(root, config))
        return 0
    if args.team_command == "merge-gate":
        pair = tuple(args.pair) if args.pair else None
        findings = team.full_merge_gate(root, config, pair=pair)
        return _report(findings, "all active branches merge cleanly and pass together")
    return 1


def _overlap(args: argparse.Namespace, root: Path) -> int:
    findings = team.overlap(root, _load(root), args.base)
    return _report(findings, "no other branch changes the same files")


def _merge_check(args: argparse.Namespace, root: Path) -> int:
    findings = gate.run(root, _load(root), args.base)
    return _report(findings, "merges cleanly and passes once merged")


def _decide(args: argparse.Namespace, root: Path) -> int:
    line = team.record_decision(root, args.text, args.task)
    print(f"clerk: added to {team.DECISIONS}: {line}")
    return 0


def _coverage(args: argparse.Namespace, root: Path) -> int:
    config = _branch_policy(root, args.base)
    report_path = Path(args.report) if args.report else coverage.find_report(root, config)
    report = coverage.load_report(report_path)
    changes = _branch_changes(root, config, args.base, args.worktree)
    return _report(coverage.diff_coverage(changes, report, config), "changed lines are well tested")


def _mutate(args: argparse.Namespace, root: Path) -> int:
    config = _load(root)
    changes = _branch_changes(root, config, args.base)
    if git.run(root, "status", "--porcelain", "--untracked-files=no").strip():
        print("clerk: uncommitted changes are not mutated; commit first", file=sys.stderr)
    result = mutation.run(root, config, changes, args.max)
    if not result.selected:
        return _report(result.findings, "nothing to mutate in the changed code")
    code = _report(result.findings, "every mutant was caught")
    summary = result.summary()
    if summary:
        print(f"clerk: {summary}")
    return code


def _deps(args: argparse.Namespace, root: Path) -> int:
    config = _load(root)
    changes = _branch_changes(root, config, args.base, args.worktree)
    count = len(deps.added_dependencies(changes, config.root))
    return _report(deps.verify(changes, config), f"{count} new dependencies checked, all found")


def _scan(args: argparse.Namespace, root: Path) -> int:
    config = _branch_policy(root, args.base)
    changes = [] if args.all else _branch_changes(root, config, args.base, args.worktree)
    findings = security.scan(config, changes, audit=args.all, required=_in_ci())
    mode = "base" if not (args.all or args.worktree) else _mode(args)
    if mode == "base":
        # Only a file that could not be read has an id, so an acceptance clears nothing else.
        base = team.resolve_base(root, args.base, config)
        by = accept.accepted_by(config, mode, base, ci=_in_ci())
        accepted = {ident: rule for ident, (rule, _) in by.items()}
        findings, _ = accept.apply(findings, accepted, config, by)
    fail_on = _fail_on(config, False, mode)
    lines = [f.render(show_id=f.severity == fail_on == "warn") for f in findings]
    print("\n".join(lines) or "clerk: no security issues found in the changed code")
    return 1 if has_blocking(findings, fail_on) else 0


def _judge(args: argparse.Namespace, root: Path) -> int:
    from clerk_of_works import judge  # slow to load, and hooks run this file on every tool call

    said, code = judge.answer(root, args)
    _print(said)
    return code


def _pre_push(root: Path) -> int:
    config = _load(root)
    # Git's ref lines, read before any step runs a command that could consume them.
    hook_input = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
    _view: team.TeamView | None = None

    def _get_view() -> team.TeamView:
        nonlocal _view
        if _view is None:
            _view = team.team_view(root, config)
        return _view

    steps = {
        "overlap": lambda: team.overlap(root, config),
        "conflicts": lambda: team.pairwise_conflicts(_get_view(), current_only=True),
        "shared-core": lambda: team.shared_core_warnings(_get_view(), for_push=True),
        "merge-check": lambda: gate.run(root, config),
        "deps": lambda: deps.verify(_branch_changes(root, config, None), config),
        "scan": lambda: security.scan(config, _branch_changes(root, config, None)),
    }
    findings, lines = [], []
    refused = False
    for name in config.section("team")["pre_push"]:
        try:
            results = (
                _ci_results(root, config, hook_input)
                if name == "ci"
                else [("", steps[name](), "block")]
            )
        except git.GitError as exc:
            print(f"clerk: {name} skipped: {exc}", file=sys.stderr)
            continue
        for label, found, level in results:
            if found and label:
                lines.append(f"clerk: ci, {label}:")
            lines += [f.render() for f in found]
            findings += found
            refused = refused or has_blocking(found, level)
    if lines:
        print("\n".join(lines))
    if refused and not has_blocking(findings):
        print('clerk: push refused: CI fails on warnings (ci_fail_on = "warn"). Fix them first.')
    caught.record(root, [f for f in findings if f.severity != NOTICE], "push")
    return 1 if refused else 0


def _ci_results(root: Path, config, hook_input: str) -> list[tuple[str, list, str]]:
    """The `ci` step for each branch git is pushing, at CI's level, so warnings refuse
    the push when CI fails on them. With no ref lines at all (run by hand, or by a
    script), it judges the checked-out branch, and says so."""
    pushes = ci_step.pushed_branches(hook_input)
    if not hook_input.strip():
        pushes = ci_step.checked_out(root)
        where = pushes[0][0] if pushes else "(none: no commits)"
        print(
            f"clerk: ci: no refs on stdin, so judging the checked-out branch {where}",
            file=sys.stderr,
        )
    results, notes = ci_step.run(root, config, pushes)
    for note in notes:
        print(f"clerk: ci: {note}", file=sys.stderr)
    return results


def _trailers(args: argparse.Namespace, root: Path) -> int:
    # Never fail a commit over labelling.
    with contextlib.suppress(Exception):  # a broken log must not stop the commit
        if args.source not in trailers.SKIP_SOURCES:
            caught.label(root, args.message_file, accept.pending(root))
    if args.source == caught.FINAL:  # the commit-msg hook: the count and mark, on the final text
        with contextlib.suppress(Exception):  # the mark is a label: never fail the commit
            caught.mark_checked(root, args.message_file)
        return 0
    with contextlib.suppress(OSError, git.GitError):
        accepted = accept.trailer_lines(root)
        if accepted:
            pairs = [a for value in accepted for a in ("--trailer", f"{accept.TRAILER}: {value}")]
            git.run(root, "interpret-trailers", "--in-place", *pairs, args.message_file)
        notes: list[str] = []
        tool = trailers.add(root, load(root), args.message_file, args.source, notes)
        for note in notes:
            print(note, file=sys.stderr)
        if tool and trailers.accountable(root) == trailers.UNKNOWN:
            print(
                "clerk: your git identity is a tool, not a person, so this commit says "
                "Accountable-Human: unknown. Set CLERK_ACCOUNTABLE to name who answers for it.",
                file=sys.stderr,
            )
    return 0


# Red lines cannot be accepted by a commit trailer, because CI cannot tell who wrote one.
# Commit-time checks raise two of them; each has an exception that shows up in review.
_FORBIDDEN_FILE_HELP = (
    "clerk: forbidden files are a red line, so they cannot be accepted by a commit trailer. "
    "If this file is safe to commit, add its path to [paths] forbidden_allow in "
    ".clerk/config.toml, where reviewers will see it."
)
_FLAGGED_VALUE_HELP = (
    "clerk: this rule is a red line, so it cannot be accepted by a commit trailer (CI cannot "
    "tell who wrote one). If the value is not a real credential, add the comment "
    "`clerk:allow-secret` to its line in YAML, scripts and code. For any other file, add its "
    "path to [paths] secrets_allow in .clerk/config.toml. Both show up in review."
)

_CLAIM_HELP = (
    "clerk: {rule} cannot be accepted: an acceptance would only be a claim, which changes no "
    "result. `clerk explain {rule}` says what to do."
)


def _with_id(ident: str, config: Config, mode: str, base: str | None) -> list[Finding]:
    """The current findings with this id: of `clerk check`, or else, for a branch, of
    `clerk scan`, which takes longer."""
    changes = git.collect(config.root, mode, base)
    findings, _ = checks.run_all(changes, config, branch=mode == "base")
    match = [f for f in findings if f.fingerprint == ident]
    if match or mode != "base":
        return match
    found = security.scan(config, [c for c in changes if not c.unchecked])
    return [f for f in found if f.fingerprint == ident]


def _accept(args: argparse.Namespace, root: Path) -> int:
    if not args.id:
        entries = accept.pending(root)
        for e in entries:
            print(f"{e['id']} {e['rule']} {e.get('path', '')} ({e.get('reason', '')})")
        if not entries:
            print("clerk: nothing accepted for the next commit")
        return 0
    if not args.reason or not args.reason.strip():
        print('clerk: say why with --reason "...". It goes into the commit for reviewers.')
        return 2
    for mode in ("staged", "worktree", "base"):
        # Last, the whole branch as CI judges it: against its base, by the base's config.
        # An id that names a whole change (change-size) is the same there only.
        try:
            base = team.resolve_base(root, None, load(root)) if mode == "base" else None
        except git.GitError:
            break
        config = _policy(root, base)
        match = _with_id(args.id, config, mode, base)
        if match and accept.claimable(match[0].rule, config):
            print(_CLAIM_HELP.format(rule=match[0].rule))
            return 2
        if match and not accept.acceptable(match[0].rule, config):
            forbidden = match[0].rule == "forbidden-files"
            print(_FORBIDDEN_FILE_HELP if forbidden else _FLAGGED_VALUE_HELP)
            return 2
        if match:
            accept.add(root, match[0], args.reason.strip())
            where = f" in {match[0].path}" if match[0].path else ""
            print(
                f"clerk: accepted {match[0].rule}{where} for your next commit only. "
                f"The commit will say so in a {accept.TRAILER} trailer."
            )
            return 0
    see = "Run `clerk check` or `clerk scan` to see the ids."
    print(f"clerk: no current finding has id {args.id}. {see}")
    return 2


def _approve(args: argparse.Namespace, root: Path) -> int:
    if not args.path:
        current = files.approvals(root)
        print("\n".join(current) if current else "clerk: no approvals")
        return 0
    files.set_approval(root, args.path, approved=not args.revoke)
    verb = "revoked" if args.revoke else "approved"
    print(f"clerk: {verb} agent edits to {args.path} in this worktree")
    return 0


def _hook_input() -> str:
    """What the agent sent. A byte that is not UTF-8 must not hide the rest of the call,
    and input that cannot be read at all is empty, which the handler reports."""
    try:
        raw = getattr(sys.stdin, "buffer", sys.stdin).read()
    except (OSError, ValueError, AttributeError):
        return ""
    return raw if isinstance(raw, str) else raw.decode("utf-8-sig", errors="replace")


def _hook(args: argparse.Namespace, root: Path) -> int:
    """Agent hooks fail open: a clerk bug must never stop an agent's session.

    Exit 2 means "block" to Claude Code, and Copilot denies a tool on any non-zero
    exit, so an unexpected error is reported and the tool call allowed. The git
    hooks and CI still check the change before it lands.
    """
    try:
        return hooks.handle(args.agent, args.event, _hook_input(), root)
    except Exception as exc:
        what = f"hook error ({type(exc).__name__}: {exc})"
        return hooks.allow(args.agent, what, " Please report it.")


def _print(lines: list[str]) -> int:
    # A terminal that cannot show a letter gets its number: failing here would lose the exit code.
    takes = getattr(sys.stdout, "encoding", None) or "utf-8"
    print("\n".join(lines).encode(takes, "backslashreplace").decode(takes))
    return 0


COMMANDS = {
    "init": _init,
    "check": _check,
    "explain": lambda args, root: _print([rules.explain(args.rule or "")]),
    "doctor": lambda args, root: _print(setup.doctor(root)),
    "uninstall": lambda args, root: _print(setup.uninstall(root)),
    "overlap": _overlap,
    "merge-check": _merge_check,
    "decide": _decide,
    "coverage": _coverage,
    "caught": lambda args, root: _print([caught.summary(root, args.since)]),
    "mutate": _mutate,
    "deps": _deps,
    "scan": _scan,
    "judge": _judge,
    "pre-push": lambda args, root: _pre_push(root),
    "trailers": _trailers,
    "accept": _accept,
    "approve": _approve,
    "hook": lambda args, root: _hook(args, root),
    "task": _task,
    "team": _team,
}


# Where people report a finding they think is wrong. Shown only to people, never in
# agent hook output, so it costs no model tokens.
REPORT_URL = (
    "https://github.com/clerk-of-works-org/clerk-of-works/issues/new?template=false-positive.yml"
)

# Problems the user can fix: shown as one line, exit code 2, never a traceback.
USER_ERRORS = (git.GitError, tasks.TaskError, coverage.ReportError, OSError)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if refused := people.refusal(args):
        print(refused, file=sys.stderr)
        return 2
    try:
        root = find_root(args.root)
        return COMMANDS[args.command](args, root)
    except USER_ERRORS as exc:
        print(f"clerk: {exc}", file=sys.stderr)
        return 2
    finally:
        if notice := update.notice(args.command):
            print(notice, file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
