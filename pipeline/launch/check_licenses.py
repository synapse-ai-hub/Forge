#!/usr/bin/env python3
"""synapseForge - License audit for direct dependencies.

Reads every dependency manifest in the repo (Python requirements/pyproject
and Node package.json files), looks up each package's declared license on
PyPI/npm, and classifies it against this project's policy:

- ALLOW:    permissive licenses (MIT, Apache-2.0, BSD, ISC, PSF, ...).
- WARN:     weak-copyleft licenses (LGPL, MPL, EPL, ...) and documented
            exceptions. Weak copyleft is file/library-scoped, so it stays
            compliant as long as the component ships under its own terms.
- DENY:     strong copyleft (GPL, AGPL) and non-OSI terms. These would
            force this Apache-2.0 project (or a generated project) to be
            relicensed as a whole when redistributed, so they fail.
- UNKNOWN:  no license could be determined. Fails until a documented
            exception is added to ``EXCEPTIONS`` below.

Audit scope: DIRECT dependencies declared in the manifests, grouped by
scope (runtime / build / dev). Node licenses are looked up for the exact
versions pinned in package-lock.json when available; Python has no
lockfile in this repo, so its license is always resolved from the latest
PyPI release (the same source locally and in CI, so generated output
does not depend on whatever happens to be installed on the machine),
and the manifest's version specifier is what the inventory records.
Transitive dependencies of a shipped artifact are captured and checked
for strong copyleft at build time by forge.py / docker/collect_licenses.py
(THIRD_PARTY_LICENSES/ + sbom.cdx.json), not here.

Usage:
    python check_licenses.py [--strict] [--json-out PATH] [--root PATH]
    python check_licenses.py --write-notices THIRD_PARTY_NOTICES.md
    python check_licenses.py --check-notices THIRD_PARTY_NOTICES.md --strict

Exit code is non-zero when any direct dependency is DENY/UNKNOWN, when
an undocumented WARN is found under --strict (--strict still allows
documented EXCEPTIONS such as PyInstaller's bootloader exception), or
when --check-notices finds THIRD_PARTY_NOTICES.md out of sync with the
manifests. Standard library only: no extra packages to audit.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ALLOW: str = "ALLOW"
WARN: str = "WARN"
DENY: str = "DENY"
UNKNOWN: str = "UNKNOWN"
STATUS_RANK: dict[str, int] = {ALLOW: 0, WARN: 1, DENY: 2, UNKNOWN: 3}

# Packages whose license cannot be auto-classified but were manually
# reviewed. Key: (ecosystem, normalized name). Value: (status, reason).
EXCEPTIONS: dict[tuple[str, str], tuple[str, str]] = {
    ("pypi", "pyinstaller"): (
        WARN,
        "GPL-2.0-or-later WITH Bootloader-exception: PyInstaller may be "
        "used to bundle applications (incl. commercial ones); the "
        "bootloader exception frees the produced executable from GPL. "
        "Modifying PyInstaller itself would fall under GPL. Build tool only.",
    ),
    ("pypi", "pypdfium2"): (
        WARN,
        "Declared license aggregates its own Apache-2.0/BSD-3-Clause "
        "terms with the licenses of the bundled PDFium binary and its "
        "dependencies ('dependency licenses'), which cannot be classified "
        "from the declaration string alone. The full texts ship inside "
        "the wheel under dist-info/licenses/ (BUILD_LICENSES/ and "
        "LICENSES/) and are collected into the artifact license bundle "
        "at build time. Reviewed manually.",
    ),
}

# License classification works on whole words/SPDX identifiers only
# (word-boundary regexes). Substring matching is deliberately avoided:
# it used to classify "Limited Evaluation License" as MIT (the "MIT"
# inside "Limited") and "Apache-2.0 WITH Commons-Clause" as Apache.
_DENY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bAGPL\b"),
    re.compile(r"\bSSPL\b"),
    re.compile(r"\bBUSL\b"),
    re.compile(r"\bBSL-1\.1\b"),
    re.compile(r"\bCC-BY-SA\b"),
    re.compile(r"\bCC-BY-NC\b"),
    re.compile(r"\bGFDL\b"),
    re.compile(r"\bPROPRIETARY\b"),
    re.compile(r"\bGPL\b"),
    re.compile(r"\bGPLV\d"),
    re.compile(r"\bGNU GENERAL PUBLIC LICENSE\b"),
)
_WARN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bLGPL\b"),
    re.compile(r"\bGNU LESSER\b"),
    re.compile(r"\bMPL\b"),
    re.compile(r"\bEPL\b"),
    re.compile(r"\bEUPL\b"),
    re.compile(r"\bCDDL\b"),
    re.compile(r"\bCPL\b"),
)
_ALLOW_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern)
    for pattern in (
        r"\bMIT\b",
        r"\bAPACHE\b",
        r"\bBSD\b",
        r"\bISC\b",
        r"\bPSF\b",
        r"\bHPND\b",
        r"\bUNLICENSE\b",
        r"\bCC0\b",
        r"\b0BSD\b",
        r"\bZLIB\b",
        r"\bBSL-1\.0\b",
        r"\bBOOST\b",
        r"\bWTFPL\b",
        r"\bBLUEOAK\b",
        r"\bOLDAP\b",
        r"\bPOSTGRESQL\b",
        r"\bPYTHON\b",
        r"\bOPENSSL\b",
        r"\bICU\b",
    )
)
# SPDX exceptions whose effect this project understands. Anything else
# after WITH is UNKNOWN (safe default), handled by the parser below.
_KNOWN_EXCEPTIONS: set[str] = {"BOOTLOADER-EXCEPTION"}

# Manifests audited relative to the repo root, with the scope of every
# dependency declared in them. Order matters for deduplication: the
# shipped product's manifests come first, template copies last.
# template/* mirrors the root manifests (identical today); entries found
# only there still enter the inventory so template drift is caught.
PYTHON_MANIFESTS: tuple[tuple[str, str], ...] = (
    ("requirements.txt", "runtime"),
    ("pipeline/launch/requirements.txt", "build"),
    ("requirements-dev.txt", "dev"),
    ("template/requirements.txt", "runtime"),
    ("template/requirements-dev.txt", "dev"),
)
NODE_MANIFESTS: tuple[tuple[str, str], ...] = (
    ("backend/package.json", "runtime"),
    ("frontend/package.json", "runtime"),
    ("template/backend/package.json", "runtime"),
    ("template/frontend/package.json", "runtime"),
)

USER_AGENT: str = "synapseForge-license-check/1.0"
RE_NAME: re.Pattern[str] = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?")


# ---------------------------------------------------------------------------
# Manifest parsing
# ---------------------------------------------------------------------------
def _parse_spec(spec: str) -> tuple[str, str]:
    """Split a requirement spec into name and version specifier.

    Args:
        spec: One requirement string, e.g. ``"fastapi>=0.136.0"``,
            optionally followed by an environment marker.

    Returns:
        A ``(name, version-specifier)`` tuple. The version specifier is
        ``"*"`` when the spec declares none, and the name is empty when
        the spec does not start with a valid package name.
    """
    spec = spec.split(";", 1)[0].strip()
    match: re.Match[str] | None = RE_NAME.match(spec)
    if not match:
        return "", "*"
    rest: str = spec[match.end():].strip()
    return match.group(1), rest or "*"


def parse_requirements(path: Path) -> list[tuple[str, str]]:
    """Parse package names and version specifiers from a requirements file.

    Args:
        path: Path of the requirements file to read.

    Returns:
        ``(name, version-specifier)`` pairs declared in the file, in
        order of appearance. Comment lines, blank lines and pip option
        lines (starting with ``-``) are skipped.
    """
    pairs: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name, spec = _parse_spec(line)
        if name:
            pairs.append((name, spec))
    return pairs


def parse_pyproject(path: Path) -> list[tuple[str, str, str]]:
    """Parse package triples out of a ``pyproject.toml`` project table.

    Args:
        path: Path of the ``pyproject.toml`` file to read.

    Returns:
        ``(name, version-specifier, scope)`` triples from
        ``dependencies`` (scope ``"runtime"``) and from every
        ``optional-dependencies`` group. The ``dev`` and ``build``
        groups map to those scopes; any other group is ``"dev"``.
    """
    import tomllib

    data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    project: dict[str, Any] = data.get("project", {})
    out: list[tuple[str, str, str]] = []
    for spec in project.get("dependencies", []):
        name, vsp = _parse_spec(str(spec))
        if name:
            out.append((name, vsp, "runtime"))
    for group, specs in project.get("optional-dependencies", {}).items():
        scope: str = group if group in ("dev", "build") else "dev"
        for spec in specs:
            name, vsp = _parse_spec(str(spec))
            if name:
                out.append((name, vsp, scope))
    return out


def parse_package_json(path: Path) -> list[tuple[str, str]]:
    """Parse package names and scopes out of a Node ``package.json``.

    Args:
        path: Path of the ``package.json`` file to read.

    Returns:
        ``(name, scope)`` pairs. ``dependencies``,
        ``optionalDependencies`` and ``overrides`` are ``"runtime"``
        (overrides pin transitive versions); ``devDependencies`` are
        ``"build"`` tools for this repo (vite/typescript/@types) and
        are not shipped as packages.
    """
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    pairs: list[tuple[str, str]] = []
    for field, scope in (
        ("dependencies", "runtime"),
        ("optionalDependencies", "runtime"),
        ("overrides", "runtime"),
        ("devDependencies", "build"),
    ):
        for name in data.get(field, {}):
            pairs.append((name, scope))
    return pairs


def load_lock_versions(manifest_path: Path) -> dict[str, str]:
    """Map package names to locked versions from the sibling lockfile.

    Args:
        manifest_path: Path of a ``package.json`` whose sibling
            ``package-lock.json`` should be read.

    Returns:
        A mapping of package name to locked version, taken from the
        top-level ``node_modules/<name>`` entries of the lockfile
        (first occurrence wins). Empty when the lockfile is missing or
        unreadable.
    """
    lock: Path = manifest_path.parent / "package-lock.json"
    if not lock.is_file():
        return {}
    try:
        data: dict[str, Any] = json.loads(lock.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    versions: dict[str, str] = {}
    for key, meta in data.get("packages", {}).items():
        if not key.startswith("node_modules/"):
            continue
        name: str = key[len("node_modules/"):].split("/node_modules/")[0]
        ver: str = str((meta or {}).get("version", ""))
        if ver and name not in versions:
            versions[name] = ver
    return versions


# ---------------------------------------------------------------------------
# License lookup
# ---------------------------------------------------------------------------
def _get_json(url: str) -> dict[str, Any]:
    """Fetch and decode a JSON document over HTTPS, with retries.

    Args:
        url: The URL to request.

    Returns:
        The decoded JSON object.

    Raises:
        urllib.error.URLError: If every attempt fails to connect.
        json.JSONDecodeError: If every attempt returns invalid JSON.
    """
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT}
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(2 ** attempt)
    assert last_exc is not None  # the loop only exits via return or exhaustion
    raise last_exc


def pypi_license(name: str) -> tuple[str, str]:
    """Look up the declared license and version of a PyPI package.

    Args:
        name: The distribution name as declared in the manifest.

    Returns:
        A ``(license, version)`` tuple. The license prefers the SPDX
        license expression, then the OSI classifiers, then the free-form
        ``license`` field.
    """
    data = _get_json(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
    info: dict[str, Any] = data.get("info", {})
    version: str = str(info.get("version", ""))
    expression: str = str(info.get("license_expression") or "")
    if expression:
        return expression, version
    classifiers: list[str] = [
        str(item).split("::")[-1].strip()
        for item in info.get("classifiers", [])
        if str(item).startswith("License :: OSI Approved ::")
    ]
    if classifiers:
        return " AND ".join(classifiers), version
    return str(info.get("license") or ""), version


def _npm_license_value(raw: Any) -> str:
    """Normalize an npm ``license``/``licenses`` field to a string.

    Args:
        raw: The raw registry value: a string, a ``{type, url}`` object,
            a list of such objects, or anything else.

    Returns:
        The license expression as a string, or an empty string when the
        registry declares no license.
    """
    if isinstance(raw, dict):
        return str(raw.get("type", ""))
    if isinstance(raw, list):
        parts: list[str] = [
            str(item.get("type", "")) if isinstance(item, dict) else str(item)
            for item in raw
        ]
        return " OR ".join(part for part in parts if part)
    return str(raw or "")


def npm_license_version(name: str, version: str) -> tuple[str, str]:
    """Look up the license declared by one exact npm release.

    Args:
        name: The package name, including the ``@scope/`` prefix when
            present.
        version: The exact version to look up, e.g. a version pinned
            in ``package-lock.json``.

    Returns:
        A ``(license, version)`` tuple for that exact release.

    Raises:
        urllib.error.URLError: If the request fails.
        json.JSONDecodeError: If the response is not valid JSON.
    """
    quoted: str = urllib.parse.quote(name, safe="@/")
    data: dict[str, Any] = _get_json(
        f"https://registry.npmjs.org/{quoted}/{urllib.parse.quote(version)}"
    )
    raw: Any = data.get("license") or data.get("licenses") or ""
    return _npm_license_value(raw), str(data.get("version") or version)


def npm_license(name: str) -> tuple[str, str]:
    """Look up the declared license and version of an npm package.

    Args:
        name: The package name, including the ``@scope/`` prefix when
            present.

    Returns:
        A ``(license, version)`` tuple for the ``latest`` dist-tag.
    """
    quoted: str = urllib.parse.quote(name, safe="@/")
    data = _get_json(f"https://registry.npmjs.org/{quoted}")
    latest: str = str(data.get("dist-tags", {}).get("latest", ""))
    version_data: dict[str, Any] = data.get("versions", {}).get(latest, {})
    raw: Any = version_data.get("license") or version_data.get("licenses") or ""
    return _npm_license_value(raw), latest


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------
def normalize_name(ecosystem: str, name: str) -> str:
    """Normalize a package name for deduplication and exception lookups.

    Args:
        ecosystem: Either ``"pypi"`` or ``"npm"``.
        name: The package name as declared in the manifest.

    Returns:
        The normalized name: lowercase, with ``-``/``_``/``.`` runs
        collapsed to ``-`` for PyPI; plain lowercase for npm.
    """
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", name).lower()
    return name.lower()


def classify_token(token: str) -> str:
    """Classify a single license identifier or free-form license name.

    Matching is by whole word (word-boundary regexes), never by
    substring: ``"Limited Evaluation License"`` contains no ``MIT``
    word, so it is UNKNOWN rather than ALLOW.

    Args:
        token: One license identifier (``"MIT"``, ``"LGPL-3.0-only"``)
            or a free-form license name (``"MIT License"``,
            ``"GNU General Public License v3 (GPLv3)"``).

    Returns:
        One of ``ALLOW``, ``WARN``, ``DENY`` or ``UNKNOWN``.
    """
    text: str = token.upper().replace("(", " ").replace(")", " ").strip()
    if not text:
        return UNKNOWN
    # LGPL first: it contains "GPL" as a substring but is weak copyleft.
    if any(p.search(text) for p in _WARN_PATTERNS[:2]):
        return WARN
    if any(p.search(text) for p in _DENY_PATTERNS):
        return DENY
    if any(p.search(text) for p in _WARN_PATTERNS[2:]):
        return WARN
    if any(p.search(text) for p in _ALLOW_PATTERNS):
        return ALLOW
    return UNKNOWN


def _classify_freeform(text: str) -> str:
    """Classify a non-SPDX license string conservatively.

    Args:
        text: The upper-cased license string that is not a well-formed
            SPDX expression (e.g. ``"BSD License"`` or a comma-joined
            aggregate declaration).

    Returns:
        One of ``ALLOW``, ``WARN``, ``DENY`` or ``UNKNOWN``. Aggregate
        declarations that mention bundled/dependency licenses, or join
        several licenses with commas, are UNKNOWN: their components
        cannot be classified from the string alone and need a
        documented exception or the artifact-level license texts.
    """
    if "DEPENDENCY LICENSES" in text or "DEPENDENCIES" in text:
        return UNKNOWN
    if "," in text and len(re.findall(r"\b(?:MIT|APACHE|BSD|GPL|LGPL|MPL)\b", text)) > 1:
        return UNKNOWN
    return classify_token(text)


def _parse_spdx(tokens: list[str]) -> str | None:
    """Evaluate tokenized SPDX tokens with a recursive-descent parser.

    Args:
        tokens: Upper-cased tokens: identifiers, ``(``, ``)``, ``AND``,
            ``OR`` and ``WITH``.

    Returns:
        The resulting status (``OR`` takes the best branch, ``AND``
        the worst, parentheses respected, unknown ``WITH`` exceptions
        yield UNKNOWN), or ``None`` when the token stream is not a
        well-formed SPDX expression.
    """
    pos: int = 0

    def peek() -> str:
        """Return the current token without consuming it.

        Returns:
            The current token, or ``""`` at end of input.
        """
        return tokens[pos] if pos < len(tokens) else ""

    def take() -> str:
        """Consume the current token.

        Returns:
            The token that was consumed.
        """
        nonlocal pos
        tok: str = tokens[pos]
        pos += 1
        return tok

    def better(a: str, b: str) -> str:
        """Return the more permissive of two statuses (``OR`` semantics).

        Args:
            a: First status.
            b: Second status.

        Returns:
            Whichever of ``a``/``b`` ranks more permissive.
        """
        return a if STATUS_RANK[a] < STATUS_RANK[b] else b

    def worse(a: str, b: str) -> str:
        """Return the less permissive of two statuses (``AND`` semantics).

        Args:
            a: First status.
            b: Second status.

        Returns:
            Whichever of ``a``/``b`` ranks less permissive.
        """
        return a if STATUS_RANK[a] > STATUS_RANK[b] else b

    def parse_unary() -> str | None:
        """Parse one parenthesized expression or license identifier.

        Returns:
            The resulting status, or ``None`` on malformed input.
        """
        tok: str = peek()
        if tok == "(":
            take()
            inner: str | None = parse_or()
            if inner is None or peek() != ")":
                return None
            take()
            return inner
        if not tok or tok in (")", "AND", "OR", "WITH"):
            return None
        take()
        status: str = classify_token(tok)
        if peek() == "WITH":
            take()
            exception: str = peek()
            if not exception or exception in (")", "AND", "OR", "WITH"):
                return None
            take()
            if exception in _KNOWN_EXCEPTIONS:
                return ALLOW
            return UNKNOWN
        return status

    def parse_and() -> str | None:
        """Parse ``AND``-joined unary expressions (worst branch wins).

        Returns:
            The resulting status, or ``None`` on malformed input.
        """
        left: str | None = parse_unary()
        while left is not None and peek() == "AND":
            take()
            right: str | None = parse_unary()
            if right is None:
                return None
            left = worse(left, right)
        return left

    def parse_or() -> str | None:
        """Parse ``OR``-joined ``AND`` expressions (best branch wins).

        Returns:
            The resulting status, or ``None`` on malformed input.
        """
        left: str | None = parse_and()
        while left is not None and peek() == "OR":
            take()
            right: str | None = parse_and()
            if right is None:
                return None
            left = better(left, right)
        return left

    result: str | None = parse_or()
    if result is None or pos != len(tokens):
        return None
    return result


def classify(license_str: str) -> str:
    """Classify a license declaration against this project's policy.

    Well-formed SPDX expressions are evaluated structurally:
    ``A OR B`` takes the best branch (the licensee may pick either
    license), ``A AND B`` the worst (both apply at once), parentheses
    are respected, and an unrecognized ``WITH`` exception is UNKNOWN.
    Anything else falls back to the conservative free-form classifier.

    Args:
        license_str: The declared license string to classify.

    Returns:
        One of ``ALLOW``, ``WARN``, ``DENY`` or ``UNKNOWN``.
    """
    text: str = license_str.strip().upper()
    if not text or text in {"UNKNOWN", "NONE", "N/A"}:
        return UNKNOWN
    tokens: list[str] = re.findall(r"\(|\)|[A-Z0-9][A-Z0-9.\-+]*", text)
    parsed: str | None = _parse_spdx(tokens) if tokens else None
    if parsed is not None:
        return parsed
    return _classify_freeform(text)


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
def audit_one(entry: dict[str, Any]) -> dict[str, Any]:
    """Audit a single dependency: look up and classify its license.

    Args:
        entry: A dependency entry as produced by ``collect_entries``,
            with ``ecosystem``, ``name``, ``source``, ``scope`` and
            optionally ``spec`` and ``version_hint`` keys. For Python
            the latest PyPI release is always audited (same source
            locally and in CI); for Node the exact locked version
            (``version_hint``) is audited when known, else ``latest``.

    Returns:
        A result dict with ``ecosystem``, ``name``, ``source``,
        ``scope``, ``spec``, ``version``, ``license``, ``status``,
        ``note`` and ``documented`` keys. Lookup failures are reported
        as ``UNKNOWN`` instead of raising.
    """
    result: dict[str, Any] = {
        "ecosystem": entry["ecosystem"], "name": entry["name"],
        "source": entry["source"],
        "sources": entry.get("sources", [entry["source"]]),
        "scope": entry["scope"],
        "spec": entry.get("spec", "*"), "version": "",
        "license": "", "status": UNKNOWN, "note": "", "documented": False,
    }
    ecosystem: str = entry["ecosystem"]
    name: str = entry["name"]
    try:
        if ecosystem == "pypi":
            license_str, version = pypi_license(name)
        elif entry.get("version_hint"):
            license_str, version = npm_license_version(name, entry["version_hint"])
        else:
            license_str, version = npm_license(name)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
        result["note"] = f"lookup failed: {exc}"
        return result

    result["license"] = license_str
    result["version"] = version
    key: tuple[str, str] = (ecosystem, normalize_name(ecosystem, name))
    if key in EXCEPTIONS:
        result["status"], result["note"] = EXCEPTIONS[key]
        result["documented"] = True
    else:
        result["status"] = classify(license_str)
    return result


def _add_entry(
    entries: dict[tuple[str, str], dict[str, Any]],
    ecosystem: str, name: str, source: str, scope: str,
    spec: str = "*", version_hint: str = "",
) -> None:
    """Add one dependency to the deduplicated entry map.

    Args:
        entries: The map of ``(ecosystem, normalized name)`` to entry
            dicts, mutated in place. The first entry for a package
            wins for scope/spec fields, so earlier (shipped-product)
            manifests take precedence over later template copies, but
            every declaring manifest is recorded in ``sources``.
        ecosystem: Either ``"pypi"`` or ``"npm"``.
        name: The package name as declared in the manifest.
        source: The manifest path the dependency was declared in.
        scope: One of ``"runtime"``, ``"build"`` or ``"dev"``.
        spec: The declared version specifier (Python), or ``"*"``.
        version_hint: The locked version (Node), or ``""`` if unknown.
    """
    key: tuple[str, str] = (ecosystem, normalize_name(ecosystem, name))
    if key not in entries:
        entries[key] = {
            "ecosystem": ecosystem, "name": name, "source": source,
            "sources": [source],
            "scope": scope, "spec": spec, "version_hint": version_hint,
        }
    elif source not in entries[key]["sources"]:
        entries[key]["sources"].append(source)


def collect_entries(root: Path) -> list[dict[str, Any]]:
    """Collect every direct dependency declared in the repo manifests.

    Args:
        root: The repository root the manifest paths are relative to.

    Returns:
        Deduplicated entry dicts with ``ecosystem``, ``name``,
        ``source``, ``scope``, ``spec`` (Python only) and
        ``version_hint`` (Node only) keys, sorted by ecosystem and
        name. The shipped product's manifests are read before the
        template copies, so duplicates keep the product's scope.
    """
    entries: dict[tuple[str, str], dict[str, Any]] = {}
    for rel, scope in PYTHON_MANIFESTS:
        path = root / rel
        if path.is_file():
            for name, spec in parse_requirements(path):
                _add_entry(entries, "pypi", name, rel, scope, spec)
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        for name, spec, scope in parse_pyproject(pyproject):
            _add_entry(entries, "pypi", name, "pyproject.toml", scope, spec)
    for rel, scope in NODE_MANIFESTS:
        path = root / rel
        if path.is_file():
            locked: dict[str, str] = load_lock_versions(path)
            for name, nscope in parse_package_json(path):
                _add_entry(entries, "npm", name, rel, nscope,
                           version_hint=locked.get(name, ""))
    return sorted(entries.values(), key=lambda e: (e["ecosystem"], e["name"].lower()))


_TEMPLATE_MIRROR_PAIRS: tuple[tuple[str, str], ...] = (
    ("requirements.txt", "template/requirements.txt"),
    ("requirements-dev.txt", "template/requirements-dev.txt"),
    ("backend/package.json", "template/backend/package.json"),
    ("frontend/package.json", "template/frontend/package.json"),
)


def template_mirror_conflicts(root: Path) -> list[str]:
    """Detect drift between root manifests and their template mirrors.

    Deduplication alone would hide a template manifest re-declaring a
    package with a different specifier, scope or locked version. This
    compares each root manifest against its ``template/`` mirror
    directly: package sets must match, Python specifiers must match,
    and Node scopes plus locked versions must match.

    Args:
        root: The repository root the manifest paths are relative to.

    Returns:
        One human-readable string per divergence found. Empty when
        every pair present on disk agrees (a missing template mirror
        is skipped: ``template/`` is a generated working copy and does
        not exist in a fresh checkout).
    """
    conflicts: list[str] = []
    for root_rel, template_rel in _TEMPLATE_MIRROR_PAIRS:
        root_path: Path = root / root_rel
        template_path: Path = root / template_rel
        if not (root_path.is_file() and template_path.is_file()):
            continue
        if root_rel.endswith(".txt"):
            root_map: dict[str, str] = {
                normalize_name("pypi", n): s
                for n, s in parse_requirements(root_path)
            }
            template_map: dict[str, str] = {
                normalize_name("pypi", n): s
                for n, s in parse_requirements(template_path)
            }
        else:
            root_locked: dict[str, str] = load_lock_versions(root_path)
            template_locked: dict[str, str] = load_lock_versions(template_path)
            root_map = {
                normalize_name("npm", n): f"{s}@{root_locked.get(n, '?')}"
                for n, s in parse_package_json(root_path)
            }
            template_map = {
                normalize_name("npm", n): f"{s}@{template_locked.get(n, '?')}"
                for n, s in parse_package_json(template_path)
            }
        for name in sorted(set(root_map) | set(template_map)):
            if root_map.get(name) != template_map.get(name):
                conflicts.append(
                    f"{name}: {root_rel}={root_map.get(name)!r} "
                    f"vs {template_rel}={template_map.get(name)!r}"
                )
    return conflicts


NOTICE_SCOPES: tuple[tuple[str, str, str], ...] = (
    ("runtime", "pypi", "Runtime — Python packages (installed into the shipped embedded Python)"),
    ("runtime", "npm", "Runtime — Node packages (frontend bundle and backend/node_modules)"),
    ("build", "pypi", "Build tools — Python (used to build, not shipped as packages)"),
    ("build", "npm", "Build tools — Node (used to build the frontend, not shipped as packages)"),
    ("dev", "pypi", "Dev/test only — Python (not shipped)"),
    ("dev", "npm", "Dev/test only — Node (not shipped)"),
)


def render_notices(results: list[dict[str, Any]]) -> str:
    """Render the THIRD_PARTY_NOTICES.md inventory from audit results.

    Args:
        results: Audit result dicts as produced by ``audit_one``, each
            carrying ``ecosystem``, ``name``, ``scope``, ``spec``,
            ``version``, ``license`` and ``source`` keys.

    Returns:
        The complete inventory document: a fixed header plus one
        markdown table per scope/ecosystem section (see
        ``NOTICE_SCOPES``), rows sorted by package name. The output is
        deterministic for a given manifest set — no timestamps — so
        ``--check-notices`` can diff it byte for byte.
    """
    lines: list[str] = [
        "# Third-party notices — synapseForge",
        "",
        "Copyright 2026 SYNAPSE AI SAS. synapseForge itself is licensed",
        "under the Apache License, Version 2.0 (see LICENSE).",
        "",
        "GENERATED FILE — do not edit by hand. Regenerate with:",
        "",
        "    python pipeline/launch/check_licenses.py --write-notices THIRD_PARTY_NOTICES.md",
        "",
        "Scope of this file: DIRECT dependencies declared in the repo",
        "manifests, grouped by runtime / build / dev. Node versions are the",
        "exact versions pinned in package-lock.json; Python has no lockfile",
        "in this repo, so the version specifier declared in the manifest is",
        "shown and the license is the one declared for the audited release.",
        "Transitive dependencies actually shipped in a built artifact are",
        "inventoried at build time in that artifact's THIRD_PARTY_LICENSES/",
        "and sbom.cdx.json (generated by pipeline/launch/forge.py).",
        "Full license texts travel with each component's installed package",
        "and are collected into THIRD_PARTY_LICENSES/ in built artifacts;",
        "this inventory lists each component's declared license only.",
        "",
    ]
    for scope, ecosystem, title in NOTICE_SCOPES:
        rows: list[dict[str, Any]] = [
            r for r in results if r["scope"] == scope and r["ecosystem"] == ecosystem
        ]
        if not rows:
            continue
        lines.append(f"## {title}")
        lines.append("")
        lines.append("| Package | Version | License (as declared) | Declared in |")
        lines.append("|---|---|---|---|")
        for r in sorted(rows, key=lambda x: x["name"].lower()):
            version: str
            if ecosystem == "pypi":
                version = r.get("spec") or "*"
            else:
                version = r.get("version") or r.get("spec") or "?"
            license_str: str = (r.get("license") or "(none declared)").replace("|", "\\|")
            declared_in: str = ", ".join(r.get("sources") or [r["source"]])
            lines.append(
                f"| {r['name']} | {version} | {license_str} | {declared_in} |"
            )
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """Run the license audit and print a per-package report.

    Args:
        argv: Optional argument list; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` when no dependency is DENY/UNKNOWN, when no undocumented
        WARN is present under ``--strict``, and (with
        ``--check-notices``) when the inventory is in sync; ``1``
        otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default=str(Path(__file__).resolve().parents[2]),
        help="Repo root (default: two levels above this file)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Also fail on WARN licenses that are not documented EXCEPTIONS",
    )
    parser.add_argument(
        "--json-out",
        default="",
        help="Also write the full inventory as JSON to this path",
    )
    parser.add_argument(
        "--write-notices",
        default="",
        metavar="PATH",
        help="Write the generated THIRD_PARTY_NOTICES.md inventory to PATH",
    )
    parser.add_argument(
        "--check-notices",
        default="",
        metavar="PATH",
        help="Fail if PATH differs from the generated inventory",
    )
    args = parser.parse_args(argv)

    root = Path(args.root)
    entries = collect_entries(root)
    print(f"Auditing {len(entries)} direct dependencies...\n")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results: list[dict[str, Any]] = list(pool.map(audit_one, entries))
    results.sort(key=lambda item: (item["ecosystem"], str(item["name"]).lower()))

    by_status: dict[str, list[dict[str, Any]]] = {ALLOW: [], WARN: [], DENY: [], UNKNOWN: []}
    for item in results:
        by_status[item["status"]].append(item)
        print(f"[{item['status']:<7}] {item['ecosystem']:<5} {item['scope']:<7} "
              f"{item['name']:<32} {item['version'] or '?':<12} "
              f"{item['license'] or '(no license declared)'}")


    if args.write_notices:
        Path(args.write_notices).write_text(
            render_notices(results), encoding="utf-8"
        )
        print(f"\nNotices inventory written to {args.write_notices}")

    notices_drift: bool = False
    if args.check_notices:
        target: Path = Path(args.check_notices)
        expected: str = render_notices(results)
        actual: str = target.read_text(encoding="utf-8") if target.is_file() else ""
        if actual != expected:
            notices_drift = True
            import difflib

            diff: list[str] = list(difflib.unified_diff(
                actual.splitlines(), expected.splitlines(),
                fromfile=str(target), tofile="generated", lineterm="",
            ))
            print("\nFAIL: notices inventory is out of sync with the manifests:")
            print("\n".join(diff[:200]))
            print("Regenerate with: python pipeline/launch/check_licenses.py "
                  f"--write-notices {args.check_notices}")

    print(f"\nSummary: {len(results)} direct dependencies | "
          f"ALLOW={len(by_status[ALLOW])} WARN={len(by_status[WARN])} "
          f"DENY={len(by_status[DENY])} UNKNOWN={len(by_status[UNKNOWN])}")

    for label in (WARN, DENY, UNKNOWN):
        for item in by_status[label]:
            extra: str = f" -- {item['note']}" if item["note"] else ""
            print(f"  {label}: {item['ecosystem']}/{item['name']} "
                  f"({item['license'] or '?'}){extra}")

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"\nInventory written to {args.json_out}")

    conflicts: list[str] = template_mirror_conflicts(root)
    if conflicts:
        print("\nFAIL: template manifests drifted from the root manifests:")
        for conflict in conflicts:
            print(f"  {conflict}")

    undocumented_warn: list[dict[str, Any]] = [
        i for i in by_status[WARN] if not i.get("documented")
    ]
    failed: bool = (
        bool(by_status[DENY] or by_status[UNKNOWN]) or notices_drift or bool(conflicts)
    )
    if args.strict and undocumented_warn:
        failed = True
    if failed:
        print("\nFAIL: copyleft/unknown licenses, undocumented WARN under "
              "--strict, notices drift, or template drift. Replace the "
              "dependency, add a documented exception in EXCEPTIONS above, "
              "sync the template manifest, or regenerate "
              "THIRD_PARTY_NOTICES.md.")
        return 1
    print("\nOK: no strong-copyleft or unknown licenses in direct dependencies.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
