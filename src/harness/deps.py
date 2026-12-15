"""Dependency checks: guard against invented, unpinned and untraceable packages.

AI assistants sometimes suggest packages that do not exist, and attackers
register those names with malicious code ("slopsquatting"). Spracklen et
al. (2025) found at least 5.2% of packages suggested by commercial models,
and 21.7% by open-source models, were hallucinated.

Offline checks run on every change and read only the diff:
  dependency-unpinned  no version, "*" or "latest"
  dependency-source    installed from git, a URL or a local path, so it skips
                       the registry and its provenance
  lockfile-drift       a manifest gained dependencies but its lockfile did not change

`harness deps` goes online: each new dependency must exist on its registry
(`dependency-missing`) and should not be brand new (`dependency-new`), since
a hallucinated name an attacker has registered will be recent.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath

from harness.config import Config
from harness.findings import Finding
from harness.git import FileChange


@dataclass(frozen=True)
class Dependency:
    ecosystem: str  # pypi, npm, crates, go
    name: str
    spec: str
    path: str
    line: int


LOCKFILES = {
    "package.json": ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb"),
    "pyproject.toml": ("poetry.lock", "uv.lock", "pdm.lock"),
    "Cargo.toml": ("Cargo.lock",),
    "go.mod": ("go.sum",),
}
_NOT_DEPENDENCIES = {
    "name", "version", "description", "license", "main", "module", "type", "node", "npm",
    "python", "requires-python", "edition", "rust-version", "readme", "homepage",
}  # fmt: skip
_JSON_ENTRY = re.compile(r'^\s*"(?P<name>[@\w./-]+)"\s*:\s*"(?P<spec>[^"]*)"')
_VERSIONISH = re.compile(r"^(\^|~|[<>=!]=?|\*|x$|latest$|\d|v\d|git|https?:|file:|github:|link:)")
_PEP508 = re.compile(r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(?P<spec>[^;#]*)")
_TOML_ENTRY = re.compile(r"^\s*(?P<name>[A-Za-z0-9][\w.-]*)\s*=\s*(?P<value>.+)$")
_TOML_QUOTED = re.compile(r'^\s*"(?P<req>[^"]+)"\s*,?\s*$')
_GO_REQUIRE = re.compile(r"^\s*(require\s+)?(?P<name>[\w.-]+\.[\w./-]+)\s+(?P<spec>v[\w.+-]+)")


def _json_deps(path: str, added: list[tuple[int, str]]) -> list[Dependency]:
    found = []
    for number, text in added:
        match = _JSON_ENTRY.match(text)
        if match and match["name"] not in _NOT_DEPENDENCIES and _VERSIONISH.match(match["spec"]):
            found.append(Dependency("npm", match["name"], match["spec"], path, number))
    return found


def _requirements(path: str, added: list[tuple[int, str]]) -> list[Dependency]:
    found = []
    for number, text in added:
        stripped = text.strip()
        if not stripped or stripped.startswith(("#", "-")):
            continue
        if "://" in stripped or stripped.startswith(("git+", "./", "../", "/")):
            found.append(Dependency("pypi", stripped.split("@")[0].strip(), stripped, path, number))
            continue
        match = _PEP508.match(stripped)
        if match:
            found.append(Dependency("pypi", match["name"], match["spec"].strip(), path, number))
    return found


def _toml(path: str, added: list[tuple[int, str]], ecosystem: str) -> list[Dependency]:
    found = []
    for number, text in added:
        quoted = _TOML_QUOTED.match(text)
        if quoted and ecosystem == "pypi":
            match = _PEP508.match(quoted["req"])
            if match:
                found.append(Dependency("pypi", match["name"], match["spec"].strip(), path, number))
            continue
        entry = _TOML_ENTRY.match(text)
        if not entry or entry["name"] in _NOT_DEPENDENCIES:
            continue
        value = entry["value"].strip()
        if value.startswith("{"):
            spec = re.search(r'(version|git|path|url)\s*=\s*"([^"]*)"', value)
            if spec:
                prefix = "" if spec[1] == "version" else f"{spec[1]}:"
                found.append(Dependency(ecosystem, entry["name"], prefix + spec[2], path, number))
        elif value.startswith('"') and _VERSIONISH.match(value.strip('"')):
            found.append(Dependency(ecosystem, entry["name"], value.strip('"'), path, number))
    return found


def _go(path: str, added: list[tuple[int, str]]) -> list[Dependency]:
    found = []
    for number, text in added:
        match = _GO_REQUIRE.match(text)
        if match and not text.lstrip().startswith(("module", "go ", "//")):
            found.append(Dependency("go", match["name"], match["spec"], path, number))
    return found


def added_dependencies(changes: list[FileChange]) -> list[Dependency]:
    found: list[Dependency] = []
    for change in changes:
        if change.deleted or not change.added:
            continue
        name = PurePosixPath(change.path).name
        if name == "package.json":
            found += _json_deps(change.path, change.added)
        elif re.match(r"requirements.*\.(txt|in)$", name):
            found += _requirements(change.path, change.added)
        elif name == "pyproject.toml":
            found += _toml(change.path, change.added, "pypi")
        elif name == "Cargo.toml":
            found += _toml(change.path, change.added, "crates")
        elif name == "go.mod":
            found += _go(change.path, change.added)
    return found


# --- offline checks -----------------------------------------------------------


def _is_source(spec: str) -> bool:
    return bool(re.match(r"^(git[:+]|https?:|file:|github:|link:|path:|url:|\.{0,2}/)", spec))


def unpinned(changes: list[FileChange], config: Config) -> list[Finding]:
    severity = config.severity("dependency-unpinned")
    return [
        Finding(
            "dependency-unpinned",
            severity,
            f"`{dep.name}` has no version limit, so any future release installs",
            dep.path,
            dep.line,
            "give a version range, and commit the lockfile",
        )
        for dep in added_dependencies(changes)
        if dep.ecosystem != "go"
        and not _is_source(dep.spec)
        and dep.spec.strip() in ("", "*", "latest", "x")
    ]


def sources(changes: list[FileChange], config: Config) -> list[Finding]:
    severity = config.severity("dependency-source")
    return [
        Finding(
            "dependency-source",
            severity,
            f"`{dep.name}` comes from git, a URL or a path, not the registry",
            dep.path,
            dep.line,
            "use a published, versioned release; if you must, pin to a commit or tag",
        )
        for dep in added_dependencies(changes)
        if _is_source(dep.spec)
    ]


def lockfile_drift(changes: list[FileChange], config: Config) -> list[Finding]:
    severity = config.severity("lockfile-drift")
    changed = {c.path for c in changes}
    findings = []
    for manifest in sorted({d.path for d in added_dependencies(changes)}):
        folder = PurePosixPath(manifest).parent
        locks = LOCKFILES.get(PurePosixPath(manifest).name, ())
        present = [str(folder / lock) for lock in locks if (config.root / folder / lock).exists()]
        if present and not changed.intersection(present):
            findings.append(
                Finding(
                    "lockfile-drift",
                    severity,
                    f"new dependencies but {PurePosixPath(present[0]).name} did not change",
                    manifest,
                    fix="run the package manager install so the lockfile records them",
                )
            )
    return findings


# --- online checks ------------------------------------------------------------

Fetcher = Callable[[str], "dict | None"]  # URL -> JSON, None for not found


def fetch_json(url: str, timeout: float = 10.0) -> dict | None:
    request = urllib.request.Request(url, headers={"User-Agent": "engineering-harness"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            return None
        raise


def _first_release(ecosystem: str, data: dict) -> datetime | None:
    stamps: list[str] = []
    if ecosystem == "pypi":
        for files in data.get("releases", {}).values():
            stamps += [f.get("upload_time_iso_8601", "") for f in files]
    elif ecosystem == "npm":
        stamps = [data.get("time", {}).get("created", "")]
    elif ecosystem == "crates":
        stamps = [data.get("crate", {}).get("created_at", "")]
    elif ecosystem == "go":
        stamps = [data.get("Time", "")]
    parsed = [datetime.fromisoformat(s.replace("Z", "+00:00")) for s in stamps if s]
    return min(parsed) if parsed else None


def _url(ecosystem: str, name: str, config: Config) -> str:
    registries = config.section("deps")
    quoted = urllib.parse.quote(name, safe="@/" if ecosystem == "npm" else "")
    if ecosystem == "pypi":
        return f"{registries['pypi_url'].rstrip('/')}/pypi/{quoted}/json"
    if ecosystem == "npm":
        return f"{registries['npm_url'].rstrip('/')}/{quoted.replace('/', '%2F')}"
    if ecosystem == "crates":
        return f"{registries['crates_url'].rstrip('/')}/api/v1/crates/{quoted}"
    return f"{registries['go_proxy'].rstrip('/')}/{name.lower()}/@latest"


def verify(changes: list[FileChange], config: Config, fetch: Fetcher = fetch_json) -> list[Finding]:
    """Check every new, registry-based dependency exists and is not brand new."""
    min_age = config.section("deps")["min_age_days"]
    now = datetime.now(UTC)
    findings = []
    seen: set[tuple[str, str]] = set()
    for dep in added_dependencies(changes):
        if _is_source(dep.spec) or (dep.ecosystem, dep.name) in seen:
            continue
        seen.add((dep.ecosystem, dep.name))
        try:
            data = fetch(_url(dep.ecosystem, dep.name, config))
        except (OSError, ValueError) as exc:
            findings.append(
                Finding(
                    "dependency-missing",
                    "warn",
                    f"could not check `{dep.name}`: {exc}",
                    dep.path,
                    dep.line,
                    "check your network or set [deps] registry URLs for your mirror",
                )
            )
            continue
        if data is None:
            findings.append(
                Finding(
                    "dependency-missing",
                    config.severity("dependency-missing"),
                    f"`{dep.name}` does not exist on the {dep.ecosystem} registry",
                    dep.path,
                    dep.line,
                    "check the name: AI tools invent package names that attackers then register",
                )
            )
            continue
        first = _first_release(dep.ecosystem, data)
        if first and (now - first).days < min_age:
            findings.append(
                Finding(
                    "dependency-new",
                    config.severity("dependency-new"),
                    f"`{dep.name}` was first published {(now - first).days} days ago",
                    dep.path,
                    dep.line,
                    "make sure it is the package you meant and who publishes it",
                )
            )
    return findings
