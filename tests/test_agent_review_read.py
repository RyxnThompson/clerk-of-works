"""Tests for the agent review's first job (tools/agent_review/review.py), against stand-ins."""

import json
import subprocess
import threading
import unittest
from unittest import mock

from tools.agent_review import claude, settings, verdict

from tests.agent_review_world import (
    APPROVE,
    BASE,
    CHANGES,
    FINDING,
    GITHUB_PATHS,
    HEAD,
    WorldCase,
    blob_id,
    events,
)
from tests.helpers import FAKE_ANTHROPIC_KEY, FAKE_AWS_KEY, FAKE_GITHUB_TOKEN

PLAIN = "100644"
LF = b"\n"


class ReadTests(WorldCase):
    def test_passes_on_the_verdict_for_the_commit_it_read(self):
        self.world.claude = events(CHANGES)
        code, log, summary, line = self.review()
        self.assertEqual(code, 0)
        read = {"pull": 12, "head": HEAD, "merge_base": BASE}
        self.assertEqual(json.loads(line), read | CHANGES)
        self.assertEqual((line.count("\n"), line.isascii()), (1, True))
        self.assertEqual(
            log, f"Read pull request 12 at {HEAD}. The verdict is in this run's summary.\n"
        )
        self.assertEqual(summary, verdict.render(verdict.Verdict(*CHANGES.values()), HEAD, BASE))

    def test_reads_by_commit_and_never_asks_for_reviews_or_comments(self):
        self.review()
        blob = blob_id(b"one\ntwo\n")
        self.assertEqual(
            [(method, path) for method, path, _, _ in self.world.requests],
            [
                ("GET", f"{GITHUB_PATHS}/pulls/12"),
                ("GET", f"{GITHUB_PATHS}/compare/main...{HEAD}"),
                ("GET", f"{GITHUB_PATHS}/git/trees/{BASE}?recursive=1"),
                ("GET", f"{GITHUB_PATHS}/git/trees/{HEAD}?recursive=1"),
                ("GET", f"{GITHUB_PATHS}/git/blobs/{blob}"),
                ("POST", "/claude"),
            ],
        )

    def test_asks_once_with_no_tools_and_the_whole_change(self):
        self.world.old["gone.py"] = (PLAIN, b"old line\n")
        self.world.old["was.py"] = (PLAIN, b"a\nb\nc\n")
        self.world.new["is.py"] = (PLAIN, b"a\nb\nd\n")
        self.world.renames = {"is.py": "was.py"}
        with mock.patch.object(claude.settings, "EFFORT", "high"):
            self.review()
        (sent,) = self.world.sent_to("/claude")
        text = sent.pop("messages")[0]["content"]
        shape = {"type": "json_schema", "schema": verdict.SCHEMA}
        self.assertEqual(
            sent,
            {
                "model": "claude-fable-5-2",
                "max_tokens": 32_000,
                "stream": True,
                "system": claude.PROMPT.read_text(encoding="utf-8"),
                "output_config": {"effort": "high", "format": shape},
            },
        )
        word = text.partition("[")[2].partition("]")[0]
        self.assertRegex(word, "^[0-9a-f]{16}$")
        self.assertEqual(
            text.replace(word, "word").split("\n", 1)[1],
            "[word] title and description\nTitle: Add two\nDescription:\nIt adds two.\n"
            "[word] patch of 'app.py' (modified)\n@@ -1 +1,2 @@\n one\n+two\n"
            "[word] full text of 'app.py' (mode 100644)\none\ntwo\n\n"
            "[word] patch of 'gone.py' (removed)\n@@ -1 +0,0 @@\n-old line\n"
            "[word] patch of 'is.py' (renamed)\n@@ -1,3 +1,3 @@\n a\n b\n-c\n+d\n"
            "[word] full text of 'is.py' (mode 100644)\na\nb\nd\n\n",
        )

    def test_the_last_text_block_is_the_answer(self):
        def text(index, words):
            block = {"type": "text", "text": words}
            start = {"type": "content_block_start", "index": index, "content_block": block}
            return f"data: {json.dumps(start)}\n\n".encode()

        self.world.claude = text(2, json.dumps(CHANGES)) + events(APPROVE)
        self.assertEqual(self.verdict()[0], "request_changes")

    def test_every_object_in_the_schema_is_closed_and_complete(self):
        def objects(schema):
            if isinstance(schema, dict):
                if schema.get("type") == "object":
                    yield schema
                for value in schema.values():
                    yield from objects(value)

        found = list(objects(verdict.SCHEMA))
        self.assertEqual(len(found), 2)
        for schema in found:
            self.assertIs(schema["additionalProperties"], False)
            self.assertEqual(schema["required"], list(schema["properties"]))

    def test_a_closed_pull_request_is_read(self):
        self.world.pull["state"] = "closed"
        self.assertEqual(self.verdict(), ("approve", "Nothing blocking found."))

    def test_nothing_from_the_change_is_run_or_written_to_disk(self):
        # review() also checks that the run's own two files are the only ones.
        self.world.new["setup.py"] = (PLAIN, b"raise SystemExit('ran')\n")
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("ran something")):
            self.assertEqual(self.verdict()[0], "approve")

    def test_a_key_with_a_space_or_line_break_around_it_is_stripped(self):
        self.assertEqual(self.verdict(ANTHROPIC_API_KEY=f" {FAKE_ANTHROPIC_KEY}\n")[0], "approve")


class RefusedTests(WorldCase):
    """The job stops, so Post never starts."""

    def assert_stops(self, reason, world=None, **env):
        code, log, summary, line = self.review(world, **env)
        self.assertEqual((code, log), (1, f"agent review stopped: {reason}\n"))
        self.assertEqual((summary, line), ("", ""))

    def test_a_pull_request_not_into_main(self):
        self.world.pull["base"]["ref"] = "side"
        self.assert_stops("the pull request is not into main")

    def test_a_branch_in_another_repository_or_a_deleted_one(self):
        for repo in ({"id": 2}, None):
            with self.subTest(repo=repo):
                self.world.pull["head"]["repo"] = repo
                self.assert_stops("the pull request's branch is not in this repository")

    def test_a_re_run_and_a_run_off_main(self):
        for env in ({"GITHUB_RUN_ATTEMPT": "2"}, {"GITHUB_REF": "refs/heads/side"}):
            with self.subTest(env=env):
                self.assert_stops("this is a re-run, or not on main: start a new run there", **env)
        self.assertEqual(self.world.requests, [])

    def test_a_number_or_repository_that_is_something_else(self):
        for number in ("", "0", "012", "12/../13", "12\n", "\u0661"):
            with self.subTest(number=number):
                self.assert_stops("PR_NUMBER is not a pull request number", PR_NUMBER=number)
        self.assert_stops("GITHUB_REPOSITORY is not owner/name", GITHUB_REPOSITORY="a/b/c")
        self.assertEqual(self.world.requests, [])

    def test_a_missing_key_or_one_with_a_line_break_inside(self):
        for name, key in (
            ("ANTHROPIC_API_KEY", FAKE_ANTHROPIC_KEY),
            ("GITHUB_TOKEN", FAKE_GITHUB_TOKEN),
        ):
            for value in ("", f"{key[:20]}\n{key[20:]}", f"{key[:20]}\r{key[20:]}", f"{key}\u00e9"):
                with self.subTest(name=name, value=len(value)):
                    self.assert_stops(f"{name} is missing or malformed", **{name: value})
        self.assertEqual(self.world.requests, [])

    def test_github_failing_or_redirecting_before_the_commit_is_known(self):
        path = f"{GITHUB_PATHS}/pulls/12"
        for status in (301, 302, 307, 308, 401, 500):
            with self.subTest(status=status):
                away = {"Location": f"{self.world.address}/elsewhere"}
                self.world.special["GET", path] = (status, away, b"secret words")
                self.assert_stops(f"GitHub answered HTTP {status}")
        self.assertEqual({request[1] for request in self.world.requests}, {path})

    def test_an_answer_of_another_shape_shows_none_of_it(self):
        self.world.pull["head"] = {"sha": "words from the change"}
        self.assert_stops("something unexpected went wrong")
        self.world.pull["head"] = {"sha": "words from the change", "repo": {"id": 1}}
        self.assert_stops("a commit id is missing or malformed")


class CannotSayTests(WorldCase):
    """The change could not be shown in full, or the answer could not be used."""

    def assert_cannot_say(self, reason, world):
        code, log, summary, line = self.review(world)
        data = json.loads(line)
        self.assertEqual((code, data["verdict"], data["summary"]), (0, "cannot_say", reason))
        self.assertEqual(data["findings"], [])
        self.assertIn("**AI advice: cannot say (0 blocking, 0 other)**", summary)
        self.assertNotIn("cannot say", log)

    def check_changes(self, cases):
        """Each case edits a new world. Claude must not be asked."""
        for reason, edit in cases:
            with self.subTest(reason=reason):
                world = self.new_world()
                edit(world)
                self.assert_cannot_say(reason, world)
                self.assertEqual(world.sent_to("/claude"), [])

    def test_a_patch_is_missing_or_partial(self):
        def rename(world):
            world.old["was.py"] = world.new["is.py"] = (PLAIN, b"same\n")
            world.renames = {"is.py": "was.py"}

        def partial(world):
            world.edit_files = lambda files: [files[0] | {"additions": 9}]

        self.check_changes(
            [
                (
                    "GitHub gave no patch for a file: empty.py",
                    lambda world: world.new.update({"empty.py": (PLAIN, b"")}),
                ),
                ("GitHub gave no patch for a file: is.py", rename),
                ("GitHub gave only part of a file's patch: app.py", partial),
            ]
        )

    def test_a_file_is_not_text_or_cannot_be_read(self):
        def add(content):
            return lambda world: world.new.update({"data.bin": (PLAIN, content)})

        def unreadable(world):
            path = f"{GITHUB_PATHS}/git/blobs/{blob_id(world.new['app.py'][1])}"
            world.special["GET", path] = (502, {}, b"")

        self.check_changes(
            [
                ("a file is not text: data.bin", add(b"caf\xe9\n")),
                ("a file is not text: data.bin", add(b"a\0b\n")),
                ("a file could not be read (GitHub answered HTTP 502): app.py", unreadable),
            ]
        )

    def test_a_submodule_a_link_or_a_changed_mode(self):
        def put(side, mode, content=b"other\n"):
            return lambda world: getattr(world, side).update({"app.py": (mode, content)})

        def renamed_mode(world):
            world.old["was.py"] = (PLAIN, b"a\nb\n")
            world.new["is.py"] = ("100755", b"a\nc\n")
            world.renames = {"is.py": "was.py"}

        def deleted_link(world):
            world.old["link"] = ("120000", b"/etc/passwd")

        touches = "the change touches a submodule or a link: "
        self.check_changes(
            [
                (f"{touches}app.py", put("new", "160000")),
                (f"{touches}app.py", put("new", "120000")),
                (f"{touches}app.py", put("old", "120000")),
                (f"{touches}link", deleted_link),
                ("a file changed its mode: app.py", put("new", "100755")),
                ("a file changed its mode: app.py", put("new", "100755", b"one\n")),
                ("a file changed its mode: is.py", renamed_mode),
            ]
        )

    def test_the_list_of_files_may_be_cut_short(self):
        def truncate(world):
            world.truncated = True

        def drop(world):
            world.new["more.py"] = (PLAIN, b"more\n")
            world.edit_files = lambda files: files[:1]

        def many(world):
            world.new |= {f"{number}.py": (PLAIN, b"x\n") for number in range(299)}

        self.check_changes(
            [
                ("GitHub's list of the repository's files was cut short", truncate),
                ("GitHub's list of changed files may be cut short", drop),
                ("GitHub's list of changed files may be cut short", many),
            ]
        )

    def test_the_change_is_too_long(self):
        def add(size):
            return lambda world: world.new.update({"big.txt": (PLAIN, b"x" * size + b"\n")})

        reason = "the change is too long to send"
        # Sent twice, as a patch and in full: over in the patch, over in both, over in bytes.
        self.check_changes([(reason, add(size)) for size in (400_000, 200_000, 1_600_001)])
        self.world.new["big.txt"] = (PLAIN, b"x" * 199_000 + b"\n")
        self.assertEqual(self.verdict()[0], "approve")

    def test_a_huge_file_with_a_small_edit_is_not_even_fetched(self):
        rest = b"line\n" * 9 + b"x" * 1_600_000
        self.world.old["big.txt"] = (PLAIN, b"old\n" + rest)
        self.world.new["big.txt"] = (PLAIN, b"new\n" + rest)
        self.assert_cannot_say("the change is too long to send", self.world)
        fetched = [path for _, path, _, _ in self.world.requests if "/git/blobs/" in path]
        self.assertEqual(
            fetched, [f"{GITHUB_PATHS}/git/blobs/{blob_id(b'one' + LF + b'two' + LF)}"]
        )

    def test_a_path_that_looks_like_a_secret_is_left_out(self):
        self.world.new[f"{FAKE_AWS_KEY}.py"] = (PLAIN, b"")
        self.assert_cannot_say("GitHub gave no patch for a file", self.world)

    def test_every_answer_that_cannot_be_used(self):
        shape = "the answer did not have the shape that was asked for"
        not_json = "the answer was not the JSON that was asked for"
        against = "the answer contradicted itself"
        secret = "the answer held text that looks like a secret"
        twice = json.dumps(APPROVE)[:-1] + ', "verdict": "approve"}'
        nested = json.dumps(CHANGES).replace('"line": 2', '"line": 2, "line": 3')

        def finding(**change):
            return CHANGES | {"findings": [FINDING | change]}

        error = b'event: error\ndata: {"type": "error", "error": {"message": "words"}}\n\n'
        split = f"{FAKE_AWS_KEY[:9]}\u200b{FAKE_AWS_KEY[9:]}"
        marked = f"{FAKE_AWS_KEY} clerk:allow-" + "secret"
        cases = [
            ("another model answered", events(APPROVE, model="claude-opus-5-6")),
            ("Claude's answer was cut off", events(APPROVE, stop="max_tokens")),
            ("Claude's answer was cut off", events(APPROVE, end=False)),
            ("Claude's answer was cut off", b""),
            ("Claude refused to answer", events(APPROVE, stop="refusal")),
            ("Claude did not finish its answer", events(APPROVE, stop="tool_use")),
            ("Claude did not finish its answer", events(APPROVE, stop=None)),
            ("Claude's answer broke off with an error", events(APPROVE, end=False) + error),
            ("Claude's answer held no text", events(APPROVE, block="thinking")),
            ("an answer had an unexpected shape", b"data: not json\n\n"),
            ("an answer had an unexpected shape", b"data: \xff\n\n"),
            (not_json, events("I approve.")),
            (not_json, events("")),
            (not_json, events(json.dumps(APPROVE) + " and more")),
            (not_json, events(twice)),
            (not_json, events(nested)),
            (not_json, events("[" * 100_000)),
            (shape, events("[]")),
            (shape, events(APPROVE | {"verdict": "APPROVE"})),
            (shape, events(APPROVE | {"verdict": ["approve"]})),
            (shape, events(APPROVE | {"summary": None})),
            (shape, events(APPROVE | {"findings": {}})),
            (shape, events(APPROVE | {"findings": ["words"]})),
            (shape, events(APPROVE | {"extra": 1})),
            (shape, events({"verdict": "approve", "summary": "Fine."})),
            (shape, events(finding(extra=1))),
            (shape, events(finding(line=True))),
            (shape, events(finding(line=0))),
            (shape, events(finding(line="2"))),
            (shape, events(finding(severity="critical"))),
            (shape, events(finding(blocking="yes"))),
            (shape, events(finding(path=None))),
            (shape, events(finding(problem=1))),
            ("the answer left a text empty", events(APPROVE | {"summary": " \u202e\n"})),
            (against, events(APPROVE | {"findings": [FINDING]})),
            (against, events(CHANGES | {"findings": []})),
            (against, events(finding(blocking=False))),
            (secret, events(APPROVE | {"summary": f"It holds {FAKE_AWS_KEY}."})),
            (secret, events(finding(problem=f"It holds {split}."))),
            (secret, events(finding(problem=f"It holds {marked}."))),
            (secret, events(finding(path=FAKE_AWS_KEY))),
            ("Claude's answer was too long", events(finding(problem="word " * 12_000))),
            ("Claude's answer was too long", events(finding(problem="\u4e00" * 10_000))),
        ]
        for number, (reason, answer) in enumerate(cases):
            with self.subTest(reason=reason, number=number):
                self.world.claude = answer
                self.assert_cannot_say(reason, self.world)

    def test_a_stream_that_never_stops_growing(self):
        with mock.patch.object(settings, "MOST_STREAM", 100):
            self.assert_cannot_say("Claude's answer was too long", self.world)

    def test_claude_failing_or_redirecting_is_not_tried_again(self):
        for status in (302, 307, 308, 400, 401, 429, 500, 529):
            with self.subTest(status=status):
                world = self.new_world()
                away = {"Location": f"{world.address}/elsewhere"}
                world.special["POST", "/claude"] = (status, away, b"words from a server")
                self.assert_cannot_say(f"Claude answered HTTP {status}", world)
                asked = [request[1] for request in world.requests if "/github" not in request[1]]
                self.assertEqual(asked, ["/claude"])

    def test_a_connection_that_breaks(self):
        broken = b"ff\r\ndata: half a chu"
        self.world.special["POST", "/claude"] = (200, {"Transfer-Encoding": "chunked"}, broken)
        reason = "Claude could not be reached, or its answer could not be read"
        self.assert_cannot_say(reason, self.world)

    def test_a_late_answer_even_when_each_read_is_quick(self):
        stop = threading.Event()
        self.addCleanup(stop.set)

        def drip():
            while not stop.wait(0.02):
                yield b'data: {"type": "ping"}\n\n'

        self.world.claude = drip()
        with mock.patch.object(settings, "ANSWER_SECONDS", 0.5):
            self.assert_cannot_say("Claude took too long to answer", self.world)
        # The request is still waiting. Only a daemon thread lets the job end without it.
        others = set(threading.enumerate()) - {threading.main_thread()}
        self.assertTrue(any(thread.name.endswith("(work)") for thread in others))
        self.assertTrue(all(thread.daemon for thread in others))

    def test_a_failure_inside_the_request_shows_none_of_it(self):
        with mock.patch.object(claude, "_request", side_effect=RuntimeError(FAKE_ANTHROPIC_KEY)):
            self.assert_cannot_say("the request to Claude failed", self.world)


if __name__ == "__main__":
    unittest.main()
