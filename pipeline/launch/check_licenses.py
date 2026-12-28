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

Usage:
    python check_licenses.py [--strict] [--json-out PATH] [--root PATH]

Example:
    python check_licenses.py --json-out sbom.json

Exit code is non-zero when any dependency is DENY/UNKNOWN (or WARN with
--strict). Standard library only: no extra packages to audit.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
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
}

DENY_TOKENS: tuple[str, ...] = ("AGPL", "SSPL", "BUSL", "BSL-1.1", "CC-BY-SA", "PROPRIETARY")
WARN_TOKENS: tuple[str, ...] = ("LGPL", "MPL", "EPL", "EUPL", "CDDL", "CPL")
ALLOW_TOKENS: tuple[str, ...] = (
    "MIT", "APACHE", "BSD", "ISC", "PSF", "HPND", "UNLICENSE", "CC0",
    "0BSD", "ZLIB", "BSL-1.0", "BOOST", "WTFPL", "BLUEOAK", "OLDAP",
    "POSTGRESQL", "PYTHON", "OPENSSL", "ICU",
)

# Manifests audited relative to the repo root.
PYTHON_REQUIREMENTS: tuple[str, ...] = (
    "requirements.txt",
    "pipeline/launch/requirements.txt",
    "template/requirements.txt",
)
NODE_MANIFESTS: tuple[str, ...] = (
    "backend/package.json",
    "frontend/package.json",
    "template/frontend/package.json",
)

USER_AGENT: str = "synapseForge-license-check/1.0"
RE_NAME: re.Pattern[str] = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?")


# ---------------------------------------------------------------------------
# Manifest parsing
# ---------------------------------------------------------------------------
def parse_requirements(path: Path) -> list[str]:
    """Parse package names out of a pip requirements file.

    Args:
        path: Path of the requirements file to read.

    Returns:
        The package names declared in the file, in order of appearance.
    """
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        line = line.split(";", 1)[0].strip()  # drop environment markers
        match = RE_NAME.match(line)
        if match:
            names.append(match.group(1))
    return names


def parse_pyproject(path: Path) -> list[str]:
    """Parse package names out of a ``pyproject.toml`` project table.

    Args:
        path: Path of the ``pyproject.toml`` file to read.

    Returns:
        The package names from ``dependencies`` and every
        ``optional-dependencies`` group.
    """
    import tomllib

    data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    project: dict[str, Any] = data.get("project", {})
    specs: list[str] = list(project.get("dependencies", []))
    for group in project.get("optional-dependencies", {}).values():
        specs.extend(group)
    names: list[str] = []
    for spec in specs:
        match = RE_NAME.match(str(spec).strip())
        if match:
            names.append(match.group(1))
    return names


def parse_package_json(path: Path) -> list[str]:
    """Parse package names out of a Node ``package.json`` manifest.

    Args:
        path: Path of the ``package.json`` file to read.

    Returns:
        The package names from dependencies, devDependencies,
        optionalDependencies and overrides.
    """
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for field in ("dependencies", "devDependencies", "optionalDependencies"):
        names.extend(data.get(field, {}).keys())
    names.extend(data.get("overrides", {}).keys())
    return names


# ---------------------------------------------------------------------------
# License lookup
# ---------------------------------------------------------------------------
def _get_json(url: str) -> dict[str, Any]:
    """Fetch and decode a JSON document over HTTPS.

    Args:
        url: The URL to request.

    Returns:
        The decoded JSON object.

    Raises:
        urllib.error.URLError: If the request fails.
        json.JSONDecodeError: If the response is not valid JSON.
    """
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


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
    """Classify a single license token (no ``AND``/``OR`` operators).

    Args:
        token: One license name or SPDX identifier, e.g. ``"MIT"`` or
            ``"GNU General Public License v3 (GPLv3)"``.

    Returns:
        One of ``ALLOW``, ``WARN``, ``DENY`` or ``UNKNOWN``.
    """
    token = token.upper().replace("(", " ").replace(")", " ").strip()
    if not token:
        return ALLOW
    if any(bad in token for bad in DENY_TOKENS):
        return DENY
    if any(word in token for word in WARN_TOKENS):
        return WARN
    # Plain GPL, checked after AGPL/LGPL above (they contain "GPL" too).
    if "GPL" in token:
        return DENY
    if any(good in token for good in ALLOW_TOKENS):
        return ALLOW
    return UNKNOWN


def classify(license_str: str) -> str:
    """Classify an SPDX-style license expression.

    ``A OR B`` takes the best branch (the licensee may pick either
    license); ``A AND B`` takes the worst branch (both apply at once).

    Args:
        license_str: The license expression to classify.

    Returns:
        One of ``ALLOW``, ``WARN``, ``DENY`` or ``UNKNOWN``.
    """
    text: str = license_str.strip().upper()
    if not text or text in {"UNKNOWN", "NONE", "N/A"}:
        return UNKNOWN
    group_statuses: list[str] = []
    for or_group in re.split(r"\s+OR\s+", text):
        group_status: str = ALLOW
        for token in re.split(r"\s+AND\s+", or_group):
            token_status: str = classify_token(token)
            if STATUS_RANK[token_status] > STATUS_RANK[group_status]:
                group_status = token_status
        group_statuses.append(group_status)
    return min(group_statuses, key=lambda status: STATUS_RANK[status])


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
def audit_one(entry: tuple[str, str, str]) -> dict[str, Any]:
    """Audit a single dependency: look up and classify its license.

    Args:
        entry: An ``(ecosystem, name, source)`` tuple, where ``source``
            is the manifest the dependency was declared in.

    Returns:
        A result dict with ``ecosystem``, ``name``, ``source``,
        ``license``, ``version``, ``status`` and ``note`` keys. Lookup
        failures are reported as ``UNKNOWN`` instead of raising.
    """
    ecosystem, name, source = entry
    result: dict[str, Any] = {
        "ecosystem": ecosystem, "name": name, "source": source,
        "license": "", "version": "", "status": UNKNOWN, "note": "",
    }
    try:
        if ecosystem == "pypi":
            license_str, version = pypi_license(name)
        else:
            license_str, version = npm_license(name)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
        result["status"] = UNKNOWN
        result["note"] = f"lookup failed: {exc}"
        return result

    result["license"] = license_str
    result["version"] = version
    key: tuple[str, str] = (ecosystem, normalize_name(ecosystem, name))
    if key in EXCEPTIONS:
        result["status"], result["note"] = EXCEPTIONS[key]
    else:
        result["status"] = classify(license_str)
    return result


def _add_entries(
    entries: dict[tuple[str, str], tuple[str, str, str]],
    ecosystem: str,
    names: list[str],
    source: str,
) -> None:
    """Add dependencies to the deduplicated entry map, keeping the first source.

    Args:
        entries: The map of ``(ecosystem, normalized name)`` to entries,
            mutated in place.
        ecosystem: Either ``"pypi"`` or ``"npm"``.
        names: The package names declared by one manifest.
        source: The manifest path the names were found in.
    """
    for name in names:
        key: tuple[str, str] = (ecosystem, normalize_name(ecosystem, name))
        if key not in entries:
            entries[key] = (ecosystem, name, source)


def collect_entries(root: Path) -> list[tuple[str, str, str]]:
    """Collect every direct dependency declared in the repo manifests.

    Args:
        root: The repository root the manifest paths are relative to.

    Returns:
        Deduplicated ``(ecosystem, name, source)`` entries, sorted.
    """
    entries: dict[tuple[str, str], tuple[str, str, str]] = {}
    for rel in PYTHON_REQUIREMENTS:
        path = root / rel
        if path.is_file():
            _add_entries(entries, "pypi", parse_requirements(path), rel)
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        _add_entries(entries, "pypi", parse_pyproject(pyproject), "pyproject.toml")
    for rel in NODE_MANIFESTS:
        path = root / rel
        if path.is_file():
            _add_entries(entries, "npm", parse_package_json(path), rel)
    return sorted(entries.values())


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """Run the license audit and print a per-package report.

    Args:
        argv: Optional argument list; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` when no dependency is DENY/UNKNOWN (or WARN under
        ``--strict``), ``1`` otherwise.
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
        help="Also fail on WARN licenses",
    )
    parser.add_argument(
        "--json-out",
        default="",
        help="Also write the full inventory as JSON to this path",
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
        print(f"[{item['status']:<7}] {item['ecosystem']:<5} {item['name']:<32} "
              f"{item['version'] or '?':<12} {item['license'] or '(no license declared)'}")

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

    failed: bool = bool(by_status[DENY] or by_status[UNKNOWN])
    if args.strict and by_status[WARN]:
        failed = True
    if failed:
        print("\nFAIL: copyleft/unknown licenses found. Replace the dependency "
              "or add a documented exception in EXCEPTIONS above.")
        return 1
    print("\nOK: no strong-copyleft or unknown licenses in direct dependencies.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
