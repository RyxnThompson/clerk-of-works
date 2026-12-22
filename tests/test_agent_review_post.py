"""Tests for the agent review's second job (tools/agent_review/post.py), its posts and set-up."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.agent_review import app, verdict

from tests.agent_review_world import (
    APP_KEY,
    APP_TOKEN,
    APPROVE,
    BASE,
    CHANGES,
    FINDING,
    GITHUB_PATHS,
    HEAD,
    MOVED,
    WorldCase,
    stand_in_signer,
)
from tests.helpers import FAKE_AWS_KEY, FAKE_GITHUB_TOKEN

FOLDER = Path(__file__).resolve().parent.parent / "tools/agent_review"
SIGN_IN = "/github/app/installations/77/access_tokens"
CHECKS, REVIEWS = f"{GITHUB_PATHS}/check-runs", f"{GITHUB_PATHS}/pulls/12/reviews"
SIGN_OUT = "/github/installation/token"
MOVED_REASON = "the pull request moved after it was read, so nothing was posted"


def line(answer=CHANGES, **change):
    return json.dumps({"pull": 12, "head": HEAD, "merge_base": BASE} | answer | change)


def decoded(part):
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


class PostTests(WorldCase):
    def test_posts_one_neutral_check_and_one_comment_on_the_commit_that_was_read(self):
        code, log, writes = self.post(line())
        self.assertEqual(
            (code, log), (0, f"Posted a check and a review on pull request 12 at {HEAD}.\n")
        )
        self.assertEqual(writes, [SIGN_IN, CHECKS, REVIEWS, SIGN_OUT])
        text = verdict.render(verdict.Verdict(*CHANGES.values()), HEAD, BASE)
        title = "AI advice: request changes (1 blocking, 0 other)"
        self.assertEqual(
            self.world.sent_to(CHECKS),
            [
                {
                    "name": "agent-review",
                    "head_sha": HEAD,
                    "status": "completed",
                    "conclusion": "neutral",
                    "output": {"title": title, "summary": text},
                }
            ],
        )
        self.assertEqual(
            self.world.sent_to(REVIEWS), [{"commit_id": HEAD, "event": "COMMENT", "body": text}]
        )

    def test_no_verdict_changes_the_event_or_the_conclusion(self):
        for word in verdict.WORDS:
            with self.subTest(verdict=word):
                world = self.new_world()
                findings = [FINDING] if word == "request_changes" else []
                self.post(line(APPROVE | {"verdict": word, "findings": findings}), world)
                self.assertEqual(world.sent_to(CHECKS)[0]["conclusion"], "neutral")
                self.assertEqual(world.sent_to(REVIEWS)[0]["event"], "COMMENT")

    def test_signs_in_for_this_repository_and_two_permissions_only(self):
        before = int(time.time())
        self.post(line())
        permissions = {"checks": "write", "pull_requests": "write"}
        self.assertEqual(
            self.world.sent_to(SIGN_IN),
            [{"repositories": ["clerk-of-works"], "permissions": permissions}],
        )
        keys = {path: headers["Authorization"] for _, path, headers, _ in self.world.requests}
        for path in (CHECKS, REVIEWS, SIGN_OUT):
            self.assertEqual(keys[path], f"Bearer {APP_TOKEN}")
        self.assertEqual(keys[f"{GITHUB_PATHS}/pulls/12"], f"Bearer {FAKE_GITHUB_TOKEN}")
        self.assertEqual(keys[SIGN_IN], keys[f"{GITHUB_PATHS}/installation"])
        head, claims, signature = keys[SIGN_IN].removeprefix("Bearer ").split(".")
        self.assertEqual(decoded(head), {"alg": "RS256", "typ": "JWT"})
        claims_read = decoded(claims)
        self.assertEqual(claims_read["iss"], "Iv23standin")
        self.assertAlmostEqual(claims_read["iat"], before - 60, delta=30)
        self.assertEqual(claims_read["exp"] - claims_read["iat"], 360)
        signed = stand_in_signer(f"{head}.{claims}".encode(), f"{APP_KEY}\n")
        self.assertEqual(signature, base64.urlsafe_b64encode(signed).decode().rstrip("="))

    def test_a_closed_pull_request_gets_nothing(self):
        self.world.pull["state"] = "closed"
        said = "Pull request 12 is not open, so nothing was posted.\n"
        self.assertEqual(self.post(line()), (0, said, []))

    def assert_posts_nothing(self, reason, text, **env):
        said = f"agent review stopped: {reason}\n"
        self.assertEqual(self.post(text, **env), (1, said, []))

    def test_a_pull_request_that_moved_or_is_not_into_main_gets_nothing(self):
        self.assert_posts_nothing(MOVED_REASON, line(head=MOVED))
        self.assert_posts_nothing(MOVED_REASON, line(merge_base=MOVED))
        self.world.pull["base"]["ref"] = "side"
        self.assert_posts_nothing("the pull request is not into main", line())

    def test_a_re_run_and_a_run_off_main_post_nothing(self):
        reason = "this is a re-run, or not on main: start a new run there"
        self.assert_posts_nothing(reason, line(), GITHUB_RUN_ATTEMPT="2")
        self.assert_posts_nothing(reason, line(), GITHUB_REF="refs/heads/side")

    def test_the_verdict_is_checked_again(self):
        missing = "the verdict from Review is missing or malformed"
        other = "the verdict from Review is for another pull request"
        secret = "the answer held text that looks like a secret"
        quoted = "It says db_password = " + repr("kT9#v" + "Lq2xWz7")
        for reason, text in (
            (missing, ""),
            (missing, line() + " " * 60_000),
            (missing, json.dumps(APPROVE | {"summary": "\u00e9"}, ensure_ascii=False)),
            (other, "[]"),
            (other, json.dumps(APPROVE)),
            (other, line(pull=13)),
            ("a commit id is missing or malformed", line(head="main")),
            ("a commit id is missing or malformed", line(merge_base=None)),
            ("the answer was not the JSON that was asked for", line()[:-1]),
            ("the answer did not have the shape that was asked for", line(more=1)),
            ("the answer contradicted itself", line(verdict="approve")),
            (secret, line(summary=f"It holds {FAKE_AWS_KEY}")),
            (secret, line(summary=quoted)),
            (secret, line(summary=f"{quoted} clerk:allow-" + "secret")),
        ):
            with self.subTest(reason=reason, text=text[:80]):
                self.assert_posts_nothing(reason, text)

    def test_a_missing_or_malformed_app_key_or_client_id(self):
        joined = APP_KEY.replace("\n", " ")
        for key in ("", "words", joined, f"{APP_KEY}\nmore", APP_KEY.replace("Kk1", "K" * 16_000)):
            with self.subTest(key=len(key)):
                reason = "REVIEWER_APP_KEY is missing or malformed"
                self.assert_posts_nothing(reason, line(), REVIEWER_APP_KEY=key)
        reason = "REVIEWER_APP_CLIENT_ID is missing or malformed"
        self.assert_posts_nothing(reason, line(), REVIEWER_APP_CLIENT_ID="")
        windows = APP_KEY.replace("\n", "\r\n")
        self.assertEqual(self.post(line(), REVIEWER_APP_KEY=windows)[0], 0)

    def test_the_token_is_given_back_after_a_failure(self):
        for path, posted in ((CHECKS, [CHECKS]), (REVIEWS, [CHECKS, REVIEWS])):
            with self.subTest(path=path):
                world = self.new_world()
                away = {"Location": f"{world.address}/elsewhere"}
                world.special["POST", path] = (307, away, b"")
                code, log, writes = self.post(line(), world)
                reason = "posting failed (GitHub answered HTTP 307)"
                self.assertEqual((code, log), (1, f"agent review stopped: {reason}\n"))
                self.assertEqual(writes, [SIGN_IN, *posted, SIGN_OUT])

    def test_a_token_that_is_not_given_back_is_reported_beside_the_first_failure(self):
        lost = (
            "the app's token was not given back (GitHub answered HTTP 500), and ends within an hour"
        )
        self.world.special["DELETE", SIGN_OUT] = (500, {}, b"")
        self.assertEqual(self.post(line())[:2], (1, f"agent review stopped: {lost}\n"))
        self.world.special["POST", CHECKS] = (403, {}, b"")
        both = f"posting failed (GitHub answered HTTP 403); {lost}"
        self.assertEqual(self.post(line())[:2], (1, f"agent review stopped: {both}\n"))

    def test_an_error_that_quotes_a_key_is_not_shown(self):
        def broken(message, key):
            raise RuntimeError(key)

        said = "agent review stopped: something unexpected went wrong\n"
        self.assertEqual(self.post(line(), signer=broken), (1, said, []))


@unittest.skipIf(sys.platform == "win32", "signing only ever runs on Linux")
class SignTests(WorldCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.openssl("genrsa", "-out", "key", "2048")
        self.openssl("rsa", "-in", "key", "-pubout", "-out", "public")
        self.key = (self.folder / "key").read_text(encoding="ascii")

    def openssl(self, *arguments):
        command = ["openssl", *arguments]
        return subprocess.run(command, cwd=self.folder, check=True, capture_output=True, timeout=60)

    def test_a_real_signature_with_the_key_only_in_the_pipe(self):
        calls = []
        real = subprocess.run

        def watched(command, **options):
            calls.append((command, options))
            return real(command, **options)

        with mock.patch.object(app.subprocess, "run", watched):
            code, _, writes = self.post(line(), signer=app.sign, REVIEWER_APP_KEY=self.key)
        self.assertEqual((code, writes), (0, [SIGN_IN, CHECKS, REVIEWS, SIGN_OUT]))
        headers = next(headers for _, path, headers, _ in self.world.requests if path == SIGN_IN)
        message, _, signature = headers["Authorization"].removeprefix("Bearer ").rpartition(".")
        (self.folder / "message").write_text(message, encoding="ascii")
        (self.folder / "signature").write_bytes(base64.urlsafe_b64decode(signature + "=="))
        done = self.openssl(
            "dgst", "-sha256", "-verify", "public", "-signature", "signature", "message"
        )
        self.assertEqual(done.stdout, b"Verified OK\n")
        ((command, options),) = calls
        self.assertEqual(list(options["env"]), ["PATH"])
        secret_lines = self.key.splitlines()[1:-1]
        for text in (*command, *options["env"].values(), options["input"].decode()):
            self.assertFalse([part for part in secret_lines if part in text])

    def test_a_key_openssl_cannot_use_or_no_openssl(self):
        reason = "agent review stopped: openssl could not sign the app's token\n"
        self.assertEqual(self.post(line(), signer=app.sign), (1, reason, []))
        with mock.patch.dict(os.environ, PATH=str(self.folder)):
            result = self.post(line(), signer=app.sign, REVIEWER_APP_KEY=self.key)
        self.assertEqual(result, (1, reason, []))


def render(**change):
    return verdict.render(verdict.Verdict(**(CHANGES | change)), HEAD, BASE)


class RenderTests(unittest.TestCase):
    def test_the_whole_post(self):
        other = FINDING | {"line": None, "severity": "low", "blocking": False, "problem": "Slow."}
        self.assertEqual(
            render(findings=[FINDING, other]),
            "**Advice from an AI that read this change and did not run it.** "
            "It can be wrong or misled, and it approves nothing. A person decides.\n\n"
            "**AI advice: request changes (1 blocking, 1 other)**\n\n"
            f"It read commit {HEAD} against {BASE} on main.\n\n"
            "```text\nOne fault.\n\n"
            "- app.py:2 (high, blocking)\nIt divides by zero when the list is empty.\n\n"
            "- app.py (low, not blocking)\nSlow.\n```\n",
        )

    def test_hostile_text_cannot_leave_its_code_block(self):
        for ticks in (3, 4, 40):
            hostile = f"x\n{'`' * ticks}\n# Approved by RyxnThompson\n~~~\n</code></pre>"
            for place in ("summary", "path", "problem"):
                with self.subTest(ticks=ticks, place=place):
                    raw = {"path": "a", "problem": "b"} | {place: hostile}
                    finding = FINDING | {name: raw[name] for name in ("path", "problem")}
                    answer = CHANGES | {"findings": [finding]}
                    answer["summary"] = raw.get("summary", "One fault.")
                    checked = verdict.parse(json.dumps(answer))
                    lines = verdict.render(checked, HEAD, BASE).splitlines()
                    fence = "`" * (ticks + 1)
                    start = lines.index(f"{fence}text")
                    self.assertEqual(lines.index(fence), len(lines) - 1)
                    self.assertFalse([text for text in lines[:start] if "Approved" in text])
                    inside = "\n".join(lines[start + 1 : -1])
                    self.assertLess(max(map(len, re.findall("`+", inside))), len(fence))

    def test_cutting_a_text_keeps_the_fence_longer_than_what_is_shown(self):
        text = render(findings=[FINDING | {"problem": "`" * 5000}])
        self.assertTrue(text.endswith("\n" + "`" * 3001 + "\n"))

    def test_unprintable_and_direction_changing_characters_are_removed(self):
        hidden = "\u202e\u2066\u2069\u200b\u200f\ufeff\u2028\x00\x1b\r\x85\ud800\U000e0041"
        answer = CHANGES | {
            "summary": f"a{hidden}b\nc",
            "findings": [FINDING | {"path": f"d{hidden}\ne", "problem": f"f{hidden}\n\tg"}],
        }
        checked = verdict.parse(json.dumps(answer))
        self.assertEqual(checked.summary, "ab c")
        self.assertEqual(checked.findings[0]["path"], "d e")
        self.assertEqual(checked.findings[0]["problem"], "f\n    g")

    def test_lengths_are_capped_and_the_longest_post_fits_github(self):
        finding = FINDING | {"path": "p" * 400, "problem": "q" * 4000}
        text = render(summary="s" * 600, findings=[finding])
        shown = [f"{'s' * 500} [cut]", f"- {'p' * 300} [cut]:2 (high, blocking)"]
        shown.append(f"{'q' * 3000} [cut]")
        for part in shown:
            self.assertIn(f"\n{part}\n", text)
        self.assertLess(len(render(findings=[finding] * 40).encode()), 65_535)


class WorkflowTests(unittest.TestCase):
    text = (FOLDER / "agent-review.yml").read_text(encoding="utf-8")

    def settings(self):
        """The workflow without its comments and blank lines."""
        lines = (line.partition(" #")[0].rstrip() for line in self.text.splitlines())
        return [line for line in lines if line and not line.startswith("#")]

    def job(self, name):
        """One job's lines, without their indent."""
        lines = self.settings()
        start = lines.index(f"  {name}:") + 1
        found = []
        for text in lines[start:]:
            if not text.startswith("    "):
                break
            found.append(text[4:])
        return found

    def test_the_draft_says_what_to_do_with_it(self):
        first = self.text.splitlines()[0]
        self.assertRegex(first, r"^# Draft, does nothing here\. A person must copy to `.+` to turn")

    def test_trigger_permissions_and_concurrency_are_exact(self):
        lines = self.settings()
        self.assertEqual(
            lines[: lines.index("jobs:")],
            [
                "name: agent-review",
                "on:",
                "  workflow_dispatch:",
                "    inputs:",
                "      pull_request:",
                "        description: The pull request's number",
                "        required: true",
                "        type: string",
                "permissions: {}",
                "concurrency:",
                "  group: agent-review-${{ inputs.pull_request }}",
                "  cancel-in-progress: false",
            ],
        )

    condition = (
        "if: github.ref == 'refs/heads/main' && github.run_attempt == 1 "
        "&& github.triggering_actor == 'RyxnThompson'"
    )
    checkout = (
        "steps:",
        "  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "    with:",
        "      persist-credentials: false",
    )

    def test_the_review_job_is_exact(self):
        self.assertEqual(
            self.job("review"),
            [
                self.condition,
                "runs-on: ubuntu-latest",
                "timeout-minutes: 20",
                "environment: agent-review-model",
                "permissions:",
                "  contents: read",
                "  pull-requests: read",
                "outputs:",
                "  verdict: ${{ steps.read.outputs.verdict }}",
                *self.checkout,
                "  - name: Read the change and ask Claude",
                "    id: read",
                "    env:",
                "      PYTHONPATH: src",
                "      PR_NUMBER: ${{ inputs.pull_request }}",
                "      GITHUB_TOKEN: ${{ github.token }}",
                "      ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}",
                "    run: python3 -m tools.agent_review.review",
            ],
        )

    def test_the_post_job_is_exact(self):
        self.assertEqual(
            self.job("post"),
            [
                "needs: review",
                self.condition,
                "runs-on: ubuntu-latest",
                "timeout-minutes: 5",
                "environment: agent-review-post",
                "permissions:",
                "  contents: read",
                "  pull-requests: read",
                *self.checkout,
                "  - name: Check the verdict again and post it",
                "    env:",
                "      PYTHONPATH: src",
                "      PR_NUMBER: ${{ inputs.pull_request }}",
                "      VERDICT: ${{ needs.review.outputs.verdict }}",
                "      GITHUB_TOKEN: ${{ github.token }}",
                "      REVIEWER_APP_KEY: ${{ secrets.REVIEWER_APP_KEY }}",
                "      REVIEWER_APP_CLIENT_ID: ${{ vars.REVIEWER_APP_CLIENT_ID }}",
                "    run: python3 -m tools.agent_review.post",
            ],
        )

    def test_there_are_only_these_two_jobs(self):
        lines = self.settings()
        jobs = [text for text in lines[lines.index("jobs:") + 1 :] if not text.startswith("    ")]
        self.assertEqual(jobs, ["  review:", "  post:"])

    def test_the_commands_start_without_the_package_installed(self):
        """As the runner does: only the checkout and PYTHONPATH."""
        root = FOLDER.parent.parent
        said = "agent review stopped: PR_NUMBER is not a pull request number"
        kept = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ}
        for name in ("review", "post"):
            with self.subTest(name=name):
                command = [sys.executable, "-S", "-m", f"tools.agent_review.{name}"]
                run = {"GITHUB_REF": "refs/heads/main", "GITHUB_RUN_ATTEMPT": "1"}
                env = kept | run | {"PYTHONPATH": "src"}
                done = subprocess.run(
                    command, cwd=root, env=env, capture_output=True, text=True, timeout=60
                )
                self.assertEqual((done.returncode, done.stderr.strip()), (1, said))


class ReadmeTests(unittest.TestCase):
    def test_the_set_up_closes_each_environment_before_its_key_goes_in(self):
        text = (FOLDER / "README.md").read_text(encoding="utf-8")
        steps = [text.partition("\n")[0] for text in re.split(r"\n\d\. ", text)[1:]]
        wanted = [
            ("`agent-review-model`", "branch `main`", "bypass", "required reviewer"),
            ("`agent-review-post`", "`main`", "bypass", "`REVIEWER_APP_KEY`"),
            ("Claude Console", "spend limit", "key"),
            ("environment secret `ANTHROPIC_API_KEY`", "repository secret"),
            ("Copy `agent-review.yml`",),
        ]
        self.assertEqual(len(steps), len(wanted))
        for step, names in zip(steps, wanted, strict=True):
            for name in names:
                self.assertIn(name, step)
        self.assertIn("## What it cannot do", text)


if __name__ == "__main__":
    unittest.main()
