"""A config the clerk cannot use, whole or in part, is said and never passes (#279)."""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import re
import tomllib
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from clerk_of_works import accept, ci_step, cli, git, hooks, team
from clerk_of_works.checks import run_all
from clerk_of_works.config import (
    CONFIG_PATH,
    DEFAULTS,
    NAMES,
    PRE_PUSH_STEPS,
    _near,
    load,
    pack_settings,
)
from clerk_of_works.rules import RULES
from tests.helpers import TODO_WORD, TempRepo

CONFIG = CONFIG_PATH.as_posix()
ROOT = Path(__file__).resolve().parents[1]
FORMATS = ("text", "json", "sarif", "junit", "codequality")


def _run(repo: TempRepo, *args: str, stdin: str = "", ci: bool = False) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    env = {k: v for k, v in os.environ.items() if k not in cli.caught.CI_VARIABLES}
    env |= {"CI": "true"} if ci else {}
    with (
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
        mock.patch("sys.stdin", io.StringIO(stdin)),
        mock.patch.dict(os.environ, env, clear=True),
    ):
        code = cli.main(["-C", str(repo.root), *args])
    return code, out.getvalue(), err.getvalue()


def _write(repo: TempRepo, content: str | bytes) -> None:
    path = repo.root / CONFIG
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


def _problems(repo: TempRepo, content: str | bytes) -> list[tuple[str, str]]:
    _write(repo, content)
    return [(p.severity, p.completeness) for p in load(repo.root).problems]


def _findings(repo: TempRepo, *args: str) -> list[dict]:
    """The not-checked findings of `clerk check`."""
    doc = json.loads(_run(repo, "check", *args, "--format", "json")[1])
    return [f for f in doc["findings"] if f["rule"] == "not-checked"]


def _deletes_agents_md(repo: TempRepo) -> int:
    """The exit code of the before-tool hook for `rm AGENTS.md`: 2 is refused."""
    call = {"tool_name": "Bash", "tool_input": {"command": "rm AGENTS.md"}}
    return _run(repo, "hook", "pre-tool", "--agent", "claude", stdin=json.dumps(call))[0]


# What a person wrote, none of which is in force.
BLOCKING: dict[str, str | bytes] = {
    "not UTF-8": b'[checks]\nfail_on = "warn" # \xff\n',
    "UTF-16": '[checks]\nfail_on = "warn"\n'.encode("utf-16"),
    "invalid TOML": "[checks\n",
    "nested too deeply": "x = " + "[" * 20000,
    "a number too long to read": "x = " + "9" * 5000,
    **{f"{s} = 3": f"{s} = 3\n" for s in DEFAULTS},
    **{f'{s} = "x"': f'{s} = "x"\n' for s in DEFAULTS},
    **{f"{s} = [1]": f"{s} = [1]\n" for s in DEFAULTS},
    **{f"[[{s}]]": f"[[{s}]]\n" for s in DEFAULTS},
    "text for a number": '[limits]\ncomplexity = "10"\n',
    "a truth value for a number": "[limits]\ncomplexity = true\n",
    "a fraction for a count": "[loops]\nwindow = 6.5\n",
    "nan for a count": "[loops]\nwindow = nan\n",
    "inf for a percentage": "[coverage]\nblock_below = inf\n",
    "a number for text": "[team]\nbase = 3\n",
    "text for a list": '[paths]\nforbidden = "*.pem"\n',
    "a table for a value": "[limits.complexity]\nmax = 3\n",
    "a table for a severity": "[checks.duplication]\nseverity = 3\n",
    "a number in a list": "[paths]\nforbidden = [3]\n",
    "a table in a list": "[paths]\nprotected = [{ a = 1 }]\n",
    "a number in a list of commands": "[team]\ngate_commands = [1.5]\n",
    "a severity": '[checks]\nchange-size = "blok"\n',
    "a red line's severity": '[checks]\nsecrets = "blok"\n',
    "a severity that is a number": "[checks]\nduplication = 1\n",
    "the severity of a rule with no default": '[checks]\nloop-detected = "blok"\n',
    "fail_on": '[checks]\nfail_on = "wran"\n',
    "ci_fail_on": '[checks]\nci_fail_on = "off"\n',
    "change_count": '[limits]\nchange_count = "soruce"\n',
    "require_checked": '[provenance]\nrequire_checked = "wran"\n',
    "a pre_push step": '[team]\npre_push = ["cii"]\n',
    "ticket_pattern": '[checks]\nticket_pattern = "("\n',
    "ticket_pattern too big": '[checks]\nticket_pattern = "a{99999999999999999999}"\n',
    "an unknown pack": 'packs = ["uk"]\n',
    "a pack that is not a name": "packs = [3]\n",
    "packs that are not a list": "packs = 3\n",
    "packs under [checks]": '[checks]\npacks = ["uk-public-sector"]\n',
    "a setting at the top": 'fail_on = "warn"\n',
    "a setting in another section": '[limits]\nfail_on = "warn"\n',
    "a section inside another": '[checks.paths]\nforbidden = ["x"]\n',
    "a misspelt setting": '[checks]\nfial_on = "warn"\n',
    "a misspelt rule": '[checks]\ncomplexty = "off"\n',
    "a misspelt list": '[paths]\nforbiden = ["x"]\n',
    "a misspelt setting in another section": '[limits]\nfial_on = "warn"\n',
    "a misspelt section": '[chekcs]\nfail_on = "warn"\n',
    "an underscore for a hyphen": '[checks]\nchange_size = "off"\n',
}


class UnusableTests(unittest.TestCase):
    def test_every_unusable_part_blocks_and_the_checks_still_run(self):
        change = git.FileChange("a.py", added=[(1, f"x = 1  # {TODO_WORD}")])
        with TempRepo() as repo:
            for name, content in BLOCKING.items():
                with self.subTest(name):
                    problems = _problems(repo, content)
                    self.assertEqual({severity for severity, _ in problems}, {"block"})
                    config = load(repo.root)
                    self.assertEqual([p.message for p in config.problems], config.warnings)
                    self.assertEqual(config.severity("change-size"), "block")
                    rules = {f.rule for f in run_all([change], config)[0]}
                    self.assertIn("todo-without-ticket", rules)

    def test_the_hook_still_refuses_to_delete_a_protected_file(self):
        names = ("not UTF-8", "paths = 3", "checks = 3", 'limits = "x"', "loops = [1]",
                 "a table in a list", "nan for a count")  # fmt: skip
        with TempRepo() as repo:
            for name in names:
                with self.subTest(name):
                    _write(repo, BLOCKING[name])
                    self.assertEqual(_deletes_agents_md(repo), 2)
            _write(repo, "[loops]\nwindow = 6.0\nrepeat_limit = 3.0\n")
            self.assertEqual(_deletes_agents_md(repo), 2)

    def test_the_finding_says_what_and_how_much(self):
        with TempRepo() as repo:
            _write(repo, '[checks]\nfail_on = "warn"\nfial_on = "warn"\n')
            [found] = _findings(repo, "--worktree")
            self.assertEqual((found["path"], found["severity"]), (CONFIG, "block"))
            self.assertEqual((found["check"], found["reason"]), ("config", "config-unreadable"))
            self.assertEqual(found["completeness"], "partial")
            self.assertIn("checks.fial_on is ignored: did you mean fail_on?", found["message"])
            self.assertIn("a person corrects .clerk/config.toml", found["fix"])
            for content in ("paths = 3\n", b"\xff", "[x", "[paths]\nforbidden = [3]\n"):
                self.assertEqual(_problems(repo, content), [("block", "none")])

    def test_a_link_a_folder_or_a_dangling_link_is_not_read(self):
        with TempRepo() as repo:
            path = repo.root / CONFIG
            path.mkdir(parents=True)
            self.assertIn("not a file", load(repo.root).problems[0].message)
            self.assertEqual(_deletes_agents_md(repo), 2)
            path.rmdir()
            repo.write("elsewhere.toml", '[checks]\nfail_on = "warn"\n')
            for target in ("../elsewhere.toml", "../nowhere.toml"):
                try:
                    path.symlink_to(target)
                except OSError:
                    self.skipTest("no links here")
                [problem] = load(repo.root).problems
                self.assertIn("it is a link", problem.message)
                self.assertEqual(problem.severity, "block")
                repo.git("add", "-A")
                repo.git("commit", "-qm", "link")
                self.assertEqual(load(repo.root, ref="HEAD").problems, [problem])
                path.unlink()

    def test_a_linked_clerk_folder_is_not_read(self):
        with TempRepo() as repo:
            repo.write("real/config.toml", '[checks]\nfail_on = "warn"\n')
            try:
                (repo.root / ".clerk").symlink_to("real", target_is_directory=True)
            except OSError:
                self.skipTest("no links here")
            repo.git("add", "-A")
            repo.git("commit", "-qm", "link")
            for config in (load(repo.root), load(repo.root, ref="HEAD")):
                self.assertIn("it is a link", config.problems[0].message)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no pipes here")
    def test_a_pipe_does_not_hang(self):
        with TempRepo() as repo:
            (repo.root / ".clerk").mkdir()
            os.mkfifo(repo.root / CONFIG)
            self.assertIn("not a file", load(repo.root).problems[0].message)

    def test_a_committed_folder_is_a_problem_and_no_file_is_not(self):
        with TempRepo() as repo:
            self.assertEqual(load(repo.root, ref="HEAD").problems, [])
            repo.stage(CONFIG + "/x", "a\n")
            repo.git("commit", "-qm", "folder")
            self.assertIn("not a file", load(repo.root, ref="HEAD").problems[0].message)

    def test_a_committed_config_git_cannot_read_is_a_problem(self):
        with TempRepo() as repo:
            repo.stage(CONFIG, "# only here\n")
            repo.git("commit", "-qm", "file")
            ident = repo.git("rev-parse", f"HEAD:{CONFIG}").strip()
            stored = repo.root / ".git/objects" / ident[:2] / ident[2:]
            stored.chmod(0o644)
            stored.unlink()
            [problem] = load(repo.root, ref="HEAD").problems
            self.assertIn("cannot be read", problem.message)
            self.assertEqual(problem.severity, "block")


class FallbackTests(unittest.TestCase):
    def _section(self, repo: TempRepo, text: str, section: str) -> dict:
        _write(repo, text)
        return load(repo.root).section(section)

    def test_only_the_bad_part_falls_back(self):
        with TempRepo() as repo:
            text = '[paths]\nforbidden = ["*.secret", 3, "*.vault"]\n[limits]\nnesting = "x"\n'
            text += "parameters = 7\n"
            self.assertEqual(
                self._section(repo, text, "paths")["forbidden"],
                [*DEFAULTS["paths"]["forbidden"], "*.secret", "*.vault"],
            )
            config = load(repo.root)
            limits = config.section("limits")
            self.assertEqual((limits["nesting"], limits["parameters"]), (4, 7))
            self.assertIn("ignoring item 2", config.problems[0].message)

    def test_a_list_with_nothing_usable_is_not_an_empty_list(self):
        with TempRepo() as repo:
            steps = self._section(repo, '[team]\npre_push = ["ci", "cii", 4]\n', "team")
            self.assertEqual(steps["pre_push"], ["ci"])
            for bad in ('["cii"]', "[4]"):
                steps = self._section(repo, f"[team]\npre_push = {bad}\n", "team")
                self.assertEqual(steps["pre_push"], DEFAULTS["team"]["pre_push"])
            self.assertEqual(self._section(repo, "[team]\npre_push = []\n", "team")["pre_push"], [])
            self.assertEqual(load(repo.root).problems, [])

    def test_a_typo_never_relaxes_a_choice(self):
        with TempRepo() as repo:
            text = '[limits]\nchange_count = "x"\n[provenance]\nrequire_checked = "x"\n'
            _write(repo, text + '[checks]\nsecrets = "x"\nchange-size = "x"\n')
            config = load(repo.root)
            self.assertEqual(config.section("limits")["change_count"], "all")
            self.assertEqual(config.severity("unchecked-commit"), "warn")
            self.assertEqual(config.severity("secrets"), "block")
            self.assertEqual(config.severity("change-size"), "block")
            self.assertEqual(len(config.problems), 4)

    def test_a_packs_value_stands_in_for_the_projects_bad_one(self):
        with TempRepo() as repo:
            _write(repo, 'packs = ["uk-public-sector", "x"]\n[checks]\ninsecure-http = "wran"\n')
            config = load(repo.root)
            self.assertEqual(config.severity("insecure-http"), "warn")
            self.assertEqual(config.data["packs"], ["uk-public-sector"])
            self.assertEqual({p.completeness for p in config.problems}, {"partial"})

    def test_whole_numbers_and_percentages(self):
        with TempRepo() as repo:
            loops = self._section(repo, "[loops]\nwindow = 20.0\n", "loops")
            self.assertEqual(repr(loops["window"]), "20")
            coverage = self._section(repo, "[coverage]\nblock_below = 62.5\n", "coverage")
            self.assertEqual(coverage["block_below"], 62.5)
            self.assertEqual(load(repo.root).problems, [])
            context = self._section(repo, "[context]\nstop = 1\n", "context")
            self.assertEqual((context["stop"], load(repo.root).problems), (1, []))


class NoFalseProblemTests(unittest.TestCase):
    def test_an_empty_file_and_a_byte_order_mark_are_fine(self):
        with TempRepo() as repo:
            for content in ("", "# nothing yet\n", "[paths]\n"):
                self.assertEqual(_problems(repo, content), [])
            self.assertEqual(_problems(repo, b'\xef\xbb\xbf[checks]\nfail_on = "warn"\n'), [])
            self.assertEqual(load(repo.root).section("checks")["fail_on"], "warn")
            repo.git("add", "-f", CONFIG)
            repo.git("commit", "-qm", "mark")
            config = load(repo.root, ref="HEAD")
            self.assertEqual((config.warnings, config.section("checks")["fail_on"]), ([], "warn"))

    def test_every_setting_and_rule_is_known_at_its_default(self):
        lines = ["packs = []"]
        for section, settings in DEFAULTS.items():
            lines.append(f"[{section}]")
            lines += [f"{key} = {json.dumps(value)}" for key, value in settings.items()]
            if section == "checks":
                lines += [f'{rule} = "block"' for rule in RULES if rule not in settings]
        with TempRepo() as repo:
            _write(repo, "\n".join(lines) + "\n")
            config = load(repo.root)
            self.assertEqual((config.warnings, config.problems), ([], []))

    def test_this_repository_the_template_the_pack_and_the_eval_cases(self):
        texts = {CONFIG: (ROOT / CONFIG).read_text(encoding="utf-8")}
        templates = [p for p in (ROOT / "src").rglob("*.toml") if p.name != "pack.toml"]
        self.assertTrue(templates)
        texts |= {str(p): p.read_text(encoding="utf-8") for p in templates}
        for case in sorted((ROOT / "evals/cases").glob("*.toml")):
            doc = tomllib.loads(case.read_text(encoding="utf-8"))
            if "not-checked" in str(doc["expect"]):  # a case about a broken config
                continue
            for part in ("before", "after", "branch_before"):
                if CONFIG in doc.get(part, {}):
                    texts[f"{case.name} {part}"] = doc[part][CONFIG]
        with TempRepo() as repo:
            for name, text in texts.items():
                # A setting the template offers in a comment is known as well.
                offered = re.sub(r"(?m)^# ?(?=[a-z][\w-]* = |\[[a-z]+\]$)", "", text)
                for version in {text, offered}:
                    with self.subTest(name):
                        self.assertEqual(_problems(repo, version), [], load(repo.root).warnings)
        pack = pack_settings("uk-public-sector") or {}
        self.assertLessEqual(set(pack["checks"]), NAMES["checks"])

    def test_no_known_name_looks_like_a_misspelling_of_another(self):
        """Stands for a setting added later: an older clerk must warn about it, not block."""
        names = sorted(set().union(*NAMES.values()))
        plain = {n: n.replace("_", "-") for n in names}
        pairs = itertools.permutations(names, 2)
        close = [(a, b) for a, b in pairs if plain[a] != plain[b] and _near(a, {b})]
        self.assertEqual(close, [])


class UnknownNameTests(unittest.TestCase):
    CONTENT = '[checks]\nbrand-new-rule = "block"\n[telemetry]\nbase = 3\n[limits]\nhalstead = 4\n'

    def test_an_unknown_name_warns_and_does_not_stop_a_commit(self):
        with TempRepo() as repo:
            _write(repo, self.CONTENT)
            found = _findings(repo, "--worktree")
            self.assertEqual([f["severity"] for f in found], ["warn"] * 3)
            self.assertEqual({f["reason"] for f in found}, {"config-unknown-setting"})
            self.assertTrue(all("may be older" in f["message"] for f in found))
            code, out, _ = _run(repo, "check")
            self.assertEqual(code, 0)
            self.assertIn("0 blocking, 3 warnings", out)
            self.assertEqual(_run(repo, "check", "--strict")[0], 1)

    def test_a_long_name_with_control_characters_is_cut_and_escaped(self):
        with TempRepo() as repo:
            _write(repo, '[checks]\n"a\\nb' + "x" * 500 + '" = 1\n')
            _, _, err = _run(repo, "overlap")
            self.assertIn(r"checks.a\x0ab", err)
            self.assertLess(len(err.splitlines()[0]), 220)
            self.assertTrue(any(r"checks.a\x0ab" in ln for ln in cli.setup.doctor(repo.root)))


class ReportTests(unittest.TestCase):
    def test_an_empty_change_reports_in_every_format_with_the_right_exit_code(self):
        cases = {'[checks]\nfial_on = "x"\n': 1, "[telemetry]\na = 1\n": 0}
        with TempRepo() as repo:
            repo.stage(".gitignore", ".clerk/\n")
            repo.git("commit", "-qm", "ignore")
            for (content, want), mode, form in itertools.product(
                cases.items(), ("--staged", "--worktree"), FORMATS
            ):
                with self.subTest(content=content, mode=mode, form=form):
                    _write(repo, content)
                    code, out, err = _run(repo, "check", mode, "--format", form)
                    self.assertEqual((code, err), (want, ""))
                    self.assertEqual(self._count(form, out), 1)

    def test_a_clean_worktree_is_a_valid_empty_report(self):
        with TempRepo() as repo:
            for form in ("sarif", "junit", "codequality"):
                with self.subTest(form):
                    code, out, err = _run(repo, "check", "--worktree", "--format", form)
                    self.assertEqual((code, self._count(form, out)), (0, 0))
                    self.assertEqual(err, "clerk: nothing to check in the worktree.\n")

    def _count(self, form: str, out: str) -> int:
        """How many findings a report holds, which also proves that it can be read."""
        if form == "text":
            return len(re.findall(r"(?m)^\.clerk/config\.toml \[(?:block|warn)\] not-chec", out))
        if form == "junit":
            cases = ET.fromstring(out).iter("testcase")
            return len([c for c in cases if c.get("classname") == "clerk.not-checked"])
        doc = json.loads(out)
        if form == "sarif":
            self.assertEqual(doc["version"], "2.1.0")
            return len(doc["runs"][0]["results"])
        return len(doc if form == "codequality" else doc["findings"])

    def test_a_clean_worktree_keeps_its_json_and_text(self):
        with TempRepo() as repo:
            self.assertEqual(
                _run(repo, "check", "--worktree"),
                (0, "clerk: nothing to check in the worktree.\n", ""),
            )
            doc = json.loads(_run(repo, "check", "--worktree", "--format", "json")[1])
            self.assertEqual(doc["hint"], "nothing to check in the worktree")
            self.assertEqual((doc["checks_run"], doc["commits_ahead"]), (0, 0))

    def test_no_setting_and_no_acceptance_clears_it_and_no_advice_says_so(self):
        with TempRepo() as repo:
            _write(repo, '[checks]\nnot-checked = "off"\nfial_on = "x"\n')
            code, out, _ = _run(repo, "check", "--worktree")
            self.assertEqual(code, 1)
            for advice in ("allow-secret", "can accept it", "| id:"):
                self.assertNotIn(advice, out)
            self.assertFalse(accept.acceptable("not-checked", load(repo.root)))

    def test_other_commands_say_it_and_keep_their_exit_codes(self):
        commands = (["overlap"], ["deps"], ["pre-push"], ["mutate"], ["scan"], ["merge-check"],
                    ["scan", "--base", "main"], ["coverage"])  # fmt: skip
        with TempRepo() as repo, mock.patch.object(cli.security, "scan", return_value=[]):
            plain = [_run(repo, *c)[0] for c in commands]
            repo.stage(CONFIG, "paths = 3\n")
            repo.git("commit", "-qm", "config")
            for command, code in zip(commands, plain, strict=True):
                with self.subTest(command):
                    got, _, err = _run(repo, *command)
                    self.assertEqual(got, code)
                    self.assertEqual(err.count("paths should be a section"), 1)
            doctor = "\n".join(cli.setup.doctor(repo.root))
            self.assertIn("warn paths should be a section", doctor)

    def test_every_pre_push_step_the_config_allows_can_run(self):
        with TempRepo() as repo, mock.patch.object(cli.security, "scan", return_value=[]):
            _write(repo, f"[team]\npre_push = {json.dumps(PRE_PUSH_STEPS)}\n")
            self.assertEqual(load(repo.root).problems, [])
            _run(repo, "pre-push")  # a step with no function would raise

    def test_all_fails_when_git_cannot_list_the_files(self):
        with TempRepo() as repo:
            self.assertEqual(_run(repo, "check", "--all")[0], 0)
            (repo.root / ".git/index").write_bytes(b"not an index at all, but long enough" * 4)
            for form in FORMATS:
                code, out, err = _run(repo, "check", "--all", "--format", form)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("clerk: ", err)


BROKEN = '[checks]\nfial_on = "warn"\n'
GOOD = '[checks]\nfail_on = "warn"\n'


class BranchTests(unittest.TestCase):
    """What is reported is the config the merge would leave; the base's sets the rules."""

    def _repo(self, repo: TempRepo, base: str | None) -> None:
        if base is not None:
            repo.stage(CONFIG, base)
            repo.git("commit", "-qm", "base")
        repo.git("checkout", "-qb", "work")
        repo.stage("notes.txt", "a\n")
        repo.git("commit", "-qm", "work")

    def _judged(self, repo: TempRepo) -> tuple[list[tuple[str, str]], int]:
        """(rule, severity) from `check --base main`, which the pre-push step must match."""
        code, out, _ = _run(repo, "check", "--base", "main", "--format", "json", ci=True)
        found = [(f["rule"], f["severity"]) for f in json.loads(out)["findings"]]
        step, _ = ci_step.judge(repo.root, "main", git.head(repo.root))
        self.assertEqual([(f.rule, f.severity) for f in step], found)
        return found, code

    def test_a_branch_that_breaks_the_config_is_told(self):
        with TempRepo() as repo:
            self._repo(repo, GOOD)
            repo.stage(CONFIG, BROKEN)
            repo.git("commit", "-qm", "break")
            found, code = self._judged(repo)
            told = [("policy-change", "notice"), ("protected-change", "notice")]
            self.assertEqual(sorted(found), [("not-checked", "block"), *told])
            self.assertEqual(code, 1)

    def test_a_branch_that_adds_a_broken_config_is_told(self):
        with TempRepo() as repo:
            self._repo(repo, None)
            repo.stage(CONFIG, "paths = 3\n")
            repo.git("commit", "-qm", "add")
            self.assertIn(("not-checked", "block"), self._judged(repo)[0])

    def test_a_branch_that_repairs_or_removes_the_config_only_changes_policy(self):
        told = [("protected-change", "notice"), ("policy-change", "notice")]
        for broken in (BROKEN, "[x", "paths = 3\n"):
            with self.subTest(broken), TempRepo() as repo:
                self._repo(repo, broken)
                repo.stage(CONFIG, GOOD)
                repo.git("commit", "-qm", "repair")
                self.assertEqual(self._judged(repo), (told, 0))
                repo.git("rm", "-q", CONFIG)
                repo.git("commit", "-qm", "remove")
                self.assertEqual(self._judged(repo), (told, 0))

    def test_a_branch_that_never_touched_it_is_judged_by_the_base_tip(self):
        with TempRepo() as repo:
            self._repo(repo, BROKEN)
            self.assertEqual(self._judged(repo), ([("not-checked", "block")], 1))
            self.assertIn("as committed at main", _run(repo, "check", "--base", "main")[1])
            repo.git("checkout", "-q", "main")
            repo.stage(CONFIG, GOOD)
            repo.git("commit", "-qm", "repaired on main")
            repo.git("checkout", "-q", "work")
            self.assertEqual(self._judged(repo), ([], 0))

    def test_an_uncommitted_copy_does_not_count_on_a_branch(self):
        with TempRepo() as repo:
            self._repo(repo, GOOD)
            repo.write(CONFIG, BROKEN)
            self.assertEqual(self._judged(repo), ([], 0))
            self.assertEqual(len(_findings(repo, "--worktree")), 1)

    def test_a_config_too_nested_to_read_is_no_traceback(self):
        with TempRepo() as repo:
            self._repo(repo, GOOD)
            repo.stage(CONFIG, "x = " + "[" * 20000 + "\n")
            repo.git("commit", "-qm", "deep")
            self.assertIn(("not-checked", "block"), self._judged(repo)[0])

    def test_adding_only_a_byte_order_mark_changes_no_policy(self):
        with TempRepo() as repo:
            self._repo(repo, GOOD)
            _write(repo, b"\xef\xbb\xbf" + GOOD.encode())
            repo.git("commit", "-qam", "mark")
            self.assertEqual(self._judged(repo), ([("protected-change", "notice")], 0))

    def test_the_pre_push_step_refuses_the_push(self):
        with TempRepo() as repo:
            self._repo(repo, '[team]\npre_push = ["ci"]\n')
            repo.stage(CONFIG, '[team]\npre_push = ["ci"]\ngate_timeot = 3\n')
            repo.git("commit", "-qm", "break")
            with mock.patch.object(team, "resolve_base", return_value="main"):
                code, out, _ = _run(repo, "pre-push")
            self.assertEqual(code, 1)
            self.assertIn("did you mean gate_timeout?", out)


class AgentTests(unittest.TestCase):
    def test_the_agent_is_told_once_and_stop_does_not_block(self):
        with TempRepo() as repo:
            repo.stage(CONFIG, BROKEN)
            repo.git("commit", "-qm", "config")
            repo.write("notes.txt", "a\n")
            call = {"session_id": "s", "tool_name": "Read", "tool_input": {"file_path": "a"}}
            first, second = (
                _run(repo, "hook", "post-tool", "--agent", "claude", stdin=json.dumps(call))[1]
                for _ in range(2)
            )
            self.assertIn("Tell the user", first)
            self.assertIn("did you mean fail_on?", first)
            self.assertNotIn("Tell the user", second)
            stop = _run(repo, "hook", "stop", "--agent", "claude", stdin='{"session_id": "s"}')
            self.assertEqual(stop[0], 0)
            self.assertNotIn("not-checked", stop[1] + stop[2])

    def test_a_long_list_of_problems_is_cut(self):
        with TempRepo() as repo:
            _write(repo, "".join(f"{s} = 3\n" for s in list(DEFAULTS)[:5]))
            state = hooks.SessionState(path=repo.root / "x")
            self.assertIn("; and 2 more", hooks.config_notice(load(repo.root), state))


if __name__ == "__main__":
    unittest.main()
