"""A stand-in GitHub and Claude on this machine, for the agent review's tests.

They are one real HTTP server on the loopback address, so redirects, slow answers and headers
go through urllib as they would live. Nothing leaves the machine and no key is real.
"""

import base64
import difflib
import hashlib
import io
import json
import socketserver
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from tools.agent_review import cli, post, review, settings

from tests.helpers import FAKE_ANTHROPIC_KEY, FAKE_GITHUB_TOKEN, PRIVATE_KEY_HEADER

REPO = "clerk-of-works-org/clerk-of-works"
HEAD, BASE, MOVED = "a" * 40, "b" * 40, "c" * 40
APP_TOKEN = "ghs_" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt3Ss2Rr1Qq0Pp9Oo8"
KEY_BODY = "MIIEstandin" + "Kk1Jj2Hh3Gg4Ff5Dd6" * 3
APP_KEY = "\n".join([PRIVATE_KEY_HEADER, KEY_BODY, PRIVATE_KEY_HEADER.replace("BEGIN", "END")])
FINDING = {
    "path": "app.py",
    "line": 2,
    "severity": "high",
    "blocking": True,
    "problem": "It divides by zero when the list is empty.",
}
APPROVE = {"verdict": "approve", "summary": "Nothing blocking found.", "findings": []}
CHANGES = {"verdict": "request_changes", "summary": "One fault.", "findings": [FINDING]}
GITHUB_PATHS = f"/github/repos/{REPO}"


def stand_in_signer(message, key):
    return b"signed by " + hashlib.sha256(key.encode() + message).digest()


def events(answer, model=settings.MODEL, stop="end_turn", end=True, block="text"):
    """Claude's streamed answer, in the order the API sends it."""
    text = answer if isinstance(answer, str) else json.dumps(answer)
    half = len(text) // 2
    parts = [
        {"type": "message_start", "message": {"model": model, "content": []}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "ping"},
        {"type": "content_block_start", "index": 1, "content_block": {"type": block, "text": ""}},
        *(
            {"type": "content_block_delta", "index": 1, "delta": {"type": f"{block}_delta", **kind}}
            for kind in ({"text": text[:half]}, {"text": text[half:]})
        ),
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": stop}},
        *([{"type": "message_stop"}] if end else []),
    ]
    return "".join(
        f"event: {part['type']}\ndata: {json.dumps(part)}\n\n" for part in parts
    ).encode()


def blob_id(content):
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


class _Handler(BaseHTTPRequestHandler):
    def _answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        self.server.world.requests.append((self.command, self.path, dict(self.headers), body))
        status, headers, content = self.server.world.answer(self.command, self.path)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        try:
            for part in [content] if isinstance(content, bytes) else content:
                self.wfile.write(part)
                self.wfile.flush()
        except OSError:  # the reader gave up, as a test of a slow answer expects
            self.close_connection = True

    do_GET = do_POST = do_DELETE = _answer

    def log_message(self, *_):
        """Print nothing."""


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False


class World:
    """One pull request, as both services see it. Tests change it, then run a job."""

    def __init__(self):
        self.old = {"app.py": ("100644", b"one\n"), "same.py": ("100644", b"untouched\n")}
        self.new = {"app.py": ("100644", b"one\ntwo\n"), "same.py": ("100644", b"untouched\n")}
        self.renames = {}
        self.pull = {
            "state": "open",
            "title": "Add two",
            "body": "It adds two.",
            "base": {"ref": "main", "repo": {"id": 1}},
            "head": {"sha": HEAD, "repo": {"id": 1}},
        }
        self.merge_base = BASE
        self.claude = events(APPROVE)
        self.special = {}  # (method, path) to a full answer, in place of the usual one
        self.edit_files = lambda files: files
        self.truncated = False
        self.requests = []
        self.env = {
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_RUN_ATTEMPT": "1",
            "PR_NUMBER": "12",
            "GITHUB_TOKEN": FAKE_GITHUB_TOKEN,
        }

    def answer(self, method, path):
        if (method, path) in self.special:
            return self.special[method, path]
        if path == "/claude":
            return 200, {"Content-Type": "text/event-stream"}, self.claude
        found = self._github(method, path.removeprefix(GITHUB_PATHS))
        if found is None:
            return 404, {}, b'{"message": "words from a server"}'
        return 200, {}, json.dumps(found).encode()

    def _github(self, method, path):
        blobs = {blob_id(content): content for _, content in self.new.values()}
        kind, _, name = path.rpartition("/")
        if (method, kind) == ("GET", "/git/blobs") and name in blobs:
            return {"content": base64.encodebytes(blobs[name]).decode(), "encoding": "base64"}
        return {
            ("GET", "/pulls/12"): self.pull,
            ("GET", f"/compare/main...{self.pull['head']['sha']}"): {
                "merge_base_commit": {"sha": self.merge_base},
                "files": self.edit_files(self._files()),
            },
            ("GET", f"/git/trees/{BASE}?recursive=1"): self._tree(self.old),
            ("GET", f"/git/trees/{HEAD}?recursive=1"): self._tree(self.new),
            ("GET", "/installation"): {"id": 77},
            ("POST", "/github/app/installations/77/access_tokens"): {"token": APP_TOKEN},
            ("POST", "/check-runs"): {"id": 1},
            ("POST", "/pulls/12/reviews"): {"id": 2},
            ("DELETE", "/github/installation/token"): {},
        }.get((method, path))

    def _tree(self, files):
        entries = [{"path": "folder", "mode": "040000", "type": "tree", "sha": "d" * 40}]
        for path, (mode, content) in files.items():
            kind = "commit" if mode == "160000" else "blob"
            entry = {"path": path, "mode": mode, "type": kind, "sha": blob_id(content)}
            entries.append(entry | ({"size": len(content)} if kind == "blob" else {}))
        return {"tree": entries, "truncated": self.truncated}

    def _files(self):
        """As compare lists them: it says nothing of modes, and leaves out an empty patch."""
        files = []
        gone = set(self.renames.values())
        for path in sorted((self.old.keys() | self.new.keys()) - gone):
            source = self.renames.get(path, path)
            before, after = self.old.get(source), self.new.get(path)
            if before == after and source == path:
                continue
            texts = [side[1].decode(errors="replace") if side else "" for side in (before, after)]
            lines = [text.splitlines() for text in texts]
            patch = list(difflib.unified_diff(*lines, lineterm=""))[2:]
            status = "modified" if before and after else "added" if after else "removed"
            entry = {
                "filename": path,
                "status": "renamed" if source != path else status,
                "sha": blob_id((after or before)[1]),
                "additions": sum(line.startswith("+") for line in patch),
                "deletions": sum(line.startswith("-") for line in patch),
            }
            entry |= {"patch": "\n".join(patch)} if patch else {}
            entry |= {"previous_filename": source} if source != path else {}
            files.append(entry)
        return files

    def sent_to(self, path):
        """The bodies sent to one address."""
        return [json.loads(body) for _, where, _, body in self.requests if where == path]


class WorldCase(unittest.TestCase):
    """Runs a job as the workflow does, and looks for every key wherever it must not be."""

    def setUp(self):
        self.world = self.new_world()

    def new_world(self):
        world = World()
        server = _Server(("127.0.0.1", 0), _Handler)
        server.world = world
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        world.address = f"http://127.0.0.1:{server.server_address[1]}"
        return world

    def run_job(self, job, env, world):
        printed = io.StringIO()
        with (
            mock.patch.object(settings, "GITHUB", f"{world.address}/github"),
            mock.patch.object(settings, "CLAUDE", f"{world.address}/claude"),
            redirect_stdout(printed),
            redirect_stderr(printed),
        ):
            # Not through os.environ: Windows takes no variable as long as a long verdict.
            code = cli.main(lambda _: job(env))
        return code, printed.getvalue()

    def review(self, world=None, **env):
        """Review's exit code, what it logged, its summary, and the verdict line it passes on."""
        world = world or self.world
        with tempfile.TemporaryDirectory() as folder:
            files = {name: Path(folder, name) for name in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT")}
            env = world.env | {"ANTHROPIC_API_KEY": FAKE_ANTHROPIC_KEY} | env
            code, log = self.run_job(
                review.run, env | {name: str(file) for name, file in files.items()}, world
            )
            summary, output = (
                file.read_text(encoding="utf-8") if file.exists() else "" for file in files.values()
            )
            self.assertLessEqual({file.name for file in Path(folder).iterdir()}, set(files))
        self.assert_no_key(world, log, summary, output)
        return code, log, summary, output.removeprefix("verdict=")

    def verdict(self, world=None, **env):
        """The verdict and summary that Review passes on."""
        code, _, _, line = self.review(world, **env)
        self.assertEqual(code, 0)
        data = json.loads(line)
        return data["verdict"], data["summary"]

    def post(self, line, world=None, signer=stand_in_signer, **env):
        """Post's exit code, what it logged, and the requests that wrote something."""
        world = world or self.world
        names = {"REVIEWER_APP_KEY": APP_KEY, "REVIEWER_APP_CLIENT_ID": "Iv23standin"}
        env = world.env | names | {"VERDICT": line} | env
        code, log = self.run_job(lambda given: post.run(given, signer), env, world)
        self.assert_no_key(world, log)
        writes = [path for method, path, _, _ in world.requests if method != "GET"]
        return code, log, writes

    def assert_no_key(self, world, *texts):
        """No key in any text or request, apart from each key's own header to its own service."""
        own = {
            FAKE_GITHUB_TOKEN: ("/github/", "Authorization"),
            FAKE_ANTHROPIC_KEY: ("/claude", "X-Api-Key"),
            APP_TOKEN: ("/github/", "Authorization"),
            KEY_BODY: ("", ""),
        }
        for key, (service, header) in own.items():
            for text in texts:
                self.assertNotIn(key, text)
            for _, path, headers, body in world.requests:
                self.assertNotIn(key, path + body)
                for name, value in headers.items():
                    if key in value:
                        self.assertEqual((name, path.startswith(service)), (header, True))
