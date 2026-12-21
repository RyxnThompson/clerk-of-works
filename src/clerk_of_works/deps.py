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

Terraform counts too: registry modules and providers without a version, git
module sources without a ``?ref=``, and providers added without updating
``.terraform.lock.hcl``.

`clerk deps` goes online: each new dependency must exist on its registry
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
from pathlib import Path, PurePosixPath

from clerk_of_works import terraform
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange


@dataclass(frozen=True)
class Dependency:
    ecosystem: str  # pypi, npm, crates, go, terraform-module, terraform-provider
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


# Starts only where a scheme can: never inside a word, so a long word is not quadratic.
_URL = re.compile(r"(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://[^\s'\"]+", re.I)


def _without_user(text: str) -> str:
    """Text with the user part (often a token) taken out of every URL in it."""

    def strip(match: re.Match[str]) -> str:
        try:
            parts = urllib.parse.urlsplit(match[0])
        except ValueError:  # such as a bad IPv6 host: drop everything before the last @
            return re.sub(r"(//)[^/]*@", r"\1", match[0], count=1)
        if "@" not in parts.netloc:
            return match[0]
        return urllib.parse.urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))

    return _URL.sub(strip, text)


def _requirements(path: str, added: list[tuple[int, str]]) -> list[Dependency]:
    found = []
    for number, text in added:
        stripped = _without_user(text.strip())
        if not stripped or stripped.startswith(("#", "-")):
            continue
        if "://" in stripped or stripped.startswith(("git+", "./", "../", "/")):
            found.append(Dependency("pypi", stripped.split("@")[0].strip(), stripped, path, number))
            continue
        match = _PEP508.match(stripped)
        if match:
            found.append(Dependency("pypi", match["name"], match["spec"].strip(), path, number))
    return found


_TABLE = re.compile(r"^\s*\[+\s*([^\]]+?)\s*\]+")
_INLINE_ARRAY = re.compile(r"^\s*[\w.-]+\s*=\s*\[(.*)\]\s*,?\s*$")
_ARRAY_START = re.compile(r"^\s*([\w.-]+)\s*=\s*\[(?!.*\])")


def toml_places(text: str) -> dict[int, tuple[str, str]]:
    """Line number -> (table, open array key), so entries are read in context."""
    places: dict[int, tuple[str, str]] = {}
    table, array = "", ""
    for number, line in enumerate(text.splitlines(), start=1):
        header = _TABLE.match(line)
        if header and not array:
            table = header[1]
        start = _ARRAY_START.match(line)
        places[number] = (table, start[1] if start else array)
        if start:
            array = start[1]
        elif array and line.strip().startswith("]"):
            array = ""
    return places


def _is_dependency_place(place: tuple[str, str] | None, line: str) -> bool:
    """True where TOML lists dependencies: [project] dependencies, optional groups,
    build requirements, Poetry and Cargo dependency tables. None means unknown."""
    if place is None:
        return True
    table, array = place
    entry = _TOML_ENTRY.match(line)
    key = array or (entry["name"] if entry else "")
    if table == "project":
        return key == "dependencies"
    if table == "build-system":
        return key == "requires"
    return table in ("project.optional-dependencies", "dependency-groups") or (
        table.split(".")[-1] in ("dependencies", "dev-dependencies", "build-dependencies")
    )


def _pep508_strings(text: str, place: tuple[str, str] | None) -> list[str] | None:
    """Requirement strings on a pyproject line, or None if it is not that kind of line."""
    inline = _INLINE_ARRAY.match(text)
    if inline and place is not None:  # only with context: elsewhere it may be keywords
        return re.findall(r'"([^"]+)"', inline[1])
    quoted = _TOML_QUOTED.match(text)
    return [quoted["req"]] if quoted else None


def _toml_entry(text: str) -> tuple[str, str] | None:
    """(name, spec) for `name = "1.0"` or `name = { version = "1.0" }` lines."""
    entry = _TOML_ENTRY.match(text)
    if not entry or entry["name"] in _NOT_DEPENDENCIES:
        return None
    value = entry["value"].strip()
    if value.startswith("{"):
        spec = re.search(r'(version|git|path|url)\s*=\s*"([^"]*)"', value)
        if spec:
            return entry["name"], ("" if spec[1] == "version" else f"{spec[1]}:") + spec[2]
    elif value.startswith('"') and _VERSIONISH.match(value.strip('"')):
        return entry["name"], value.strip('"')
    return None


def _toml(
    path: str, added: list[tuple[int, str]], ecosystem: str, places: dict | None = None
) -> list[Dependency]:
    found = []
    for number, text in added:
        place = places.get(number) if places else None
        if not _is_dependency_place(place, text):
            continue
        requirements = _pep508_strings(text, place) if ecosystem == "pypi" else None
        if requirements is not None:
            for match in filter(None, map(_PEP508.match, requirements)):
                found.append(Dependency("pypi", match["name"], match["spec"].strip(), path, number))
            continue
        entry = _toml_entry(text)
        if entry:
            found.append(Dependency(ecosystem, entry[0], entry[1], path, number))
    return found


def _go(path: str, added: list[tuple[int, str]]) -> list[Dependency]:
    found = []
    for number, text in added:
        match = _GO_REQUIRE.match(text)
        if match and not text.lstrip().startswith(("module", "go ", "//")):
            found.append(Dependency("go", match["name"], match["spec"], path, number))
    return found


def _terraform(root: Path | None, path: str, added: list[tuple[int, str]]) -> list[Dependency]:
    """Modules and providers whose block or source line the change adds."""
    try:
        text = (root / path).read_text(encoding="utf-8") if root else ""
    except (OSError, UnicodeDecodeError):
        return []
    new = {n for n, _ in added}
    found = []
    for block in terraform.read(text):
        if block.kind not in ("module", "provider"):
            continue
        line, source = block.attributes.get("source", (block.line, ""))
        source = _without_user(source)
        if block.kind == "provider" and not source:
            source = f"hashicorp/{block.name}"  # Terraform's default namespace
        if not source or terraform.is_local(source) or not new & {block.line, line}:
            continue
        version = block.attributes.get("version", (0, ""))[1]
        registry = terraform.is_registry(source)
        name = terraform.address(source) if registry else source
        found.append(Dependency(f"terraform-{block.kind}", name, version if registry else source,
                                path, line))  # fmt: skip
    return found


def _places(root: Path | None, path: str) -> dict | None:
    try:
        return toml_places((root / path).read_text(encoding="utf-8")) if root else None
    except OSError:
        return None


def added_dependencies(changes: list[FileChange], root: Path | None = None) -> list[Dependency]:
    """New dependencies in the diff. With ``root``, TOML files are read in full so
    only real dependency tables count (not project URLs, keywords or classifiers)."""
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
            found += _toml(change.path, change.added, "pypi", _places(root, change.path))
        elif name == "Cargo.toml":
            found += _toml(change.path, change.added, "crates", _places(root, change.path))
        elif name == "go.mod":
            found += _go(change.path, change.added)
        elif name.endswith(terraform.SUFFIXES):
            found += _terraform(root, change.path, change.added)
    return found


# --- offline checks -----------------------------------------------------------


def _is_source(spec: str) -> bool:
    return bool(
        re.match(
            r"^(git[:+@]|https?:|file:|github:|link:|path:|url:|s3::|gcs::|hg::|"
            r"(github\.com|bitbucket\.org)/|\.{0,2}/)",
            spec,
        )
    )


def unpinned(
    changes: list[FileChange], config: Config, *, added: list[Dependency] | None = None
) -> list[Finding]:
    severity = config.severity("dependency-unpinned")
    if added is None:
        added = added_dependencies(changes, config.root)
    return [
        Finding(
            "dependency-unpinned",
            severity,
            f"`{dep.name}` has no version limit, so any future release installs",
            dep.path,
            dep.line,
            "give a version range, and commit the lockfile",
        )
        for dep in added
        if dep.ecosystem != "go"
        and not _is_source(dep.spec)
        and dep.spec.strip() in ("", "*", "latest", "x")
    ] + [
        Finding(
            "dependency-unpinned",
            severity,
            f"`{dep.name}` has no ?ref=, so it follows whatever the default branch holds",
            dep.path,
            dep.line,
            "pin it to a tag or commit with ?ref=, or use a versioned registry module",
        )
        for dep in added
        if dep.ecosystem == "terraform-module" and _is_source(dep.spec) and "ref=" not in dep.spec
    ]


def sources(
    changes: list[FileChange], config: Config, *, added: list[Dependency] | None = None
) -> list[Finding]:
    severity = config.severity("dependency-source")
    if added is None:
        added = added_dependencies(changes, config.root)
    return [
        Finding(
            "dependency-source",
            severity,
            f"`{dep.name}` comes from git, a URL or a path, not the registry",
            dep.path,
            dep.line,
            "use a published, versioned release; if you must, pin to a commit or tag",
        )
        for dep in added
        if _is_source(dep.spec) and not _pinned_terraform_module(dep)
    ]


def _pinned_terraform_module(dep: Dependency) -> bool:
    """A git module pinned to a tag or commit: the usual way to share internal Terraform
    modules without a private registry, and already what the fix asks for."""
    return dep.ecosystem == "terraform-module" and "ref=" in dep.spec


def lockfile_drift(
    changes: list[FileChange], config: Config, *, added: list[Dependency] | None = None
) -> list[Finding]:
    severity = config.severity("lockfile-drift")
    changed = {c.path for c in changes}
    findings = []
    if added is None:
        added = added_dependencies(changes, config.root)
    # Terraform locks providers only, in the folder of the configuration.
    for manifest in sorted({d.path for d in added if d.ecosystem != "terraform-module"}):
        folder = PurePosixPath(manifest).parent
        name = PurePosixPath(manifest).name
        locks = (".terraform.lock.hcl",) if name.endswith(".tf") else LOCKFILES.get(name, ())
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
    request = urllib.request.Request(url, headers={"User-Agent": "clerk-of-works"})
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
    if ecosystem.startswith("terraform"):
        # The registry protocols' version lists, which any Terraform registry serves.
        kind = "modules" if ecosystem == "terraform-module" else "providers"
        parts = name.split("/")
        parts = parts[1:] if "." in parts[0] else parts  # registry.terraform.io/...
        address = "/".join(urllib.parse.quote(p, safe="") for p in parts)
        return f"{registries['terraform_registry'].rstrip('/')}/v1/{kind}/{address}/versions"
    return f"{registries['go_proxy'].rstrip('/')}/{name.lower()}/@latest"


def _private(dep: Dependency) -> bool:
    """A Terraform address on another host, such as a private registry: not ours to look up."""
    if not dep.ecosystem.startswith("terraform"):
        return False
    parts = dep.name.split("/")
    hosted = len(parts) == (4 if dep.ecosystem == "terraform-module" else 3)
    return hosted and parts[0] != "registry.terraform.io"


def verify(changes: list[FileChange], config: Config, fetch: Fetcher = fetch_json) -> list[Finding]:
    """Check every new, registry-based dependency exists and is not brand new."""
    min_age = config.section("deps")["min_age_days"]
    now = datetime.now(UTC)
    findings = []
    seen: set[tuple[str, str]] = set()
    for dep in added_dependencies(changes, config.root):
        if _is_source(dep.spec) or (dep.ecosystem, dep.name) in seen or _private(dep):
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
