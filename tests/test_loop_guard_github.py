"""Tests for the loop guard's GitHub layer (guard.py and cli.py) and its draft workflow."""

import io
import json
import re
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from http import HTTPStatus
from unittest import mock

from tools.loop_guard import cli, guard, rules

from tests.test_loop_guard_rules import (
    CONFIG,
    HEAD,
    REPO,
    ROOT,
    main_has_not_moved,
    report_body,
    review_body,
)

BOT = "github-actions[bot]"
FOLDER = ROOT / "tools/loop_guard"
GREEN = {"name": "test", "status": "completed", "conclusion": "success"}
REQUIRED = [GREEN | {"name": name} for name in CONFIG.required_checks]


def http_error(code):
    """An HTTPError is an open file. Close it in the test, or its clean-up warning is printed
    in the middle of whichever test runs when Python gets to it."""
    return urllib.error.HTTPError("u", code, HTTPStatus(code).phrase, {}, None)


def comment(number, body, login="ryxn-agent", issue=500):
    url = f"https://api.github.com/repos/{REPO}/issues/{issue}"
    return {
        "id": number,
        "user": {"login": login},
        "created_at": "2026-12-22T09:00:00Z",
        "body": body,
        "issue_url": url,
    }


def review(body, commit=HEAD, at="2026-12-22T10:00:00Z"):
    return {
        "user": {"login": "ryxn-agent"},
        "state": "COMMENTED",
        "submitted_at": at,
        "commit_id": commit,
        "body": body,
    }


class FakeGitHub(guard.GitHub):
    """Answers reads from memory and records every write."""

    def __init__(self, reviews=(), comments=(), labels=(), checks=REQUIRED, body=None):
        super().__init__(REPO, "")
        self.writes = []
        self.pull = {
            "number": 500,
            "user": {"login": "ryxn-agent"},
            "created_at": "2026-12-22T08:00:00Z",
            "head": {"sha": HEAD},
            "base": {"ref": "main", "repo": {"default_branch": "main"}},
            "labels": [{"name": name} for name in labels],
            "body": report_body() if body is None else body,
        }
        brief = comment(900, "**Brief `brief-264-engineer-r0`** do it", issue=264)
        self.answers = {
            "pulls/500": self.pull,
            "issues/comments/900": brief,
            "pulls/500/reviews": list(reviews),
            "issues/500/comments": list(comments),
            f"commits/{HEAD}/check-runs": list(checks),
        }

    def call(self, method, path, payload=None):
        if method != "GET":
            self.writes.append((method, path, payload))
            return None
        if path.startswith(("git/ref/", "compare/")):
            return main_has_not_moved(path)
        name, _, query = path.partition("?")
        if name not in self.answers:
            self.missing = http_error(404)  # the guard closes it
            raise self.missing
        answer = self.answers[name]
        if not query:
            return answer
        page = int(query.rpartition("=")[2])
        items = answer[(page - 1) * 100 : page * 100]
        return {"check_runs": items} if name.endswith("check-runs") else items


def run(github, dry_run=False):
    return guard.run(github, 500, CONFIG, dry_run)


class RunTests(unittest.TestCase):
    def test_flat_series_sets_labels_and_posts_one_comment(self):
        github = FakeGitHub(
            [review(review_body(blocking="1"), "b" * 40), review(review_body(blocking="1"))],
            labels=["loop", "loop:round-1", "loop:ready", "loop:round-table"],
        )
        run(github)
        text = rules.Decision(
            frozenset(), (rules.NOT_FALLING.format(before=1, after=1),), ()
        ).comment
        self.assertEqual(
            github.writes,
            [
                ("POST", "issues/500/labels", {"labels": ["loop:not-converging", "loop:round-2"]}),
                ("DELETE", "issues/500/labels/loop%3Aready", None),
                ("DELETE", "issues/500/labels/loop%3Around-1", None),
                ("POST", "issues/500/comments", {"body": text}),
            ],
        )

    def test_dry_run_writes_nothing(self):
        github = FakeGitHub([review("no block")])
        output = run(github, dry_run=True)
        self.assertEqual(github.writes, [])
        self.assertIn("add labels: loop:not-converging\n", output)

    def test_second_run_with_the_same_result_writes_nothing(self):
        first = FakeGitHub([review("no block")])
        run(first)
        body = first.writes[-1][2]["body"]
        again = FakeGitHub(
            [review("no block")], [comment(1, body, BOT)], labels=["loop:not-converging"]
        )
        run(again)
        self.assertEqual(again.writes, [])

    def test_changed_result_edits_the_guards_own_comment(self):
        old = comment(7, rules.render("old"), BOT)
        github = FakeGitHub([review(review_body("ready", "0"))], [old])
        run(github)
        self.assertEqual(
            github.writes,
            [
                ("POST", "issues/500/labels", {"labels": ["loop:ready"]}),
                ("PATCH", "issues/comments/7", {"body": rules.render(rules.CLEARED)}),
            ],
        )

    def test_someone_elses_comment_with_the_marker_is_never_edited(self):
        github = FakeGitHub([review("no block")], [comment(7, rules.render("mine"), "stranger")])
        run(github)
        self.assertEqual([write[0] for write in github.writes], ["POST", "POST"])

    def test_escalated_label_is_never_removed(self):
        github = FakeGitHub(labels=["loop:escalated"])
        run(github)
        self.assertEqual(github.writes, [])

    def test_missing_brief_comment_escalates(self):
        github = FakeGitHub()
        del github.answers["issues/comments/900"]
        run(github)
        self.assertEqual(github.writes[0][2], {"labels": ["loop:escalated"]})
        self.assertTrue(github.missing.closed)

    def test_push_after_a_ready_review_takes_the_label_off(self):
        github = FakeGitHub([review(review_body("ready", "0"))], labels=["loop:ready"])
        run(github)
        self.assertEqual(github.writes, [])
        github.pull["head"]["sha"] = "c" * 40
        github.answers[f"commits/{'c' * 40}/check-runs"] = REQUIRED
        run(github)
        self.assertEqual(github.writes, [("DELETE", "issues/500/labels/loop%3Aready", None)])

    def test_other_errors_reading_the_brief_are_not_a_missing_comment(self):
        with (
            http_error(500) as error,
            mock.patch.object(FakeGitHub, "call", side_effect=error),
            self.assertRaises(urllib.error.HTTPError),
        ):
            FakeGitHub().find_comment(900)

    def test_reads_every_page_of_reviews(self):
        replies = [review("") for _ in range(100)]
        github = FakeGitHub([*replies, review("no block", at="2026-12-22T11:00:00Z")])
        run(github)
        self.assertEqual(github.writes[0][2], {"labels": ["loop:not-converging"]})


class CiGreenTests(unittest.TestCase):
    def check(self, checks, required, green):
        with self.subTest(checks=checks, required=required):
            self.assertEqual(guard.ci_green(checks, CONFIG.own_check, required), green)

    def test_only_finished_passing_checks_are_green(self):
        own = {"name": "loop-guard", "status": "in_progress", "conclusion": None}
        skipped, neutral = (GREEN | {"conclusion": end} for end in ("skipped", "neutral"))
        for checks, green in (
            ([], False),
            ([own], False),
            ([GREEN, own], True),
            ([GREEN, skipped, neutral], True),
            ([skipped], False),
            ([neutral, skipped], False),
            ([GREEN, GREEN | {"conclusion": "failure"}], False),
            ([GREEN, GREEN | {"conclusion": "cancelled"}], False),
            ([GREEN, {"name": "slow", "status": "queued", "conclusion": None}], False),
        ):
            self.check(checks, [], green)

    def test_every_required_check_must_have_passed(self):
        codeql = GREEN | {"name": "CodeQL"}
        self.check([codeql], ["CodeQL", "test"], False)  # the test job is not listed yet
        self.check([codeql, GREEN | {"conclusion": "skipped"}], ["CodeQL", "test"], False)
        self.check([codeql, GREEN], ["CodeQL", "test"], True)

    def test_required_checks_are_mains(self):
        names = ["test (3.11)", "test (3.12)", "test (3.13)", "windows", "clerk", "workflows"]
        self.assertEqual(CONFIG.required_checks, [*names, "CodeQL", "links"])


class HttpTests(unittest.TestCase):
    def test_request_carries_the_token_and_payload(self):
        answer = mock.MagicMock()
        answer.__enter__.return_value = answer
        answer.read.return_value = b'{"ok": true}'
        answer.url = f"https://api.github.com/repos/{REPO}/issues/5/labels"
        with mock.patch("urllib.request.urlopen", return_value=answer) as urlopen:
            result = guard.GitHub(REPO, "fake").call("POST", "issues/5/labels", {"labels": []})
        request = urlopen.call_args.args[0]
        self.assertEqual(result, {"ok": True})
        self.assertEqual((request.get_method(), request.full_url), ("POST", answer.url))
        self.assertEqual(request.get_header("Authorization"), "Bearer fake")
        self.assertEqual(json.loads(request.data), {"labels": []})
        self.assertEqual(urlopen.call_args.kwargs, {"timeout": guard.TIMEOUT})

    def test_redirected_write_is_an_error(self):
        # urllib turns a redirected POST into a GET, so the write would silently not happen.
        answer = mock.MagicMock()
        answer.__enter__.return_value = answer
        answer.url = "https://api.github.com/repositories/1/issues/5/labels"
        with (
            mock.patch("urllib.request.urlopen", return_value=answer),
            self.assertRaises(urllib.error.URLError),
        ):
            guard.GitHub(REPO, "fake").call("POST", "issues/5/labels", {})


class MainTests(unittest.TestCase):
    def main(self, github, *arguments):
        environ = {"GITHUB_REPOSITORY": REPO, "PR_NUMBER": "500"}
        with (
            mock.patch.dict("os.environ", environ, clear=True),
            mock.patch.object(guard, "GitHub", return_value=github),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as errors,
        ):
            return cli.main(list(arguments)), errors.getvalue()

    def test_a_problem_on_the_pull_request_does_not_fail_the_check(self):
        github = FakeGitHub([review("no block")])
        self.assertEqual(self.main(github), (0, ""))
        self.assertEqual(len(github.writes), 2)

    def test_dry_run_flag(self):
        github = FakeGitHub([review("no block")])
        self.assertEqual(self.main(github, "--dry-run"), (0, ""))
        self.assertEqual(github.writes, [])

    def test_missing_pull_request_number_is_a_usage_error(self):
        with (
            mock.patch.dict("os.environ", {}, clear=True),
            redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit) as stopped,
        ):
            cli.main([])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("give --pull and --repository", errors.getvalue())

    def test_read_only_token_fails_visibly(self):
        github = FakeGitHub([review("no block")])
        refuse = http_error(403)
        self.addCleanup(refuse.close)
        read = github.call

        def call(method, path, payload=None):
            if method != "GET":
                raise refuse
            return read(method, path, payload)

        github.call = call
        code, errors = self.main(github)
        self.assertEqual(code, 1)
        self.assertEqual(
            errors,
            "loop guard could not finish: HTTP Error 403: Forbidden. Labels and comments on this "
            "pull request may be out of date. A pull request from a fork has a read-only token.\n",
        )


class WorkflowDraftTests(unittest.TestCase):
    """The draft a person copies to .github/workflows/."""

    text = (FOLDER / "loop-guard.yml").read_text(encoding="utf-8")

    def test_header_says_where_to_copy_it(self):
        first = self.text.splitlines()[0]
        self.assertIn("copy to `.github/workflows/loop-guard.yml`", first)

    def test_runs_the_default_branch_and_keeps_no_credentials(self):
        refs = re.findall(r"^\s+ref: (.+)$", self.text, re.MULTILINE)
        self.assertEqual(refs, ["${{ github.event.repository.default_branch }}"])
        self.assertIn("persist-credentials: false", self.text)

    def settings(self):
        """The workflow without its comments and blank lines."""
        lines = (line.partition(" #")[0].rstrip() for line in self.text.splitlines())
        return [line for line in lines if line and not line.startswith("#")]

    def test_triggers_permissions_and_condition_are_exact(self):
        settings = self.settings()
        event = "github.event"
        self.assertEqual(
            settings[1:20],
            [
                "on:",
                "  pull_request_review:",
                "    types: [submitted, edited, dismissed]",
                "  pull_request:",
                "    types: [opened, edited, synchronize, reopened]",
                "permissions: {}",
                "concurrency:",
                "  group: loop-guard-${{ github.event.pull_request.number }}",
                "  cancel-in-progress: false",
                "jobs:",
                "  loop-guard:",
                f"    if: {event}.pull_request.base.ref == {event}.repository.default_branch",
                "    runs-on: ubuntu-latest",
                "    timeout-minutes: 5",
                "    permissions:",
                "      pull-requests: write",
                "      issues: write",
                "      contents: read",
                "      checks: read",
            ],
        )
        self.assertEqual(settings[20], "    steps:")

    def test_scripts_contain_no_event_values(self):
        scripts = re.findall(r"^\s+(?:- )?run: (.+)$", self.text, re.MULTILINE)
        self.assertEqual(scripts, ["python3 -m tools.loop_guard.cli"])

    def test_job_name_matches_the_check_the_guard_ignores(self):
        self.assertIn(f"\njobs:\n  {CONFIG.own_check}:\n", self.text)


if __name__ == "__main__":
    unittest.main()
