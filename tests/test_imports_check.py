import unittest

from clerk_of_works.checks import imports
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo


def _missing(repo: TempRepo, path: str, text: str) -> list[str]:
    repo.write(path, text)
    change = FileChange(path, added=list(enumerate(text.splitlines(), start=1)))
    return [f.message.split("`")[1] for f in imports.invented_imports([change], load(repo.root))]


class PythonImportTests(unittest.TestCase):
    def test_relative_imports_resolve_up_the_tree(self):
        with TempRepo() as repo:
            repo.write("pkg/__init__.py", "")
            repo.write("pkg/util.py", "")
            repo.write("pkg/sub/__init__.py", "")
            text = "from ..util import a\nfrom .missing import b\nfrom ..gone.deep import c\n"
            self.assertEqual(_missing(repo, "pkg/sub/mod.py", text), [".missing", "..gone.deep"])

    def test_from_dot_import_name_is_not_judged(self):
        with TempRepo() as repo:
            repo.write("pkg/__init__.py", "x = 1\n")
            self.assertEqual(_missing(repo, "pkg/mod.py", "from . import x\n"), [])

    def test_first_party_packages_at_root_or_under_src(self):
        with TempRepo() as repo:
            repo.write("src/service/__init__.py", "")
            repo.write("src/service/api.py", "")
            text = "import service.api\nfrom service.nope import x\nimport os, requests\n"
            self.assertEqual(_missing(repo, "src/service/main.py", text), ["service.nope"])

    def test_generated_modules_and_docstrings_are_skipped(self):
        with TempRepo() as repo:
            repo.write("app/__init__.py", "")
            text = 'from app.proto import user_pb2\n"""\nfrom app.fake import x\n"""\n'
            self.assertEqual(_missing(repo, "app/main.py", text), [])

    def test_git_ignored_build_output_is_skipped(self):
        with TempRepo() as repo:
            repo.write(".gitignore", "app/generated/\n")
            repo.write("app/__init__.py", "")
            text = "from app.generated.models import User\nfrom app.real import x\n"
            self.assertEqual(_missing(repo, "app/main.py", text), ["app.real"])


class JavaScriptImportTests(unittest.TestCase):
    def test_relative_specifiers_resolve_with_extensions_and_index(self):
        with TempRepo() as repo:
            repo.write("web/a.ts", "")
            repo.write("web/lib/index.tsx", "")
            repo.write("web/data.json", "{}")
            text = (
                'import a from "./a";\n'
                'import { b } from "./a.js";\n'
                'import lib from "./lib";\n'
                'import data from "./data.json";\n'
                'const c = require("./nope");\n'
                'const d = await import("../gone/x");\n'
                'import "./side-effect";\n'
                'import alias from "@/config";\n'
                'import React from "react";\n'
            )
            self.assertEqual(
                _missing(repo, "web/app.ts", text), ["./nope", "../gone/x", "./side-effect"]
            )

    def test_query_strings_are_ignored(self):
        with TempRepo() as repo:
            repo.write("web/logo.svg", "<svg/>")
            self.assertEqual(
                _missing(repo, "web/app.ts", 'import url from "./logo.svg?url";\n'), []
            )


if __name__ == "__main__":
    unittest.main()
