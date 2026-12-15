"""Code quality checks work the same in every common language, not just Python."""

import json
import unittest

from clerk_of_works import code
from clerk_of_works.checks import imports, shape
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

SAMPLES = {
    "a.ts": """import { x } from "./x";
// a comment with { brace
export const handler = async (event: Event, ctx: Ctx): Promise<void> => {
  if (event.a && event.b) {
    for (const i of items) {
      if (i > 2) { console.log("}") }
    }
  } else if (y) {
    return /[{]/.test(s) ? 1 : 2;
  }
};
class Service {
  private async load(id: string, opts = { a: 1 }): Promise<User> {
    return fetch(`/u/${id}`).then((r) => { return r.json(); });
  }
}
""",
    "A.java": """package uk.gov.app;
public class A {
    @Override
    public <T> List<T> map(Function<T, R> f, int a) throws IOException {
        try (var r = open()) {
            if (a > 1) { return null; }
        } catch (Exception e) {
            log(e);
        }
        return new ArrayList<>() {{ add(1); }};
    }
    record P(int x, int y) { }
}
""",
    "m.go": """package main
func (s *Server) Handle(w http.ResponseWriter, r *http.Request) (int, error) {
\tif err := f(); err != nil {
\t\tfor _, x := range xs {
\t\t\tgo func() { work(x) }()
\t\t}
\t}
\ts := `raw { string`
\treturn 0, nil
}
""",
    "lib.rs": """fn parse<'a>(input: &'a str, n: usize) -> Result<(), E> {
    match input {
        "x" => { if n > 1 { return Ok(()) } }
        _ => {}
    }
    let c = '{';
    Ok(())
}
""",
    "a.rb": """class Foo
  def bar(a, b = {})
    items.each do |i|
      if i > 1 && a
        puts "end"
      end
    end
    route = '/' if a
  end
end
""",
    "C.cs": """namespace App {
  public class C : Base {
    [HttpGet("{id}")]
    public IActionResult Get(int id, string q) {
      foreach (var x in xs) { if (x) { lock (o) { } } }
      var s = @"C:\\path\\";
      return Ok();
    }
    public C(int x) : base(x) { }
  }
}
""",
    "a.kt": """fun Package.toPath(): Path = name.replace(".", "/").toPath()
fun <T> List<T>.second(a: Int): T {
    list.forEach { x -> if (x > 1) { println(x) } }
    return this[1]
}
""",
    "a.php": """<?php
class P {
    public function index(Request $r, $id): Response {
        $f = function ($x) use ($y) { return $x; };
        # comment {
        if ($id) { return null; }
    }
}
""",
}

# file: [(name, start, end, parameters, complexity, nesting)]
EXPECTED = {
    "a.ts": [("handler", 3, 11, 2, 7, 3), ("load", 13, 15, 2, 1, 0)],
    "A.java": [("map", 4, 11, 2, 3, 2)],
    "m.go": [("Handle", 2, 10, 2, 3, 2)],
    "lib.rs": [("parse", 1, 8, 2, 4, 2)],
    "a.rb": [("bar", 2, 9, 2, 4, 1)],
    "C.cs": [("Get", 4, 8, 2, 3, 3), ("C", 9, 9, 1, 1, 0)],
    "a.kt": [("second", 2, 5, 1, 2, 1)],
    "a.php": [("index", 3, 7, 2, 2, 1)],
}


class ReaderTests(unittest.TestCase):
    def test_functions_in_every_language(self):
        for path, text in SAMPLES.items():
            with self.subTest(path=path):
                got = [
                    (f.name, f.start, f.end, f.parameters, f.complexity, f.nesting)
                    for f in code.functions(path, text)
                ]
                self.assertEqual(got, EXPECTED[path])

    def test_strings_and_comments_are_not_code(self):
        lines = code.mask("a.js", 'x = "{ if"; // if {\ny = /}/;\n')
        self.assertEqual(lines[0], "x = ______; " + " " * 7)
        self.assertNotIn("}", lines[1])
        self.assertEqual(code.mask("a.rs", "f<'a>(c: '{')")[0], "f<'a>(c: ___)")

    def test_triple_quotes_do_not_bleed_into_brace_languages(self):
        java = 'String a = ""; String b = "x";'
        masked = code.mask("A.java", java)
        self.assertIn("String b = ___", masked[0])
        c = 'printf(""); printf("");'
        masked = code.mask("a.c", c)
        self.assertEqual(masked[0].count("_"), 4)
        kotlin = 'val s = """raw string"""'
        masked = code.mask("a.kt", kotlin)
        self.assertIn("____________", masked[0])

    def test_parameters_ignore_receivers_types_and_defaults(self):
        self.assertEqual(code.count_parameters("&mut self, a: Map<K, V>, b = {x, y}"), 2)
        self.assertEqual(code.count_parameters("void"), 0)
        self.assertEqual(code.count_parameters(""), 0)

    def test_python_uses_its_own_parser(self):
        text = (
            "class A:\n    def m(self, a, b):\n        if a:\n            for x in b:\n"
            "                pass\n        elif b:\n            pass\n"
        )
        [method] = code.functions("a.py", text)
        self.assertEqual((method.name, method.parameters, method.nesting), ("m", 2, 2))
        self.assertEqual(method.complexity, 4)

    def test_private_definitions(self):
        cases = {
            "a.go": ("package x\nfunc helper() {}\nfunc Exported() {}\n", ["helper"]),
            "a.ts": ("function local() {}\nexport function api() {}\n", ["local"]),
            "A.java": (
                "class A {\n  private void unused() {}\n"
                "  @PostConstruct\n  private void boot() {}\n}",
                ["unused"],
            ),
            "a.rb": ("class R\n  def pub; end\n  private\n  def hidden?; end\nend\n", ["hidden"]),
            "a.rs": ("fn local() {}\npub fn api() {}\nfn main() {}\n", ["local"]),
        }
        for path, (text, names) in cases.items():
            with self.subTest(path=path):
                found = [name for name, _ in code.private_definitions(path, text)]
                self.assertEqual(found, names)


def _deep(language: str) -> str:
    bodies = {
        "go": "func process(a, b, c, d, e, f int) {\n" + "if a > 0 {\n" * 5 + "}\n" * 5 + "}\n",
        "ts": "function process(a, b, c, d, e, f) {\n" + "if (a) {\n" * 5 + "}\n" * 5 + "}\n",
        "java": "class P {\n void process(int a, int b, int c, int d, int e, int f) {\n"
        + "if (a > 0) {\n" * 5
        + "}\n" * 5
        + " }\n}\n",
        "rb": "def process(a, b, c, d, e, f)\n" + "if a\n" * 5 + "end\n" * 5 + "end\n",
    }
    return bodies[language]


class ShapeTests(unittest.TestCase):
    def _findings(self, repo, path, text):
        repo.write(path, text)
        changes = [FileChange(path, added=list(enumerate(text.split("\n"), start=1)))]
        config = load(repo.root)
        return {
            rule: [f.message for f in check(changes, config)]
            for rule, check in (
                ("deep-nesting", shape.deep_nesting),
                ("many-parameters", shape.many_parameters),
                ("long-function", shape.long_function),
                ("complexity", shape.complexity),
            )
        }

    def test_shape_rules_fire_in_every_language(self):
        with TempRepo() as repo:
            for language, path in (("go", "a.go"), ("ts", "a.ts"), ("java", "P.java"),
                                   ("rb", "a.rb")):  # fmt: skip
                with self.subTest(language=language):
                    found = self._findings(repo, path, _deep(language))
                    self.assertEqual(len(found["deep-nesting"]), 1, found)
                    self.assertEqual(len(found["many-parameters"]), 1, found)
                    self.assertIn("`process` nests control blocks 5 deep", found["deep-nesting"][0])

    def test_long_and_complex_functions(self):
        body = "".join(f"  if (x == {i}) {{ y += {i}; }}\n" for i in range(70))
        with TempRepo() as repo:
            found = self._findings(repo, "src/big.js", f"function big(x) {{\n{body}}}\n")
            self.assertIn("`big` is 71 lines of code (limit 60)", found["long-function"][0])
            self.assertIn("`big` has 71 paths through it (limit 10)", found["complexity"][0])

    def test_tests_and_untouched_functions_are_not_judged(self):
        with TempRepo() as repo:
            text = _deep("ts")
            repo.write("tests/a.test.ts", text)
            changes = [FileChange("tests/a.test.ts", added=[(1, "x")])]
            self.assertEqual(shape.deep_nesting(changes, load(repo.root)), [])
            repo.write("src/a.ts", text + "const z = 1;\n")
            untouched = [FileChange("src/a.ts", added=[(13, "const z = 1;")])]
            self.assertEqual(shape.deep_nesting(untouched, load(repo.root)), [])

    def test_unused_private_code_in_other_languages(self):
        with TempRepo() as repo:
            text = "package x\nfunc helper() {}\nfunc used() {}\nfunc Run() { used() }\n"
            repo.write("a.go", text)
            repo.git("add", "-A")
            changes = [FileChange("a.go", added=list(enumerate(text.split("\n"), start=1)))]
            found = shape.unused_code(changes, load(repo.root))
            self.assertEqual([f.message for f in found], [
                "new private definition `helper` is not used anywhere in the repository"
            ])  # fmt: skip


class ImportTests(unittest.TestCase):
    def _missing(self, repo, path, line):
        repo.write(path, line + "\n")
        changes = [FileChange(path, added=[(1, line)])]
        return [f.message for f in imports.invented_imports(changes, load(repo.root))]

    def test_go_module_imports(self):
        with TempRepo() as repo:
            repo.write("go.mod", "module example.com/app\n\ngo 1.22\n")
            repo.write("internal/store/store.go", "package store\n")
            self.assertEqual(
                self._missing(repo, "main.go", 'import "example.com/app/internal/store"'), []
            )
            self.assertEqual(self._missing(repo, "main.go", 'import "github.com/x/y"'), [])
            found = self._missing(repo, "main.go", 'import "example.com/app/internal/cache"')
            self.assertEqual(len(found), 1)

    def test_jvm_packages(self):
        with TempRepo() as repo:
            repo.write("src/a/A.java", "package uk.gov.app.web;\n")
            repo.write("src/b/B.java", "package uk.gov.app.data;\n")
            repo.git("add", "-A")
            path = "src/a/C.java"
            self.assertEqual(self._missing(repo, path, "import uk.gov.app.data.Repo;"), [])
            self.assertEqual(
                self._missing(repo, path, "import static uk.gov.app.data.Repo.find;"), []
            )
            self.assertEqual(self._missing(repo, path, "import org.junit.Test;"), [])
            self.assertEqual(len(self._missing(repo, path, "import uk.gov.app.cache.Store;")), 1)

    def test_csharp_namespaces(self):
        with TempRepo() as repo:
            repo.write("Web/A.cs", "namespace Dept.App.Web;\n")
            repo.write("Data/B.cs", "namespace Dept.App.Data.Models\n{\n}\n")
            repo.git("add", "-A")
            self.assertEqual(self._missing(repo, "Web/C.cs", "using Dept.App.Data;"), [])
            self.assertEqual(self._missing(repo, "Web/C.cs", "using Microsoft.AspNetCore.Mvc;"), [])
            self.assertEqual(len(self._missing(repo, "Web/C.cs", "using Dept.App.Caching;")), 1)

    def test_php_psr4_and_includes(self):
        with TempRepo() as repo:
            autoload = {"psr-4": {"App\\": "src/"}}
            repo.write("composer.json", json.dumps({"autoload": autoload}))
            repo.write("src/Models/User.php", "<?php\n")
            self.assertEqual(self._missing(repo, "src/a.php", "use App\\Models\\User;"), [])
            self.assertEqual(self._missing(repo, "src/a.php", "use App\\Http\\Kernel;"), [])
            self.assertEqual(len(self._missing(repo, "src/a.php", "use App\\Models\\Admin;")), 1)
            self.assertEqual(
                len(self._missing(repo, "src/a.php", "require __DIR__ . '/nope.php';")), 1
            )

    def test_ruby_rust_and_c(self):
        with TempRepo() as repo:
            repo.write("lib/helper.rb", "")
            repo.write("src/util.rs", "")
            repo.write("include/app.h", "")
            repo.git("add", "-A")
            self.assertEqual(self._missing(repo, "lib/a.rb", "require_relative 'helper'"), [])
            self.assertEqual(len(self._missing(repo, "lib/a.rb", "require_relative 'helpers'")), 1)
            self.assertEqual(self._missing(repo, "src/lib.rs", "mod util;"), [])
            self.assertEqual(len(self._missing(repo, "src/lib.rs", "mod cache;")), 1)
            self.assertEqual(self._missing(repo, "src/main.c", '#include "app.h"'), [])
            self.assertEqual(len(self._missing(repo, "src/main.c", '#include "cache.h"')), 1)


if __name__ == "__main__":
    unittest.main()
