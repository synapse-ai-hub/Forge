"""Tests for the license governance tooling.

Covers ``pipeline/launch/check_licenses.py`` (SPDX classification,
deduplication sources and template-mirror drift),
``pipeline/launch/forge.py`` (artifact license collection and the
strong-copyleft gate) and ``docker/collect_licenses.py`` (the same
collection logic for the Docker image).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import pipeline.launch.check_licenses as check_licenses
import pipeline.launch.forge as forge

_REPO_ROOT: Path = Path(__file__).resolve().parents[2]


def _load_docker_collector() -> ModuleType:
    """Load ``docker/collect_licenses.py`` as a module.

    Returns:
        The loaded collector module.
    """
    path: Path = _REPO_ROOT / "docker" / "collect_licenses.py"
    spec = importlib.util.spec_from_file_location("docker_collect_licenses", path)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root: Path, rel: str, content: str) -> None:
    """Write a text file under ``root``, creating parent directories.

    Args:
        root: Base directory the relative path is resolved against.
        rel: Path of the file, relative to ``root``.
        content: Text content to write.
    """
    target: Path = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


@pytest.mark.parametrize(
    ("license_str", "expected"),
    [
        ("MIT", "ALLOW"),
        ("BSD License", "ALLOW"),
        ("Apache Software License", "ALLOW"),
        ("LGPL-3.0-only", "WARN"),
        ("Apache-2.0 AND LGPL-3.0-or-later", "WARN"),
        ("GPL-3.0-only", "DENY"),
        ("GNU General Public License v3 (GPLv3)", "DENY"),
        ("MIT AND (GPL-3.0 OR Apache-2.0)", "ALLOW"),
        ("(MIT OR Apache-2.0) AND LGPL-3.0-only", "WARN"),
        ("Limited Evaluation License", "UNKNOWN"),
        ("Apache-2.0 WITH Commons-Clause", "UNKNOWN"),
        ("BSD-3-Clause, Apache-2.0, dependency licenses", "UNKNOWN"),
        ("", "UNKNOWN"),
    ],
)
def test_classify(license_str: str, expected: str) -> None:
    """Classify license declarations, including compound SPDX cases.

    Args:
        license_str: Declaration under test.
        expected: Expected ``ALLOW``/``WARN``/``DENY``/``UNKNOWN``.
    """
    assert check_licenses.classify(license_str) == expected


def test_collect_entries_records_all_sources(tmp_path: Path) -> None:
    """A package declared in backend and frontend keeps both sources.

    Args:
        tmp_path: Isolated synthetic repo root.
    """
    _write(
        tmp_path,
        "backend/package.json",
        json.dumps({"dependencies": {"react": "^19.0.0"}}),
    )
    _write(
        tmp_path,
        "backend/package-lock.json",
        json.dumps({"packages": {"node_modules/react": {"version": "19.3.1"}}}),
    )
    _write(
        tmp_path,
        "frontend/package.json",
        json.dumps({"dependencies": {"react": "^19.0.0"}}),
    )
    _write(
        tmp_path,
        "frontend/package-lock.json",
        json.dumps({"packages": {"node_modules/react": {"version": "19.0.0"}}}),
    )

    entries: list[dict[str, Any]] = check_licenses.collect_entries(tmp_path)
    react: dict[str, Any] = next(e for e in entries if e["name"] == "react")

    assert react["sources"] == ["backend/package.json", "frontend/package.json"]
    assert react["version_hint"] == "19.3.1"  # first manifest wins


def test_render_notices_lists_all_sources() -> None:
    """The inventory joins every declaring manifest in one cell."""
    results: list[dict[str, Any]] = [{
        "name": "react",
        "ecosystem": "npm",
        "scope": "runtime",
        "spec": "*",
        "version": "19.3.1",
        "license": "MIT",
        "source": "backend/package.json",
        "sources": ["backend/package.json", "frontend/package.json"],
    }]

    rendered: str = check_licenses.render_notices(results)

    assert "backend/package.json, frontend/package.json" in rendered


def test_template_mirror_conflicts_detects_spec_drift(tmp_path: Path) -> None:
    """A template requirement with a different specifier is flagged.

    Args:
        tmp_path: Isolated synthetic repo root.
    """
    _write(tmp_path, "requirements.txt", "foo>=1.0\n")
    _write(tmp_path, "template/requirements.txt", "foo>=2.0\n")

    conflicts: list[str] = check_licenses.template_mirror_conflicts(tmp_path)

    assert len(conflicts) == 1
    assert "foo" in conflicts[0]


def test_template_mirror_conflicts_detects_lock_version_drift(tmp_path: Path) -> None:
    """A template lockfile pinning another version is flagged.

    Args:
        tmp_path: Isolated synthetic repo root.
    """
    _write(
        tmp_path,
        "frontend/package.json",
        json.dumps({"dependencies": {"react": "^19.0.0"}}),
    )
    _write(
        tmp_path,
        "frontend/package-lock.json",
        json.dumps({"packages": {"node_modules/react": {"version": "19.3.1"}}}),
    )
    _write(
        tmp_path,
        "template/frontend/package.json",
        json.dumps({"dependencies": {"react": "^19.0.0"}}),
    )
    _write(
        tmp_path,
        "template/frontend/package-lock.json",
        json.dumps({"packages": {"node_modules/react": {"version": "19.0.0"}}}),
    )

    conflicts: list[str] = check_licenses.template_mirror_conflicts(tmp_path)

    assert len(conflicts) == 1
    assert "react" in conflicts[0]


def test_template_mirror_conflicts_empty_when_in_sync(tmp_path: Path) -> None:
    """Identical root/template pairs produce no conflicts.

    Args:
        tmp_path: Isolated synthetic repo root.
    """
    _write(tmp_path, "requirements.txt", "foo>=1.0\n")
    _write(tmp_path, "template/requirements.txt", "foo>=1.0\n")

    assert check_licenses.template_mirror_conflicts(tmp_path) == []


def test_is_pypi_license_path_includes_licenses_dirs(tmp_path: Path) -> None:
    """Files under ``dist-info/licenses/`` count regardless of name.

    Args:
        tmp_path: Isolated directory holding a fake dist-info tree.
    """
    dist_info: Path = tmp_path / "pypdfium2-5.16.1.dist-info"
    bundled: Path = dist_info / "licenses" / "BUILD_LICENSES" / "pdfium.txt"
    bundled.parent.mkdir(parents=True)
    bundled.write_text("license text", encoding="utf-8")
    named: Path = dist_info / "licenses" / "LICENSES" / "Apache-2.0.txt"
    named.parent.mkdir(parents=True)
    named.write_text("license text", encoding="utf-8")

    assert forge._is_pypi_license_path(dist_info, bundled)
    assert forge._is_pypi_license_path(dist_info, named)


def test_strong_copyleft_offenders_rules() -> None:
    """Strong-only branches fail; dual-licensed and excepted pass."""
    components: dict[str, dict[str, Any]] = {
        "pkg:pypi/foo@1": {"name": "foo", "licenses": [{"expression": "GPL-3.0-only"}]},
        "pkg:npm/jszip@3.10.2": {
            "name": "jszip",
            "licenses": [{"expression": "(MIT OR GPL-3.0-or-later)"}],
        },
        "pkg:npm/@img/sharp-win32-x64@0.35.6": {
            "name": "@img/sharp-win32-x64",
            "licenses": [{"expression": "Apache-2.0 AND LGPL-3.0-or-later"}],
        },
        "pkg:pypi/html2text@2025.4.15": {
            "name": "html2text",
            "licenses": [{"expression": "GPL-3.0-or-later"}],
        },
        "pkg:pypi/matplotlib@3.11.2": {
            "name": "matplotlib",
            "licenses": [{"expression": "License agreement for matplotlib versions 1.3.0 and later ...."}],
        },
    }

    offenders: list[str] = forge._strong_copyleft_offenders(components)

    assert offenders == ["pkg:pypi/foo@1 (GPL-3.0-only)"]


def test_docker_collector_copies_build_licenses_and_offers(tmp_path: Path) -> None:
    """The Docker collector copies licenses/ trees and writes offers.

    Args:
        tmp_path: Isolated directory holding fake installed trees.
    """
    collector: ModuleType = _load_docker_collector()

    site_packages: Path = tmp_path / "site-packages"
    dist_info: Path = site_packages / "pypdfium2-5.16.1.dist-info"
    bundled: Path = dist_info / "licenses" / "BUILD_LICENSES" / "pdfium.txt"
    bundled.parent.mkdir(parents=True)
    bundled.write_text("pdfium license", encoding="utf-8")
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: pypdfium2\nVersion: 5.16.1\n"
        "License-Expression: BSD-3-Clause\n",
        encoding="utf-8",
    )

    node_modules: Path = tmp_path / "node_modules"
    pkg_dir: Path = node_modules / "@img" / "sharp-win32-x64"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "LICENSE").write_text("sharp license", encoding="utf-8")
    (pkg_dir / "package.json").write_text(
        json.dumps({
            "name": "@img/sharp-win32-x64",
            "version": "0.35.6",
            "license": "Apache-2.0 AND LGPL-3.0-or-later",
        }),
        encoding="utf-8",
    )

    out_dir: Path = tmp_path / "THIRD_PARTY_LICENSES"
    components: dict[str, dict[str, Any]] = {}
    collector._collect_pypi(site_packages, out_dir, components)
    collector._collect_npm("backend", node_modules, out_dir, components)

    copied: Path = (
        out_dir / "pypi" / "pypdfium2-5.16.1.dist-info"
        / "licenses" / "BUILD_LICENSES" / "pdfium.txt"
    )
    assert copied.is_file()
    offer: Path = (
        out_dir / "npm-backend" / "@img" / "sharp-win32-x64"
        / "LIBVIPS_SOURCE_OFFER.txt"
    )
    assert offer.is_file()
    assert "github.com/libvips/libvips" in offer.read_text(encoding="utf-8")
    assert "pkg:pypi/pypdfium2@5.16.1" in components
    assert collector._strong_copyleft_offenders(components) == []
