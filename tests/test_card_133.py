"""The card for issue #133 (work/133/card.md), as tests. Each marked test fails today for the
reason its card line gives; the marks come off in the pull request that builds it. Clerk runs
as a separate program, from this repository's ``src``, in a repository built in a temporary
folder. Nothing here imports Clerk or the other tests, so neither can change an answer."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
until_built = unittest.expectedFailure
no_links = unittest.skipIf(os.name == "nt", "making a link needs Developer Mode on Windows")

CONFIG = ".clerk/config.toml"
RULES = "AGENTS.md"
OWNERS = "CODEOWNERS"
WORKFLOW = ".github/workflows/ci.yml"
LIST = ".clerk/local/accepted.json"
CHANGED = "protected-change"
POLICY = "policy-change"
UNCHECKED = "unchecked-commit"
MARK = "Clerk-Checked: 0.9.0"
STRICT = '[checks]\nci_fail_on = "warn"\n[team]\npre_push = ["ci"]\n'
STRICTER = STRICT.replace("[checks]\n", '[checks]\nfail_on = "warn"\n')
TRAILER = "claimed as accepted by commit trailer in "
LOCAL = "claimed as accepted by the local list "
# One file for each entry of the default list, but `.git/**`, which no commit can hold.
KINDS = (
    CONFIG,
    ".clerk/bin/hook",
    ".venv/bin/clerk",
    ".venv/Scripts/clerk",
    ".venv/Scripts/clerk.exe",
    ".husky/pre-commit",
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".kiro/hooks/a.json",
    "CLAUDE.md",
    ".kiro/steering/a.md",
    ".github/copilot-instructions.md",
    ".mcp.json",
    ".github/dependabot.yml",
    WORKFLOW,
    ".github/hooks/a.json",
    ".github/copilot/a.json",
    ".gitlab-ci.yml",
    "azure-pipelines.yml",
    "Jenkinsfile",
    ".pre-commit-config.yaml",
    OWNERS,
    ".github/CODEOWNERS",
    RULES,
    "part/AGENTS.md",
    ".clerk/local/approvals.json",
    ".clerk/local/active-task.json",
    LIST,
    ".clerk/local/caught.jsonl",
)
PRODUCTS = ("github", "gitlab", "azure", "jenkins", "bitbucket", "claude", "copilot", "kiro")
PRODUCTS += ("cursor", "anthropic", "openai")


class Repo:
    """A repository with ``policy`` on main, and a branch checked out from it."""

    def __init__(self, test: unittest.TestCase, policy: str = STRICT, **files: str) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        test.addCleanup(folder.cleanup)
        self.test, self.root = test, Path(folder.name)
        ours = ("CLERK", "GIT_", "GITHUB", "TF_BUILD", "JENKINS", "TEAMCITY", "PYTHON")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(ours) and k != "CI"}
        self.env |= {"PYTHONPATH": str(SRC), "PYTHONIOENCODING": "utf-8"}
        self.env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        self.git("init", "-q", "-b", "main")
        for name, value in (("user.name", "T"), ("user.email", "t@example.invalid")):
            self.git("config", name, value)
        self.git("config", "core.autocrlf", "false")
        self.stage(CONFIG, policy)
        self.stage(RULES, "# Rules\n\none\ntwo\nthree\nfour\n")
        self.stage(WORKFLOW, "on: push\n")
        self.stage("notes.md", "notes\n")
        for path, text in files.items():
            self.stage(path, text)
        self.commit()
        self.git("checkout", "-q", "-b", "feature")

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=self.root, env=self.env, capture_output=True, encoding="utf-8"
        )
        if done.returncode:
            raise RuntimeError(done.stderr)
        return done.stdout

    def write(self, path: str, text: str) -> None:
        where = self.root / path
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(text, encoding="utf-8", newline="\n")

    def stage(self, path: str, text: str) -> None:
        self.write(path, text)
        self.git("add", "-f", "--", path)

    def commit(self, *lines: str) -> None:
        self.git("commit", "-q", "--allow-empty", "-m", "\n".join(["change", "", *lines]))

    def clerk(self, *args: str, ci: bool = False, stdin: str = "") -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, "-m", "clerk_of_works", *args],
            cwd=self.root,
            env=self.env | ({"CI": "true"} if ci else {}),
            input=stdin,
            capture_output=True,
            encoding="utf-8",
        )
        self.test.assertNotIn("Traceback", done.stderr)
        return done.returncode, done.stdout + (done.stderr if "json" not in args else "")

    def staged(self, *args: str) -> tuple[int, str]:
        return self.clerk("check", "--staged", *args)

    def ci(self, *args: str) -> tuple[int, str]:
        return self.clerk("check", "--base", "main", *args, ci=True)

    def push(self) -> tuple[int, str]:
        head = self.git("rev-parse", "HEAD").strip()
        ref = "refs/heads/feature"
        return self.clerk("pre-push", stdin=f"{ref} {head} {ref} {'0' * 40}\n")

    def found(self, check=None) -> list[dict]:
        return json.loads((check or self.ci)("--format", "json")[1])["findings"]

    def ids(self, rule: str) -> list[tuple[str, str]]:
        return [(f["fingerprint"], f["path"]) for f in self.found() if f["rule"] == rule]

    def accept(self, route: str, rule: str) -> None:
        """The branch's own word that every finding of ``rule`` is accepted."""
        found = self.ids(rule)
        self.test.assertTrue(found, f"N3: {rule} is not reported, so nothing can be claimed")
        if route == TRAILER:
            self.commit(MARK, *(f"Clerk-Accepted: {i} {rule} {p} (self)" for i, p in found))
        else:
            entries = [{"id": i, "rule": rule, "path": p, "reason": "self"} for i, p in found]
            self.write(LIST, json.dumps(entries))


def key(found: list[dict]) -> list[tuple[str, str, str]]:
    return sorted((f["rule"], f["path"], f["severity"]) for f in found)


def lines(out: str, rule: str) -> list[str]:
    return [line for line in out.splitlines() if f"] {rule}: " in line]


class Card(unittest.TestCase):
    maxDiff = None

    def assert_named(self, line: str, repo: Repo, *paths: str, committed: bool = True) -> None:
        """Each of ``paths``, and no other, is a notice in the JSON and in the words."""
        wanted = sorted((CHANGED, path, "notice") for path in paths)
        check = repo.ci if committed else repo.staged
        found = [k for k in key(repo.found(check)) if k[0] == CHANGED]
        self.assertEqual(found, wanted, f"{line}: the JSON does not name them")
        for name, out in [("words", check()[1])] + ([("push", repo.push()[1])] * committed):
            said = sorted(text.split(" [notice] ")[0] for text in lines(out, CHANGED))
            self.assertEqual(said, sorted(paths), f"{line}: {name}: {out}")


class MustNeverHappen(Card):
    @until_built
    def test_n1_every_kind_of_protected_file_is_named(self):
        repo = Repo(self)
        for path in KINDS:
            repo.stage(path, "[]\n" if path == LIST else "# changed\n" + STRICT)
        self.assertGreater(len(KINDS), 25)  # past this many, findings are shown in groups
        self.assert_named("N1", repo, *KINDS, committed=False)
        repo.commit(MARK)
        self.assert_named("N1", repo, *KINDS)

    @until_built
    def test_n1_every_way_of_changing_one_is_named(self):
        ways = {
            "add": (lambda r: r.stage(OWNERS, "* @a\n"), [OWNERS]),
            "edit": (lambda r: r.stage(RULES, "# Rules\n\nother\n"), [RULES]),
            "delete": (lambda r: r.git("rm", "-q", RULES), [RULES]),
            "move away": (lambda r: r.git("mv", RULES, "old.md"), [RULES]),
            "move into place": (lambda r: r.git("mv", "notes.md", "CLAUDE.md"), ["CLAUDE.md"]),
            "move between": (lambda r: r.git("mv", RULES, "CLAUDE.md"), [RULES, "CLAUDE.md"]),
            "make executable": (lambda r: r.git("update-index", "--chmod=+x", RULES), [RULES]),
            "submodule above it": (
                lambda r: r.git(
                    "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},.claude"
                ),
                [".claude"],
            ),
            "other case": (lambda r: r.stage("part/agents.MD", "x\n"), ["part/agents.MD"]),
        }
        for way, (change, paths) in ways.items():
            with self.subTest(way):
                repo = Repo(self)
                change(repo)
                self.assert_named("N1", repo, *paths, committed=False)
                repo.commit(MARK)
                self.assert_named("N1", repo, *paths)

    @no_links
    @until_built
    def test_n1_a_link_in_its_place_or_above_it_is_named(self):
        # A link at .claude supplies .claude/settings.json.
        for place, target in ((RULES, "notes.md"), (".claude", "other")):
            with self.subTest(place):
                repo = Repo(self)
                repo.stage("other/settings.json", "{}\n")
                (repo.root / place).unlink(missing_ok=True)
                (repo.root / place).symlink_to(target)
                repo.git("add", "-f", place)
                self.assert_named("N1", repo, place, committed=False)
                repo.commit(MARK)
                self.assert_named("N1", repo, place)

    @until_built
    def test_n1_no_setting_switches_it_off_or_makes_it_fail(self):
        for value in ("off", "block"):
            with self.subTest(value):
                both = f'[checks]\n{CHANGED} = "{value}"\n{POLICY} = "{value}"\n'
                repo = Repo(self, STRICT.replace("[checks]\n", both))
                repo.stage(CONFIG, STRICT)
                self.assert_named("N1", repo, CONFIG, committed=False)
                repo.commit(MARK)
                self.assert_named("N1", repo, CONFIG)
                self.assertIn((POLICY, CONFIG, "notice"), key(repo.found()), "N1")
                self.assertEqual((repo.ci()[0], repo.push()[0]), (0, 0), "N2")
                for rule in (CHANGED, POLICY):
                    self.assertIn(f"{rule} is always reported, so ", repo.ci()[1], "N1")

    @until_built
    def test_n1_the_summary_for_a_pull_request_lists_it(self):
        repo = Repo(self)
        repo.stage(RULES, "# Rules\n")
        repo.commit(MARK)
        code, out = repo.clerk("task", "summary", "--base", "main", ci=True)
        self.assertEqual(code, 0, out)
        self.assertEqual([RULES in x for x in lines(out, CHANGED)], [True], f"N1: {out}")

    @until_built
    def test_n2_the_report_fails_nothing_and_refuses_nothing(self):
        for policy in (STRICT, STRICTER, STRICT.replace('"warn"', '"block"')):
            with self.subTest(policy):
                repo = Repo(self, policy)
                repo.stage(RULES, "# Rules\n")
                repo.git("rm", "-q", WORKFLOW)
                code, out = repo.staged("--strict")
                self.assertEqual((len(lines(out, CHANGED)), code), (2, 0), f"N2: commit: {out}")
                repo.commit(MARK)
                for check in (repo.ci, lambda r=repo: r.ci("--strict"), repo.push):
                    code, out = check()
                    self.assertEqual((len(lines(out, CHANGED)), code), (2, 0), f"N2: {out}")
                self.assertIn('failures="0"', repo.ci("--strict", "--format", "junit")[1], "N2")

    @until_built
    def test_n2_a_change_to_the_settings_is_not_trapped(self):
        repo = Repo(self, STRICTER)
        repo.stage(CONFIG, STRICTER + "[limits]\nchange_warn_lines = 900\n")
        repo.commit(MARK)
        for check in (repo.ci, lambda: repo.ci("--strict"), repo.push):
            code, out = check()
            self.assertEqual((len(lines(out, POLICY)), code), (1, 0), f"N2: {out}")
        self.assertEqual(
            key(repo.found()), [(POLICY, CONFIG, "notice"), (CHANGED, CONFIG, "notice")], "N2"
        )
        repo.stage(CONFIG, "# a comment\n" + STRICTER)  # changes no setting
        repo.commit(MARK)
        self.assertEqual(key(repo.found()), [(CHANGED, CONFIG, "notice")], "N2")

    def _claims(self, repo: Repo, rule: str, fails: int) -> None:
        """Each route: the same findings, level and exit code as before, shown as claimed."""
        before = key(repo.found())
        self.assertEqual((repo.ci()[0], repo.push()[0]), (fails, fails), f"N3: before: {before}")
        for route in (LOCAL, TRAILER):  # the list first: the trailer stays in the history
            with self.subTest(rule, route=route):
                repo.accept(route, rule)
                found = [f for f in repo.found() if f["rule"] == rule]
                self.assertEqual(key(repo.found()), before, f"N3: {route}changed the result")
                self.assertTrue(all(route in f["message"] for f in found), f"N3: {found}")
                for check in (repo.ci, repo.push):
                    code, out = check()
                    self.assertEqual(code, fails, f"N3: {route}changed the exit code: {out}")
                    self.assertTrue(lines(out, rule), f"N3: {out}")
                    self.assertTrue(all(route in x for x in lines(out, rule)), f"N3: {out}")
                (repo.root / LIST).unlink(missing_ok=True)

    @until_built
    def test_n3_a_claim_changes_nothing_for_a_protected_change(self):
        repo = Repo(self)
        repo.stage(RULES, "# Rules\n")
        repo.commit(MARK)
        self.assertTrue(repo.ids(CHANGED), "N3: protected-change is not reported")
        self._claims(repo, CHANGED, fails=0)

    @until_built
    def test_n3_a_claim_changes_nothing_for_a_change_to_the_settings(self):
        repo = Repo(self)
        repo.stage(CONFIG, STRICT + "[limits]\nchange_warn_lines = 900\n")
        repo.commit(MARK)
        idents = [f["fingerprint"] for f in repo.found()]
        self.assertEqual(len(set(idents)), 2, f"N3: two findings, two ids: {idents}")
        self._claims(repo, POLICY, fails=0)

    @until_built
    def test_n3_a_claim_changes_nothing_for_an_unchecked_commit(self):
        for level in ("warn", "block"):
            with self.subTest(level):
                repo = Repo(self, STRICT + f'[provenance]\nrequire_checked = "{level}"\n')
                repo.stage("notes.md", "more\n")
                repo.commit()
                self.assertEqual(key(repo.found()), [(UNCHECKED, "", level)])
                self._claims(repo, UNCHECKED, fails=1)

    @until_built
    def test_n4_the_explanation_says_what_it_cannot_do_and_names_no_product(self):
        code, out = Repo(self).clerk("explain", CHANGED)
        self.assertEqual(code, 0, f"N4: {out}")
        said = " ".join(out.split())
        for words in ("fails no check and refuses no push", "can hide this report"):
            self.assertIn(words, said, "N4")
        repo = Repo(self)
        repo.stage(RULES, "# Rules\n")
        said += " ".join(f["message"] + f["fix"] for f in repo.found(repo.staged))
        self.assertEqual([p for p in PRODUCTS if p in said.lower()], [], f"N4: {said}")

    # The next four are the challenger's, from the review of 23 December.
    @until_built
    def test_n3_the_summary_for_a_pull_request_shows_a_claim_as_a_claim(self):
        repo = Repo(self)
        repo.stage(RULES, "# Rules\n")
        repo.stage("app/pay.py", "def pay(amount):\n    print(amount)\n    return amount\n")
        repo.commit(MARK)
        repo.accept(TRAILER, CHANGED)
        repo.accept(TRAILER, "debug-statements")
        code, out = repo.clerk("task", "summary", "--base", "main", ci=True)
        self.assertEqual(code, 0, out)
        said = lines(out, CHANGED)
        self.assertEqual([TRAILER in x and RULES in x for x in said], [True], f"N3: {out}")
        rest = out.replace(TRAILER, "")
        self.assertEqual(rest.count("accepted by commit trailer in "), 1, f"N3: {out}")
        # A claim on a finding that is not a notice is listed too.
        repo = Repo(self, STRICT + '[provenance]\nrequire_checked = "warn"\n')
        repo.stage("notes.md", "more\n")
        repo.commit()
        repo.accept(TRAILER, UNCHECKED)
        code, out = repo.clerk("task", "summary", "--base", "main", ci=True)
        said = lines(out, UNCHECKED)
        self.assertEqual([TRAILER in x for x in said], [True], f"N3: {out}")

    @until_built
    def test_n2_every_format_carries_it_at_a_level_that_fails_nothing(self):
        repo = Repo(self)
        repo.stage(CONFIG, STRICT + "[limits]\nchange_warn_lines = 900\n")
        repo.commit(MARK)
        code, out = repo.ci("--strict", "--format", "sarif")
        results = json.loads(out)["runs"][0]["results"]
        levels = sorted((r["ruleId"], r["level"]) for r in results)
        self.assertEqual(levels, [(POLICY, "note"), (CHANGED, "note")], "N2: sarif")
        self.assertEqual(code, 0, "N2: sarif")
        code, out = repo.ci("--strict", "--format", "codequality")
        found = sorted((i["check_name"], i["severity"]) for i in json.loads(out))
        self.assertEqual(found, [(POLICY, "info"), (CHANGED, "info")], "N2: code quality")
        self.assertEqual(code, 0, "N2: code quality")

    @until_built
    def test_n4_no_words_send_a_person_to_an_acceptance_that_is_refused(self):
        said = ""
        for rule in (CHANGED, POLICY):
            code, out = Repo(self).clerk("explain", rule)
            self.assertEqual(code, 0, f"N4: {out}")
            said += " ".join(out.split()) + " "
        repo = Repo(self)
        repo.stage(CONFIG, STRICT + "[limits]\nchange_warn_lines = 900\n")
        repo.stage(".gitattributes", "app/pay.py -diff\n")
        repo.stage(LIST, "[]\n")
        repo.git("mv", RULES, "old.md")
        repo.commit(MARK)
        found = [f for f in repo.found() if f["rule"] in (CHANGED, POLICY)]
        self.assertEqual(len(found), 6, f"N4: {key(found)}")
        said += " ".join(f["message"] + " " + f["fix"] for f in found)
        self.assertNotIn("clerk accept", said, "N4")
        self.assertNotIn("[accepted]", said, "N4")
        self.assertEqual([p for p in PRODUCTS if p in said.lower()], [], f"N4: {said}")

    @until_built
    def test_s4_an_agent_that_stops_is_not_told_under_a_second_name(self):
        repo = Repo(self)
        call = {"session_id": "s1", "cwd": str(repo.root)}
        tool = call | {"tool_name": "Bash", "tool_input": {"command": "python3 step.py"}}

        def hook(event: str, payload: dict) -> str:
            return repo.clerk("hook", event, "--agent", "claude", stdin=json.dumps(payload))[1]

        hook("pre-tool", tool)
        repo.write(RULES, "# Rules\n\nother\n")
        after = hook("post-tool", tool)
        self.assertIn("protected-paths", after, "S4: the report of #335 is gone")
        stops = hook("stop", call) + hook("stop", call)
        self.assertNotIn(CHANGED, after + stops, "S4: told twice, under two names")
        self.assertTrue(lines(repo.clerk("check", "--worktree")[1], CHANGED), "S4")


class NowAndAfter(Card):
    @until_built
    def test_e1_three_files_and_a_typed_line(self):
        repo = Repo(self, **{OWNERS: "* @a\n"})
        repo.stage(RULES, "# Rules\n")
        repo.stage(OWNERS, "* @b\n")
        repo.stage(WORKFLOW, "on: pull_request\n")
        repo.commit(MARK)
        self.assert_named("E1", repo, RULES, OWNERS, WORKFLOW)
        code, out = repo.ci()
        self.assertEqual(code, 0, out)
        self.assertIn("clerk: 0 blocking, 0 warnings, 3 to review (3 files, ", out, "E1")

    @until_built
    def test_e2_the_words_ryan_sees_for_a_change_to_the_settings(self):
        policy = "# a\n# b\n# c\n\n[limits]\nchange_warn_lines = 800\n" + STRICT
        repo = Repo(self, policy)
        repo.stage(CONFIG, policy.replace("800", "900"))
        repo.commit(MARK)
        fix = " | fix: a person reviews this change before it is merged"
        code, out = repo.ci()
        self.assertEqual(
            out.splitlines()[:3],
            [
                f"{CONFIG} [notice] {CHANGED}: changes this file, which can change how work is"
                f" checked or what agents are told{fix}",
                f"{CONFIG}:6 [notice] {POLICY}: branch changes its own clerk policy"
                f" (limits.change_warn_lines: 800 to 900); it is judged by the base's{fix}",
                "clerk: 0 blocking, 0 warnings, 2 to review (1 file, 1 added line)",
            ],
            "E2",
        )
        self.assertEqual(code, 0, f"E2: {out}")

    @until_built
    def test_e3_hidden_lines_and_a_committed_list_are_told_and_still_judged(self):
        code = "def pay(amount):\n    print(amount)\n    return amount\n"
        repo = Repo(self)
        repo.stage(".gitattributes", "app/pay.py -diff\n")
        repo.commit(MARK)
        self.assertEqual(key(repo.found()), [(POLICY, ".gitattributes", "notice")], "E3")
        self.assertEqual((repo.ci()[0], repo.push()[0]), (0, 0), "E3")
        repo.stage("app/pay.py", code)
        repo.commit(MARK)
        bad = [f for f in repo.found() if f["rule"] == "debug-statements"]
        entry = {"id": bad[0]["fingerprint"], "rule": bad[0]["rule"], "path": bad[0]["path"]}
        repo.stage(LIST, json.dumps([entry]))
        repo.commit(MARK)
        found = key(repo.found())
        for wanted in ((POLICY, LIST), (CHANGED, LIST)):
            self.assertIn((*wanted, "notice"), found, "E3")
        self.assertIn(("debug-statements", "app/pay.py", "warn"), found, "E3")
        self.assertEqual(repo.ci()[0], 1, "E3: the list the branch committed counted")

    @until_built
    def test_d2_a_path_on_the_second_list_is_named(self):
        repo = Repo(self, STRICT + '[paths]\nreported = ["pyproject.toml", "tools/**"]\n')
        repo.stage("pyproject.toml", "[project]\n")
        repo.stage("tools/a.toml", "x = 1\n")
        repo.commit(MARK)
        self.assert_named("Decision 2", repo, "pyproject.toml", "tools/a.toml")
        self.assertEqual(repo.ci()[0], 0, "Decision 2")

    # The challenger's.
    @until_built
    def test_d2_a_branch_cannot_take_a_path_off_either_list(self):
        lists = '[paths]\nreported = ["pyproject.toml"]\nprotected = ["deploy/**"]\n'
        repo = Repo(self, STRICT + lists)
        repo.stage(CONFIG, STRICT)  # the branch empties both lists, then changes what was on them
        repo.stage("pyproject.toml", "[project]\n")
        repo.stage("deploy/run.sh", "true\n")
        repo.commit(MARK)
        self.assert_named("Decision 2", repo, CONFIG, "pyproject.toml", "deploy/run.sh")


class MustStay(Card):
    def test_s1_an_ordinary_change_is_quiet(self):
        repo = Repo(self)
        repo.stage("docs/AGENTS.md.txt", "x\n")
        repo.stage("notes.md", "more\n")
        self.assertEqual((repo.found(repo.staged), repo.staged()[0]), ([], 0))
        repo.commit(MARK)
        self.assertEqual((repo.found(), repo.ci()[0], repo.push()[0]), ([], 0, 0))
        repo.stage(RULES, "# Rules\n")  # changed, then changed back: no change is left
        repo.commit(MARK)
        repo.git("checkout", "-q", "main", "--", RULES)
        repo.commit(MARK)
        self.assertEqual((repo.found(), repo.ci()[0]), ([], 0))

    def test_s2_a_secret_or_a_forbidden_file_is_cleared_by_no_route(self):
        made_up = 'KEY = "AKIA' + 'Q7RZ3MXK2LPV9NWT"\n'  # opens nothing: only its shape counts
        for rule, path, text in (
            ("secrets", "app.cfg", made_up),
            ("forbidden-files", ".env", "MODE=live\n"),
        ):
            repo = Repo(self)
            repo.stage(path, text)
            repo.commit(MARK)
            for route in (LOCAL, TRAILER, "committed list"):
                with self.subTest(rule, route=route):
                    repo.accept(route, rule)
                    if route == "committed list":
                        repo.git("add", "-f", LIST)
                        repo.commit(MARK)
                    self.assertIn((rule, path, "block"), key(repo.found()))
                    code, out = repo.push()
                    self.assertEqual((repo.ci()[0], code), (1, 1))
                    self.assertIn(f"[block] {rule}: ", out)

    def test_s3_another_rule_is_accepted_and_a_broken_config_fails_as_today(self):
        repo = Repo(self)
        repo.stage("app/pay.py", "def pay(amount):\n    print(amount)\n    return amount\n")
        repo.stage("tests/test_pay.py", "from app.pay import pay\n\nassert pay(3) == 3\n")
        repo.commit(MARK)
        self.assertEqual(repo.ci()[0], 1)
        repo.accept(TRAILER, "debug-statements")
        self.assertIn(("debug-statements", "app/pay.py", "accepted"), key(repo.found()))
        self.assertEqual((repo.ci()[0], repo.push()[0]), (0, 0))
        repo = Repo(self)
        repo.stage(CONFIG, "[checks\n")
        repo.commit(MARK)
        self.assertIn(("not-checked", CONFIG, "block"), key(repo.found()))
        self.assertEqual(repo.ci()[0], 1)

    def test_s4_an_audit_and_clerks_own_records_are_not_named(self):
        # Passes today because nothing is ever named; proves something once it is built.
        repo = Repo(self)
        repo.stage("app/pay.py", "def pay(amount):\n    print(amount)\n    return amount\n")
        repo.staged()
        self.assertTrue(list((repo.root / ".clerk/local").glob("caught*")), "no log to test with")
        for args in (("--all",), ("--worktree",)):
            code, out = repo.clerk("check", *args, "--full")
            self.assertEqual(lines(out, CHANGED), [], (args, code))

    @until_built
    def test_s4_an_audit_skips_it_and_the_catch_log_leaves_it_out(self):
        repo = Repo(self)
        repo.stage(RULES, "# Rules\n")
        self.assertEqual(len(lines(repo.staged()[1], CHANGED)), 1, "S4")
        self.assertNotIn(CHANGED, repo.clerk("caught")[1], "S4")
        out = repo.clerk("check", "--all", "--verbose")[1]
        self.assertIn(f"{CHANGED} (not applicable in audit mode)", out, "S4")

    # The challenger's.
    def test_s1_what_main_changed_is_not_laid_at_the_branch(self):
        repo = Repo(self)
        repo.stage("notes.md", "more\n")
        repo.commit(MARK)
        repo.git("checkout", "-q", "main")
        repo.stage(RULES, "# Rules\n\nnew on main\n")
        repo.stage(WORKFLOW, "on: pull_request\n")
        repo.stage(CONFIG, STRICT + "[limits]\nchange_warn_lines = 900\n")
        repo.commit(MARK)
        repo.git("checkout", "-q", "feature")
        self.assertEqual((repo.found(), repo.ci()[0]), ([], 0), "S1: behind main")
        repo.git("merge", "-q", "--no-edit", "main")
        self.assertEqual((repo.found(), repo.ci()[0], repo.push()[0]), ([], 0, 0), "S1: merged")


if __name__ == "__main__":
    unittest.main()
