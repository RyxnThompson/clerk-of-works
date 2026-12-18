import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from clerk_of_works import checks, deps
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo


def _change(path: str, *lines: str) -> FileChange:
    return FileChange(path, added=list(enumerate(lines, start=1)))


def _names(changes: list[FileChange]) -> list[tuple[str, str, str]]:
    return [(d.ecosystem, d.name, d.spec) for d in deps.added_dependencies(changes)]


class ParsingTests(unittest.TestCase):
    def test_package_json_ignores_metadata_and_scripts(self):
        change = _change(
            "web/package.json",
            '  "name": "my-app",',
            '  "version": "1.0.0",',
            '  "build": "tsc -p .",',
            '  "left-pad": "^1.3.0",',
            '  "@scope/tool": "git+https://example.com/tool.git",',
        )
        self.assertEqual(
            _names([change]),
            [
                ("npm", "left-pad", "^1.3.0"),
                ("npm", "@scope/tool", "git+https://example.com/tool.git"),
            ],
        )

    def test_requirements_and_pyproject(self):
        reqs = _change(
            "requirements.txt", "# comment", "-r base.txt", "requests[socks]>=2.31", "flask"
        )
        pyproject = _change(
            "pyproject.toml",
            'requires-python = ">=3.11"',
            "    \"httpx>=0.27; python_version>='3.11'\",",
            'django = "^5.0"',
            'version = "0.1.0"',
        )
        self.assertEqual(
            _names([reqs, pyproject]),
            [
                ("pypi", "requests", ">=2.31"),
                ("pypi", "flask", ""),
                ("pypi", "httpx", ">=0.27"),
                ("pypi", "django", "^5.0"),
            ],
        )

    def test_cargo_and_go(self):
        cargo = _change(
            "Cargo.toml", 'serde = { version = "1.0", features = ["derive"] }', 'edition = "2021"'
        )
        gomod = _change(
            "go.mod",
            "module example.gov.uk/app",
            "require golang.org/x/text v0.14.0",
            "\tgithub.com/a/b v1.2.3",
        )
        self.assertEqual(
            _names([cargo, gomod]),
            [
                ("crates", "serde", "1.0"),
                ("go", "golang.org/x/text", "v0.14.0"),
                ("go", "github.com/a/b", "v1.2.3"),
            ],
        )


PYPROJECT = """[project]
name = "app"
keywords = ["ai", "guardrails"]
classifiers = [
  "Development Status :: 3 - Alpha",
  "Programming Language :: Python :: 3",
]
dependencies = [
  "httpx>=0.27",
]

[project.optional-dependencies]
test = ["pytest>=8"]

[project.urls]
Source = "https://github.com/example/app"

[tool.poetry.dependencies]
django = "^5.0"
"""

CARGO = """[package]
name = "app"
repository = "https://github.com/example/app"

[dependencies]
serde = "1.0"

[dev-dependencies]
proptest = "1"
"""


class ContextTests(unittest.TestCase):
    """Found when the clerk checked its own pull request: project URLs were
    flagged as dependencies, and classifiers would have been looked up on PyPI."""

    def _added(self, name: str, text: str) -> list[tuple[str, str]]:
        with TempRepo() as repo:
            repo.write(name, text)
            change = _change(name, *text.splitlines())
            return [(d.name, d.spec) for d in deps.added_dependencies([change], repo.root)]

    def test_pyproject_reads_only_dependency_tables(self):
        self.assertEqual(
            self._added("pyproject.toml", PYPROJECT),
            [("httpx", ">=0.27"), ("pytest", ">=8"), ("django", "^5.0")],
        )

    def test_cargo_reads_only_dependency_tables(self):
        self.assertEqual(self._added("Cargo.toml", CARGO), [("serde", "1.0"), ("proptest", "1")])

    def test_toml_places_track_tables_and_open_arrays(self):
        places = deps.toml_places(PYPROJECT)
        self.assertEqual(places[5], ("project", "classifiers"))
        self.assertEqual(places[9], ("project", "dependencies"))
        self.assertEqual(places[16], ("project.urls", ""))


class AddedDependenciesCachingTests(unittest.TestCase):
    """added_dependencies should be called once per run, not per check."""

    def test_unpinned_calls_added_dependencies_once(self):
        with TempRepo() as repo:
            config = load(repo.root)
            repo.write("main.tf", 'module "net" {\n  source = "git::https://e.com/m.git"\n}\n')
            changes = [
                _change("package.json", '"a": "*"'),
                _change("main.tf", '  source = "git::https://e.com/m.git"'),
            ]
            with patch.object(deps, "added_dependencies", wraps=deps.added_dependencies) as spy:
                deps.unpinned(changes, config)
                self.assertEqual(spy.call_count, 1)

    def test_run_all_calls_added_dependencies_once(self):
        with TempRepo() as repo:
            repo.write("package-lock.json", "{}\n")
            config = load(repo.root)
            changes = [_change("package.json", '"a": "*"', '"d": "github:x/d"', '"c": "^1.0"')]
            with patch.object(deps, "added_dependencies", wraps=deps.added_dependencies) as spy:
                checks.run_all(changes, config)
                self.assertGreaterEqual(spy.call_count, 1, "should call added_dependencies")
                self.assertEqual(spy.call_count, 1, "should call added_dependencies only once")


class OfflineCheckTests(unittest.TestCase):
    def test_unpinned_and_source_dependencies(self):
        with TempRepo() as repo:
            config = load(repo.root)
            changes = [
                _change(
                    "package.json",
                    '"a": "*"',
                    '"b": "latest"',
                    '"c": "^2.0.0"',
                    '"d": "github:x/d"',
                )
            ]
            self.assertEqual([f.line for f in deps.unpinned(changes, config)], [1, 2])
            [source] = deps.sources(changes, config)
            self.assertEqual((source.rule, source.line), ("dependency-source", 4))

    def test_lockfile_drift_only_when_a_lockfile_exists(self):
        with TempRepo() as repo:
            config = load(repo.root)
            changes = [_change("package.json", '"left-pad": "^1.3.0"')]
            self.assertEqual(deps.lockfile_drift(changes, config), [])
            repo.write("package-lock.json", "{}\n")
            [finding] = deps.lockfile_drift(changes, config)
            self.assertIn("package-lock.json", finding.message)
            changes.append(_change("package-lock.json", '"left-pad": {}'))
            self.assertEqual(deps.lockfile_drift(changes, config), [])


def _iso(days_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


class FakeRegistry:
    def __init__(self, known: dict[str, dict]):
        self.known = known
        self.urls: list[str] = []

    def __call__(self, url: str):
        self.urls.append(url)
        for name, data in self.known.items():
            if url.endswith(name) or f"/{name}/" in url:
                return data
        return None


class VerifyTests(unittest.TestCase):
    def setUp(self):
        repo = self.enterContext(TempRepo())
        self.config = load(repo.root)

    def test_blocks_invented_and_warns_on_brand_new_packages(self):
        registry = FakeRegistry(
            {
                "requests": {"releases": {"2.0": [{"upload_time_iso_8601": _iso(4000)}]}},
                "fresh-thing": {"releases": {"0.1": [{"upload_time_iso_8601": _iso(3)}]}},
            }
        )
        changes = [
            _change("requirements.txt", "requests>=2", "fresh-thing==0.1", "made-up-helperz")
        ]
        findings = deps.verify(changes, self.config, registry)
        self.assertEqual(
            [(f.rule, f.severity, f.line) for f in findings],
            [("dependency-new", "warn", 2), ("dependency-missing", "block", 3)],
        )

    def test_uses_configured_mirror_and_skips_git_sources(self):
        with TempRepo() as repo:
            repo.write(
                ".clerk/config.toml", '[deps]\nnpm_url = "https://mirror.example.gov.uk/npm/"\n'
            )
            config = load(repo.root)
            registry = FakeRegistry({"@scope%2Ftool": {"time": {"created": _iso(900)}}})
            changes = [
                _change("package.json", '"@scope/tool": "^1.0.0"', '"x": "git+https://e.com/x.git"')
            ]
            self.assertEqual(deps.verify(changes, config, registry), [])
            self.assertEqual(registry.urls, ["https://mirror.example.gov.uk/npm/@scope%2Ftool"])

    def test_network_failure_warns_instead_of_blocking(self):
        def offline(url):
            raise OSError("no route to host")

        [finding] = deps.verify([_change("requirements.txt", "requests")], self.config, offline)
        self.assertEqual(finding.severity, "warn")
        self.assertIn("could not check", finding.message)


if __name__ == "__main__":
    unittest.main()
