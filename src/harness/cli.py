"""Command-line entry point: `harness <command>`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from harness import __version__, checks, git, hooks, setup, tasks
from harness.config import load
from harness.findings import has_blocking, render_json, render_text

AGENTS = ("claude", "kiro")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness", description="Model-agnostic guardrails for AI-assisted delivery."
    )
    parser.add_argument("--version", action="version", version=f"harness {__version__}")
    parser.add_argument("-C", dest="root", default=".", help="project root (default: current dir)")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="run deterministic checks on changes")
    scope = check.add_mutually_exclusive_group()
    scope.add_argument("--staged", action="store_true", help="staged changes (default)")
    scope.add_argument("--worktree", action="store_true", help="all uncommitted changes")
    scope.add_argument("--base", metavar="REF", help="changes since REF, e.g. origin/main")
    scope.add_argument("--all", action="store_true", help="every tracked file")
    check.add_argument("--format", choices=("text", "json"), default="text")

    hook = sub.add_parser("hook", help="handle an agent hook event (reads JSON on stdin)")
    hook.add_argument("event", choices=sorted(hooks.HANDLERS))
    hook.add_argument("--agent", choices=(*AGENTS, "generic"), default="generic")

    init = sub.add_parser("init", help="install the harness into this project")
    init.add_argument("--agents", default="claude,kiro", help="comma-separated: claude,kiro")
    init.add_argument("--ci", choices=("github",), help="also add a CI workflow")
    init.add_argument("--force", action="store_true", help="overwrite existing harness files")

    sub.add_parser("doctor", help="report what is installed and what is missing")

    task = sub.add_parser("task", help="task state for handoff between sessions")
    task_sub = task.add_subparsers(dest="task_command", required=True)
    start = task_sub.add_parser("start", help="create task state")
    start.add_argument("task_id")
    start.add_argument("title")
    note = task_sub.add_parser("log", help="append a progress note")
    note.add_argument("task_id")
    note.add_argument("note")
    task_sub.add_parser("status", help="list tasks and feature progress")
    return parser


def _check(args: argparse.Namespace, root: Path) -> int:
    config = load(root)
    for warning in config.warnings:
        print(f"harness: {warning}", file=sys.stderr)
    if args.all:
        mode = "all"
    elif args.worktree:
        mode = "worktree"
    elif args.base:
        mode = "base"
    else:
        mode = "staged"
    try:
        changes = git.collect(config.root, mode, args.base)
    except git.GitError as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 2
    findings, ran = checks.run_all(changes, config)
    render = render_json if args.format == "json" else render_text
    print(render(findings, ran))
    return 1 if has_blocking(findings) else 0


def _task(args: argparse.Namespace, root: Path) -> int:
    try:
        if args.task_command == "start":
            folder = tasks.start(root, args.task_id, args.title)
            print(f"harness: task state in {folder.relative_to(root)}")
        elif args.task_command == "log":
            tasks.log(root, args.task_id, args.note)
            print("harness: progress noted")
        else:
            lines = tasks.status(root)
            print("\n".join(lines) if lines else "harness: no tasks yet")
    except tasks.TaskError as exc:
        print(f"harness: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "check":
        return _check(args, root)
    if args.command == "hook":
        return hooks.handle(args.agent, args.event, sys.stdin.read(), root)
    if args.command == "init":
        agents = [a.strip() for a in args.agents.split(",") if a.strip()]
        unknown = [a for a in agents if a not in AGENTS]
        if unknown:
            print(f"harness: unknown agent(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        print("\n".join(setup.init(root, agents, args.ci, args.force)))
        return 0
    if args.command == "doctor":
        print("\n".join(setup.doctor(root)))
        return 0
    return _task(args, root)


if __name__ == "__main__":
    raise SystemExit(main())
