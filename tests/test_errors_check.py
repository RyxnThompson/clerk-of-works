import unittest

from clerk_of_works.checks import errors
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo


def _flagged(path: str, text: str) -> list[int]:
    with TempRepo() as repo:
        change = FileChange(path, added=list(enumerate(text.splitlines(), start=1)))
        return [f.line for f in errors.swallowed_errors([change], load(repo.root))]


class PythonTests(unittest.TestCase):
    def test_broad_handlers_that_do_nothing(self):
        for handler in (
            "except:",
            "except Exception:",
            "except BaseException as e:",
            "except (Exception):",
        ):
            with self.subTest(handler):
                self.assertEqual(_flagged("a.py", f"try:\n    go()\n{handler}\n    pass\n"), [3])
        self.assertEqual(_flagged("a.py", "try:\n    go()\nexcept Exception: ...\n"), [3])

    def test_narrow_logged_or_explained_handlers_pass(self):
        cases = [
            "except FileNotFoundError:\n    pass\n",
            "except Exception:\n    log.exception('failed')\n",
            "except Exception:\n    pass  # already closed\n",
            "except Exception:  # best effort cleanup\n    pass\n",
            "except Exception:\n    pass\n    retry()\n",
        ]
        for handler in cases:
            with self.subTest(handler):
                self.assertEqual(_flagged("a.py", "try:\n    go()\n" + handler), [])

    def test_pass_in_an_unchanged_line_is_not_judged(self):
        change = FileChange("a.py", added=[(3, "except Exception:")])
        with TempRepo() as repo:
            self.assertEqual(errors.swallowed_errors([change], load(repo.root)), [])


class CLikeTests(unittest.TestCase):
    def test_empty_catches(self):
        self.assertEqual(_flagged("a.ts", "try { go(); } catch (e) {}\n"), [1])
        self.assertEqual(_flagged("A.java", "} catch (Exception e) {\n}\n"), [1])
        self.assertEqual(_flagged("a.js", "p.catch(() => {});\nq.catch(err => null);\n"), [1, 2])

    def test_only_catches_that_take_everything_count(self):
        # As in Python: an empty catch of one expected error is a choice, often in tests.
        self.assertEqual(_flagged("A.java", "} catch (IOException e) {\n}\n"), [])
        self.assertEqual(_flagged("a.kt", "} catch (e: IOException) {}\n"), [])
        for path, line in (
            ("a.kt", "} catch (e: Throwable) {}"),
            ("a.php", "} catch (\\Exception $e) {}"),
            ("a.swift", "} catch {}"),
            ("a.cpp", "} catch (...) {}"),
            ("a.dart", "} catch (e) {}"),
            ("A.cs", "} catch {}"),
        ):
            with self.subTest(path=path):
                self.assertEqual(_flagged(path, line + "\n"), [1])

    def test_go_errors_ignored_with_an_empty_block(self):
        self.assertEqual(_flagged("a.go", "if err != nil {\n}\n"), [1])
        self.assertEqual(_flagged("a.go", "if err := run(); err != nil {}\n"), [1])
        self.assertEqual(_flagged("a.go", "if err != nil {\n\treturn err\n}\n"), [])
        self.assertEqual(_flagged("a.go", "if err != nil { // already logged by run\n}\n"), [])

    def test_ruby_rescue_that_hides_everything(self):
        self.assertEqual(_flagged("a.rb", "begin\n  go\nrescue\nend\n"), [3])
        self.assertEqual(_flagged("a.rb", "rescue StandardError => e\n  nil\nend\n"), [1])
        self.assertEqual(_flagged("a.rb", "value = risky rescue nil\n"), [1])
        self.assertEqual(_flagged("a.rb", "rescue NotFound\nend\n"), [])
        self.assertEqual(_flagged("a.rb", "rescue => e\n  log(e)\nend\n"), [])

    def test_handled_or_explained_catches_pass(self):
        self.assertEqual(_flagged("a.ts", "} catch (e) {\n  return null;\n}\n"), [])
        self.assertEqual(_flagged("a.ts", "} catch (e) {} // optional feature\n"), [])
        self.assertEqual(_flagged("a.ts", "p.catch(log.error);\n"), [])

    def test_files_that_are_not_code_are_not_judged(self):
        self.assertEqual(_flagged("notes.md", "} catch (e) {}\n"), [])


if __name__ == "__main__":
    unittest.main()
