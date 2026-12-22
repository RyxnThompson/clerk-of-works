"""The reader asks git about many files at once, and answers as it does one by one (#339)."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from clerk_of_works import ci_step, cli, git
from tests.helpers import TempRepo
from tests.test_worktree_reader import everything

MARK = "clerk:" + "allow-secret"
BINARY = b"\0\1\2\3\n" * 9
PATCH = (
    b"diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n\\ No newline at end of file"
)
posix_only = unittest.skipIf(os.name == "nt", "needs POSIX files")
BATCHES = (("cat-file", "--batch-check"), ("cat-file", "--batch"), ("check-attr", "--stdin"),
           ("mktree", "--missing"))  # fmt: skip


@contextlib.contextmanager
def one_by_one() -> Iterator[None]:
    """No batch gives anything, so every file is read on its own, as before #339."""
    with (
        mock.patch.object(git, "_find", lambda root, names: {}),
        mock.patch.object(git, "_compare_all", lambda root, pairs: {}),
        mock.patch.object(git, "GROUP_FILES", 1),
    ):
        yield


@contextlib.contextmanager
def groups_of(files: int) -> Iterator[None]:
    """Small groups, in which even two pairs are compared in one go."""
    with (
        mock.patch.object(git, "GROUP_FILES", files),
        mock.patch.object(git, "_FEW_PAIRS", 1),
    ):
        yield


@contextlib.contextmanager
def counted() -> Iterator[list[tuple[str, ...]]]:
    """The arguments of each git command that the reader's ``_plumb`` runs."""
    real, ran = git._plumb, []

    def plumb(root: Path, *args: str, data: bytes | None = None) -> bytes:
        ran.append(args)
        return real(root, *args, data=data)

    with mock.patch.object(git, "_plumb", plumb):
        yield ran


class BatchedTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = self.enterContext(TempRepo())

    def put(self, files: dict[str, bytes]) -> None:
        for rel, content in files.items():
            path = self.repo.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.repo.git("add", "-A", "-f")

    def commit(self, files: dict[str, bytes]) -> None:
        self.put(files)
        self.repo.git("commit", "-q", "-m", "more")

    def same(self, mode: str = "staged", root: Path | None = None) -> list[git.FileChange]:
        """The changes, once each way of reading them has given the same."""
        root, base = root or self.repo.root, "main" if mode == "base" else None
        with one_by_one():
            alone = git.collect(root, mode, base)
        with groups_of(2):
            self.assertEqual(git.collect(root, mode, base), alone)
        with groups_of(500):
            self.assertEqual(git.collect(root, mode, base), alone)
        self.assertEqual(git.collect(root, mode, base), alone)
        return alone

    def check(self, *args: str) -> str:
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            cli.main(["-C", str(self.repo.root), "check", *args])
        return said.getvalue()

    def loose(self, spec: str) -> Path:
        blob = self.repo.git("rev-parse", spec).strip()
        path = self.repo.root / ".git" / "objects" / blob[:2] / blob[2:]
        path.chmod(0o644)  # git writes it read-only, which Windows will not change
        return path


class BatchedReaderTests(BatchedTestCase):
    def awkward(self) -> None:
        """Every kind of change in one commit's worth, on the branch ``work``."""
        lines = b"".join(b"line %d\n" % n for n in range(30))
        self.commit({
            ".gitattributes": b"*.svg -diff\n*.dat diff=shown\n*.set diff\n*.raw diff=hidden\n",
            "edited.py": lines, "patch.txt": PATCH, "gone.py": b"x = 1\n", "moved.py": lines * 2,
            "empty.py": b"", "to-empty.py": b"x = 1\n", "crlf.py": b"a\r\nb\r\n",
            "zero.py": b"x = 1\n\0y = 2\n" * 40, "icon.png": BINARY, "gone.bin": BINARY + b"g",
            "p.svg": b"<svg/>\n", "q.dat": BINARY + b"q", "r.set": BINARY + b"r",
            "s.raw": BINARY + b"s", "to-link": b"target\n", "latin.py": b"caf\xe9\n",
        })  # fmt: skip
        blob = self.repo.git("hash-object", "-w", "--stdin", data="edited.py").strip()
        commit = self.repo.git("rev-parse", "HEAD").strip()
        self.repo.git("update-index", "--add", "--cacheinfo", f"120000,{blob},from-link")
        self.repo.git("update-index", "--add", "--cacheinfo", f"160000,{commit},sub")
        self.repo.git("commit", "-q", "-m", "a link and a submodule")
        self.repo.git("config", "diff.shown.binary", "false")
        self.repo.git("checkout", "-q", "-b", "work")
        for rel in ("gone.py", "gone.bin"):
            (self.repo.root / rel).unlink()
        (self.repo.root / "moved.py").rename(self.repo.root / "new name.py")
        self.put({
            "edited.py": lines.replace(b"line 7\n", b"7\n").replace(b"line 20\n", b"20\n21\n"),
            "patch.txt": PATCH + b"\n" + PATCH, "new.py": b"y = 2\n", "empty.py": b"x = 1\n",
            "to-empty.py": b"", "crlf.py": b"a\r\nc\r\n", "zero.py": b"x = 1\n\0y = 3\n" * 40,
            "icon.png": BINARY + b"i", "p.svg": b"<svg></svg>\n", "q.dat": BINARY + b"qq",
            "r.set": BINARY + b"rr", "s.raw": BINARY + b"ss", "new.bin": BINARY + b"n",
            "new name.py": lines * 2 + b"z\n", "from-link": b"a file\n", "latin.py": b"caf\xe8\n",
        })  # fmt: skip
        head = self.repo.git("rev-parse", "HEAD").strip()
        link = self.repo.git("hash-object", "-w", "--stdin", data="new.py").strip()
        self.repo.git("update-index", "--cacheinfo", f"120000,{link},to-link")
        self.repo.git("update-index", "--add", "--cacheinfo", f"160000,{head},sub")

    def test_every_kind_of_change_reads_the_same_in_each_mode(self) -> None:
        self.awkward()
        changes = {c.path: c for c in self.same()}
        names = ["crlf.py", "edited.py", "empty.py", "from-link", "gone.py", "icon.png"]
        names += ["latin.py", "new name.py", "new.bin", "new.py", "p.svg", "patch.txt"]
        names += ["q.dat", "r.set", "s.raw", "sub", "to-empty.py", "to-link", "zero.py"]
        self.assertEqual(sorted(changes), names)
        self.assertEqual(changes["edited.py"].added, [(8, "7"), (21, "20"), (22, "21")])
        self.assertEqual(changes["edited.py"].removed, ["line 7", "line 20"])
        self.assertEqual(changes["new name.py"].old_path, "moved.py")
        self.assertEqual(changes["to-link"].added, [(1, "new.py")])
        self.assertEqual([c.path for c in changes.values() if c.unchecked], [])
        self.same("worktree")
        self.repo.git("commit", "-q", "-m", "work")
        self.assertEqual({c.path: c for c in self.same("base")}, changes)

    def test_contents_that_look_like_a_patch_stay_in_their_own_file(self) -> None:
        self.commit({f"f{n}": b"%d\n" % n + PATCH for n in range(6)})
        self.put({f"f{n}": b"%d\n" % n + PATCH + b"\n" + PATCH for n in range(6)})
        lines = PATCH.decode().split("\n")
        want = [*lines[6:], *lines[:6]]  # the last line, with no line end, is the old one
        for change in self.same():
            self.assertEqual([text for _, text in change.added], want)
            self.assertEqual(change.removed, [])

    def test_a_conflict_is_reported_for_its_own_path_alone(self) -> None:
        self.commit({"both.py": b"x = 1\n", "a.py": b"1\n", "b.py": b"1\n"})
        self.repo.git("checkout", "-q", "-b", "side")
        self.commit({"both.py": b"x = 2\n"})
        self.repo.git("checkout", "-q", "main")
        self.commit({"both.py": b"x = 3\n"})
        merge = ["git", "merge", "side"]
        subprocess.run(merge, cwd=self.repo.root, capture_output=True, check=False)
        for name in ("a.py", "b.py"):
            (self.repo.root / name).write_bytes(b"2\n")
            self.repo.git("add", name)
        got = {c.path: c.unchecked for c in self.same()}
        why = "unknown-git-status: git reports status U"
        self.assertEqual(got, {"a.py": "", "b.py": "", "both.py": why})
        self.same("worktree")

    def test_501_files_are_read_with_few_processes(self) -> None:
        self.commit({f"f{n:04}.py": b"x = %d\n" % n for n in range(501)})
        self.put({f"f{n:04}.py": b"x = %d\ny = %d\n" % (n, n) for n in range(501)})
        with counted() as ran:
            began = time.perf_counter()
            changes = git.collect(self.repo.root, "staged")
            took = time.perf_counter() - began
        print(f"\nclerk: read 501 changed files in {took:.2f}s", file=sys.stderr)
        want = [(f"f{n:04}.py", [(2, f"y = {n}")], []) for n in range(501)]
        self.assertEqual([(c.path, c.added, c.removed) for c in changes], want)
        self.assertLess(len(ran), 15)

    def test_a_file_over_the_size_limit_is_a_group_of_its_own(self) -> None:
        self.commit({f"f{n}": b"%d\n" % n for n in range(6)} | {"f3": b"big\n" * 500})
        self.put({f"f{n}": b"%d\n!\n" % n for n in range(6)} | {"f3": b"big\n" * 501})
        entries = git.inventory(self.repo.root, ["diff-index", "--cached", "HEAD"])
        sizes = {e.path: 4004 if e.path == "f3" else 6 for e in entries}
        with mock.patch.object(git, "GROUP_BYTES", 1000):
            groups = [[e.path for e in g] for g in git._groups(entries, lambda e: sizes[e.path])]
            self.assertEqual(groups, [["f0", "f1", "f2"], ["f3"], ["f4", "f5"]])
            changes = self.same()
            with counted() as ran:
                git.collect(self.repo.root, "staged")
        self.assertEqual([len(c.added) for c in changes], [1, 1, 1, 1, 1, 1])
        # Two groups in a batch each. The large file's two versions are read one at a time.
        self.assertEqual(len([args for args in ran if args[:2] == BATCHES[1]]), 2)
        self.assertEqual(len([args for args in ran if args[:2] == ("cat-file", "blob")]), 2)

    def test_two_files_with_the_same_contents_have_their_own_lines(self) -> None:
        self.commit({f"f{n}": b"a\nb\n" for n in range(6)})
        self.put({f"f{n}": b"a\nc\n" for n in range(6)})
        changes = self.same()
        self.assertEqual([(c.added, c.removed) for c in changes], [([(2, "c")], ["b"])] * 6)
        changes = git.collect(self.repo.root, "staged")
        self.assertEqual(len({id(c.added) for c in changes}), 6)
        self.assertEqual(len({id(c.removed) for c in changes}), 6)

    def test_a_missing_and_a_damaged_object_are_the_only_files_not_read(self) -> None:
        self.commit({f"f{n}": b"%d\n" % n for n in range(9)})
        self.put({f"f{n}": b"%d\n!\n" % n for n in range(9)})
        self.loose(":f2").unlink()
        self.loose(":f5").write_bytes(b"junk")
        damaged = self.loose(":f7")  # a good start, so its size is known and its end is not
        damaged.write_bytes(damaged.read_bytes()[:-6])
        changes = self.same()
        self.assertEqual([c.path for c in changes], [f"f{n}" for n in range(9)])
        unread = {c.path: c.unchecked.split(":")[0] for c in changes if c.unchecked}
        self.assertEqual(unread, dict.fromkeys(("f2", "f5", "f7"), "unreadable-object"))
        self.assertEqual([c.added for c in changes if not c.unchecked], [[(2, "!")]] * 6)

    def test_an_object_of_another_kind_is_that_files_failure(self) -> None:
        self.commit({f"f{n}": b"%d\n" % n for n in range(6)})
        self.put({f"f{n}": b"%d\n!\n" % n for n in range(6)})
        real, commit = git.inventory, self.repo.git("rev-parse", "HEAD").strip()

        def swapped(root: Path, args: list[str]) -> list[git.Entry]:
            entries = real(root, args)
            entries[3] = git.Entry("M", "f3", "100644", "100644", entries[3].old_id, commit)
            return entries

        with mock.patch.object(git, "inventory", swapped):
            changes = self.same()
        self.assertEqual([c.path for c in changes if c.unchecked], ["f3"])

    def test_a_batch_that_fails_or_times_out_changes_no_answer(self) -> None:
        self.awkward()
        want, real = self.same(), git._plumb
        for start in BATCHES:
            for error in (git.GitError("no"), git.GitTimeout("late")):

                def plumb(root, *args, data=None, start=start, error=error):
                    if args[:2] == start:
                        raise error
                    return real(root, *args, data=data)

                with self.subTest(start, error=error), mock.patch.object(git, "_plumb", plumb):
                    self.assertEqual(git.collect(self.repo.root, "staged"), want)

    def test_a_batch_cut_short_is_not_believed(self) -> None:
        self.awkward()
        want, real = self.same(), git._plumb
        for start in BATCHES:

            def plumb(root, *args, data=None, start=start):
                out = real(root, *args, data=data)
                return out[: len(out) // 2] if args[:2] == start else out

            with self.subTest(start), mock.patch.object(git, "_plumb", plumb):
                self.assertEqual(git.collect(self.repo.root, "staged"), want)

    def test_settings_tied_to_names_or_order_change_nothing(self) -> None:
        braces = b"{\na\n}\n\n{\nb\n}\n\n{\nc\n}\n"
        self.commit({f"z{n}.py": braces * 5 for n in range(8)} | {"order": b"z5.py\n*1\n*0\n"})
        self.put({f"z{n}.py": braces * 2 + b"}\n{\n" * n + braces * 4 for n in range(8)})
        for setting, value in (
            ("diff.orderFile", "order"),
            ("diff.renames", "copies"),
            ("diff.algorithm", "patience"),
            ("diff.foo.xfuncname", "("),
            ("diff.foo.algorithm", "histogram"),
        ):
            self.repo.git("config", setting, value)
            for pattern in ("*", "p*", "*0*", "[0-9a-f]*", "???????*"):
                attributes = f"{pattern} diff=foo\n"
                (self.repo.root / ".gitattributes").write_text(attributes, encoding="utf-8")
                with self.subTest(setting, pattern=pattern):
                    self.same()

    def test_ctrl_c_while_the_folder_is_being_removed_still_removes_it(self) -> None:
        real, calls = shutil.rmtree, []

        def interrupted(*args: object, **options: object) -> None:
            calls.append(args)
            if len(calls) == 1:
                raise KeyboardInterrupt
            real(*args, **options)

        halfway = mock.patch.object(shutil, "rmtree", interrupted)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(tempfile, "tempdir", tmp):
            with (
                halfway,
                self.assertRaises(KeyboardInterrupt),
                git._borrowed_objects(self.repo.root),
            ):
                pass
            self.assertEqual(os.listdir(tmp), [])

    def test_a_drivers_algorithm_means_one_by_one(self) -> None:
        self.commit({f"f{n}": b"%d\n" % n for n in range(6)})
        self.put({f"f{n}": b"%d\n!\n" % n for n in range(6)})
        for setting, trees in (
            ("diff.algorithm", 1),
            ("diff.a.b.algorithm", 0),
            ("diff.b.xfuncname", 0),
            ("diff.c.funcname", 0),
        ):
            self.repo.git("config", setting, "patience")
            with self.subTest(setting), counted() as ran:
                git.collect(self.repo.root, "staged")
                self.assertEqual(len([args for args in ran if args[0] == "mktree"]), trees)
            self.repo.git("config", "--unset", setting)

    def test_a_setting_that_breaks_a_lone_comparison_still_does(self) -> None:
        """Git takes attributes for a lone blob by its id, which no name in a tree matches."""
        self.commit({f"f{n}": b"%d\n" % n for n in range(6)})
        self.put({f"f{n}": b"%d\n!\n" % n for n in range(6)})
        self.repo.git("config", "diff.foo.xfuncname", "(")
        (self.repo.root / ".gitattributes").write_text("*[a-f]* diff=foo\n", encoding="utf-8")
        self.assertEqual(
            [c.unchecked.split(":")[0] for c in self.same()], ["unreadable-object"] * 6
        )

    def test_relative_paths_in_a_subfolder_answer_as_one_by_one(self) -> None:
        self.commit({f"sub/f{n}": b"%d\n" % n for n in range(6)})
        self.put({f"sub/f{n}": b"%d\n!\n" % n for n in range(6)})
        self.repo.git("config", "diff.relative", "true")
        self.same()
        self.same(root=self.repo.root / "sub")

    def test_a_sha256_repository_reads_the_same(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo.root = Path(tmp).resolve()
            try:
                self.repo.git("init", "-q", "-b", "main", "--object-format=sha256")
            except subprocess.CalledProcessError:
                self.skipTest("this git has no SHA-256 repositories")
            self.repo.git("config", "user.email", "test@example.com")
            self.repo.git("config", "user.name", "Test")
            self.awkward()
            with counted() as ran:
                self.assertEqual([c.path for c in self.same() if c.unchecked], [])
            self.assertIn("mktree", {args[0] for args in ran})

    @posix_only
    def test_a_repository_path_with_a_colon_and_a_space_is_compared_in_one_go(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.repo.root = self.repo.root.rename(Path(tmp).resolve() / "a: b")
            self.awkward()
            with counted() as ran:
                self.same()
            with mock.patch.object(git, "_compare", side_effect=AssertionError):
                git.collect(self.repo.root, "staged")
                git.collect(self.repo.root, "worktree")
            self.assertIn("mktree", {args[0] for args in ran})
            self.repo.root.rename(self.repo._tmp.name)

    def test_nothing_is_left_behind(self) -> None:
        self.awkward()
        before = everything(self.repo.root)
        real = git._plumb
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(tempfile, "tempdir", tmp):
            for mode in ("staged", "worktree"):
                for error in (None, git.GitError("no"), KeyboardInterrupt()):

                    def plumb(root, *args, data=None, error=error):
                        if error and args[0] == "diff":  # while the trees are in use
                            raise error
                        return real(root, *args, data=data)

                    with self.subTest(mode, error=error), mock.patch.object(git, "_plumb", plumb):
                        with contextlib.suppress(KeyboardInterrupt):
                            git.collect(self.repo.root, mode)
                        self.assertEqual(os.listdir(tmp), [])
        self.assertEqual(everything(self.repo.root), before)


class OldMarkerTests(BatchedTestCase):
    """The allow markers that a binary file held before the change are not new ones."""

    def old(self, name: str, *more: str) -> bytes:
        """A binary file that nothing takes for another one, with its markers on line 10 on."""
        tail = "".join(f"k{n} = {name}  # {MARK}\n" for n in ("", *more))
        return BINARY + tail.encode()

    def markers(self, *args: str) -> str:
        """What ``clerk check`` says of added markers, the same with every batch off."""
        said = [line for line in self.check(*args).splitlines() if "marker" in line]
        with one_by_one():
            alone = [line for line in self.check(*args).splitlines() if "marker" in line]
        self.assertEqual(said, alone)
        return "\n".join(said)

    def test_changed_moved_and_deleted_binary_files_keep_their_markers(self) -> None:
        names = [f"f{n}.dat" for n in range(6)]
        self.commit({name: self.old(name) for name in names})
        self.repo.git("checkout", "-q", "-b", "work")
        (self.repo.root / "f4.dat").rename(self.repo.root / "moved.dat")
        (self.repo.root / "f5.dat").unlink()
        self.put({name: b"\0" + self.old(name) for name in names[:4]})
        self.put({"moved.dat": self.old("f4.dat") + b"z\n"})
        self.put({"notes.txt": f"k = f5.dat  # {MARK}\n".encode()})  # the deleted file's line
        kinds = {c.path: (c.binary, c.deleted, c.old_path) for c in self.same()}
        self.assertEqual(kinds["f5.dat"], (True, True, ""))
        self.assertEqual(kinds["moved.dat"], (True, False, "f4.dat"))
        for scope in ("--staged", "--worktree"):
            self.assertEqual(self.markers(scope), "")
        self.put({"f0.dat": self.old("f0.dat", "new")})
        want = "clerk: 1 secret-allow marker added, unapproved: f0.dat:11 (no pattern detected)"
        self.assertEqual(self.markers("--staged"), want)
        self.repo.git("commit", "-q", "-m", "work")
        self.assertEqual(self.markers("--base", "main"), want)
        notes: list[str] = []
        ci_step.judge(self.repo.root, "main", "HEAD", notes)
        self.assertEqual(notes, [want.removeprefix("clerk: ")])

    def test_a_file_git_no_longer_tracks_still_has_its_old_markers(self) -> None:
        self.commit({name: self.old(name) for name in ("a.dat", "b.dat", "c.dat")})
        self.repo.git("rm", "-q", "--cached", "a.dat", "b.dat")
        for name in ("a.dat", "b.dat"):
            (self.repo.root / name).write_bytes(self.old(name) + b"more\n")
        self.assertEqual(self.markers("--worktree"), "")
        self.loose("HEAD:b.dat").write_bytes(b"junk")
        self.assertIn("b.dat:10", self.markers("--worktree"))

    @posix_only
    def test_names_a_batch_cannot_carry_are_looked_up_alone(self) -> None:
        names = ["line\nbreak.dat", "return.dat\r", "a b.dat", ":(glob)x.dat"]
        self.commit({name: self.old(str(n)) for n, name in enumerate(names)})
        self.put({name: b"\0" + self.old(str(n)) for n, name in enumerate(names)})
        self.assertEqual(self.markers("--staged"), "")

    def test_a_replace_ref_cannot_make_a_new_marker_look_old(self) -> None:
        """The one answer that differs from before #339."""
        self.commit({name: BINARY + name.encode() for name in ("a.dat", "b.dat")})
        for name in ("a.dat", "b.dat"):
            shown = self.repo.root / "shown"
            shown.write_bytes(self.old(name))
            fake = self.repo.git("hash-object", "-w", "shown").strip()
            shown.unlink()
            self.repo.git("replace", self.repo.git("rev-parse", f"HEAD:{name}").strip(), fake)
        self.put({name: self.old(name) for name in ("a.dat", "b.dat")})
        none = "(no pattern detected)"
        want = f"clerk: 2 secret-allow markers added, unapproved: a.dat:10 {none}, b.dat:10 {none}"
        self.assertEqual(self.markers("--staged"), want)

    def test_an_old_file_behind_a_tag_is_found_as_one_by_one(self) -> None:
        names = ("a.dat", "b.dat")
        self.commit({name: self.old(name) for name in names})
        self.put({name: b"\0" + self.old(name) for name in names})
        changes = git.collect(self.repo.root, "staged")
        real = git._plumb

        def tagged(root: Path, *args: str, data: bytes | None = None) -> bytes:
            """Git's answer for a tree entry that names a tag of the file, not the file."""
            out = real(root, *args, data=data)
            return out.replace(b" blob ", b" tag ") if "--batch-check" in args else out

        with mock.patch.object(git, "_plumb", tagged):
            lines = git.old_marked(self.repo.root, None, changes, MARK)
        want = [[(10, f"k = {name}  # {MARK}")] for name in names]
        self.assertEqual([lines(change) for change in changes], want)

    def test_only_the_start_of_a_large_old_file_is_read(self) -> None:
        self.commit({name: self.old(name) for name in ("a.dat", "b.dat")})
        self.put({name: self.old(name) + b"z\n" for name in ("a.dat", "b.dat")})
        for limit in (50, 80, 5000):
            with self.subTest(limit), mock.patch.object(git, "RAW_LIMIT", limit):
                self.assertEqual(self.markers("--staged"), "")

    def test_old_versions_are_read_in_groups_and_new_files_cost_nothing(self) -> None:
        self.commit({f"f{n}.dat": self.old(str(n)) for n in range(9)})
        self.put({f"f{n}.dat": b"\0" + self.old(str(n)) for n in range(9)})
        self.put({f"new{n}.dat": BINARY + b"%d" % n for n in range(9)})
        changes = git.collect(self.repo.root, "staged")
        with groups_of(3), counted() as ran, mock.patch.object(git, "_blob") as alone:
            lines = git.old_marked(self.repo.root, None, changes, MARK)
        self.assertEqual([args[:2] for args in ran], [BATCHES[0], *[BATCHES[1]] * 3])
        alone.assert_not_called()
        got = [lines(change) for change in changes]
        want = [[(10, f"k = {n}  # {MARK}")] for n in range(9)]
        self.assertEqual(got, [*want, *[[]] * 9])


if __name__ == "__main__":
    unittest.main()
