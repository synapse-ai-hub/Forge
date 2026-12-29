#!/usr/bin/env python3
"""Collect third-party license texts and an SBOM from installed trees.

This script runs inside the Docker build stages (see ``Dockerfile``) so
the final image carries the same license bundle as the zip produced by
``forge.py``: full license texts found in the installed packages plus a
CycloneDX SBOM covering direct and transitive components actually
present in the image. Standard library only; no network access.

Usage:
    python collect_licenses.py --node-modules backend=/app/backend/node_modules \
        --out-dir /app/THIRD_PARTY_LICENSES --sbom-out /app/sbom.cdx.json

    # Merge another stage's SBOM into an existing one (autocontained):
    python collect_licenses.py --merge-sbom /app/sbom.cdx.json /tmp/sbom-frontend.cdx.json
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import sysconfig
from collections.abc import Iterator
from email import policy
from email.message import Message
from email.parser import BytesParser
from pathlib import Path
from typing import Any

_LICENSE_FILE_PREFIXES: tuple[str, ...] = (
    "LICENSE", "LICENCE", "COPYING", "NOTICE", "THIRD-PARTY", "COPYRIGHT",
)


def _is_license_filename(name: str) -> bool:
    """Check whether a file name looks like a license/notice file.

    Args:
        name: The bare file name to classify (no directory part).

    Returns:
        ``True`` when the upper-cased name starts with one of
        ``_LICENSE_FILE_PREFIXES``.
    """
    return name.upper().startswith(_LICENSE_FILE_PREFIXES)


def _is_pypi_license_path(dist_info: Path, path: Path) -> bool:
    """Check whether a file inside ``*.dist-info`` is a license text.

    Args:
        dist_info: The ``*.dist-info`` directory the file belongs to.
        path: The file path, inside ``dist_info``.

    Returns:
        ``True`` for license-named files and for **every** file under a
        ``licenses/`` directory (whose file names are often the license
        ids themselves, e.g. pypdfium2's ``BUILD_LICENSES/pdfium.txt``
        or ``LICENSES/Apache-2.0.txt``, which a name-prefix check
        would miss).
    """
    rel_parts: tuple[str, ...] = path.relative_to(dist_info).parts
    if any(part.lower() == "licenses" for part in rel_parts[:-1]):
        return True
    return _is_license_filename(path.name)


_STRONG_COPYLEFT_RE: re.Pattern[str] = re.compile(
    r"\bAGPL\b|\bSSPL\b|\bBUSL\b|\bGPL\b|\bGPLV\d|\bCC-BY-SA\b"
    r"|\bGNU GENERAL PUBLIC LICENSE\b"
)


# Components allowed despite a strong-copyleft declaration, with the
# exception reason kept in lockstep with the note in NOTICE.
_STRONG_COPYLEFT_EXCEPTIONS: set[str] = {"html2text"}


def _strong_copyleft_offenders(
    components: dict[str, dict[str, Any]],
) -> list[str]:
    """Find shipped components declaring strong-copyleft licenses.

    Args:
        components: SBOM components keyed by package-url.

    Returns:
        Sorted ``"<purl> (<license>)"`` strings for every component
        that only offers strong-copyleft branches (GPL/AGPL/SSPL/BUSL/
        CC-BY-SA in every ``OR`` branch). Dual-licensed packages with
        a permissive branch (e.g. jszip ``MIT OR GPL-3.0``) pass, weak
        copyleft (LGPL/MPL) does not match (the word-boundary ``GPL``
        pattern does not fire inside ``LGPL``), long free-form license
        texts are only judged on their first 120 characters (where a
        declaration like PyInstaller's starts with its license), and
        ``_STRONG_COPYLEFT_EXCEPTIONS`` are excluded (documented in
        NOTICE).
    """
    offenders: list[str] = []
    for purl in sorted(components):
        comp: dict[str, Any] = components[purl]
        if str(comp.get("name", "")).lower() in _STRONG_COPYLEFT_EXCEPTIONS:
            continue
        for lic in comp.get("licenses", []):
            expr: str = str(
                lic.get("expression") or (lic.get("license") or {}).get("name", "")
            )
            if not expr:
                continue
            window: str = expr if len(expr) <= 120 else expr[:120]
            branches: list[str] = re.split(r"\s+OR\s+", window.upper())
            if branches and all(_STRONG_COPYLEFT_RE.search(b) for b in branches):
                offenders.append(f"{purl} ({expr})")
    return offenders


def _html2text_source_offer_text(dist_info_name: str) -> str:
    """Build the written source offer for the html2text component.

    Args:
        dist_info_name: The ``*.dist-info`` directory name, e.g.
            ``"html2text-2025.4.15.dist-info"``.

    Returns:
        The text of the ``SOURCE_OFFER.txt`` file placed next to the
        collected html2text license texts in the bundle.
    """
    return (
        f"{dist_info_name}: html2text (GPL-3.0-or-later, via markitdown)\n"
        "\n"
        "This distribution conveys the html2text library, declared by\n"
        "its maintainers under GPL-3.0-or-later, as a transitive\n"
        "dependency of markitdown. Its license text is collected next\n"
        "to this file in THIRD_PARTY_LICENSES/. The complete\n"
        "corresponding source code is available from the project page\n"
        "linked on PyPI:\n"
        "\n"
        "    https://pypi.org/project/html2text/\n"
    )


def _libvips_source_offer_text(rel_pkg: str) -> str:
    """Build the written source offer for a conveyed libvips package.

    Args:
        rel_pkg: The package path inside ``node_modules``, e.g.
            ``"@img/sharp-libvips-win32-x64"``.

    Returns:
        The text of the ``LIBVIPS_SOURCE_OFFER.txt`` file placed next
        to the collected libvips license texts in the bundle.
    """
    return (
        f"{rel_pkg}: libvips binaries (LGPL-3.0-or-later)\n"
        "\n"
        "This distribution conveys unmodified prebuilt libvips binaries\n"
        "as shipped by the sharp-libvips project (separate, replaceable\n"
        "files; dynamically linked from sharp). libvips is used under\n"
        "the GNU Lesser General Public License v3.0 or later. The\n"
        "complete corresponding source code of libvips is available from\n"
        "the libvips project:\n"
        "\n"
        "    https://github.com/libvips/libvips\n"
        "\n"
        "and the prebuilt packaging used here from:\n"
        "\n"
        "    https://github.com/lovell/sharp-libvips\n"
        "\n"
        "GPL and LGPL texts and libvips copyright notices are collected\n"
        "next to this file in THIRD_PARTY_LICENSES/.\n"
    )


def _iter_node_package_dirs(node_modules: Path) -> Iterator[Path]:
    """Yield every package directory under a ``node_modules`` tree.

    Args:
        node_modules: Path of the ``node_modules`` directory to scan.

    Yields:
        Each direct child directory that contains a ``package.json``,
        including one level of ``@scope`` directories. Yields nothing
        when ``node_modules`` does not exist.
    """
    if not node_modules.is_dir():
        return
    for child in sorted(node_modules.iterdir()):
        if not child.is_dir():
            continue
        if child.name.startswith("@"):
            for sub in sorted(child.iterdir()):
                if sub.is_dir() and (sub / "package.json").is_file():
                    yield sub
        elif (child / "package.json").is_file():
            yield child


def _npm_license_string(raw: Any) -> str:
    """Normalize an npm ``license``/``licenses`` field to a string.

    Args:
        raw: The raw ``package.json`` value: a string, a
            ``{"type": ...}`` object, a list of such objects, or
            anything else.

    Returns:
        The license expression as a string, or an empty string when
        the package declares no license.
    """
    if isinstance(raw, dict):
        return str(raw.get("type", ""))
    if isinstance(raw, list):
        parts: list[str] = [
            str(i.get("type", "")) if isinstance(i, dict) else str(i)
            for i in raw
        ]
        return " OR ".join(p for p in parts if p)
    return str(raw or "")


def _component(
    name: str, version: str, license_str: str, ecosystem: str, author: str = ""
) -> dict[str, Any] | None:
    """Build one CycloneDX library component dict.

    Args:
        name: Package name as declared in its metadata.
        version: Declared version, or ``""`` when unknown.
        license_str: Declared license expression, or ``""``.
        ecosystem: ``"pypi"`` or ``"npm"`` (package-url scheme).
        author: Declared author/maintainer, or ``""``.

    Returns:
        The component dict, or ``None`` when ``name`` is empty.
    """
    if not name:
        return None
    purl: str = (
        f"pkg:{ecosystem}/{name}@{version}" if version else f"pkg:{ecosystem}/{name}"
    )
    comp: dict[str, Any] = {"type": "library", "name": name, "purl": purl}
    if version:
        comp["version"] = version
    if license_str:
        comp["licenses"] = [{"expression": license_str}]
    if author:
        comp["properties"] = [{"name": "author", "value": author}]
    return comp


def _collect_pypi(
    site_packages: Path, out_dir: Path, components: dict[str, dict[str, Any]]
) -> None:
    """Copy PyPI license files and register SBOM components.

    Args:
        site_packages: Directory holding ``*.dist-info`` package trees.
        out_dir: Bundle root; license files land under
            ``out_dir/pypi/<dist-info name>/...``.
        components: SBOM component map keyed by package-url, mutated
            in place (first entry per package-url wins).
    """
    if not site_packages.is_dir():
        return
    for dist_info in sorted(site_packages.glob("*.dist-info")):
        for f in sorted(dist_info.rglob("*")):
            if f.is_file() and _is_pypi_license_path(dist_info, f):
                dest: Path = (
                    out_dir / "pypi" / dist_info.name
                    / f.relative_to(dist_info)
                )
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(f), str(dest))
        if dist_info.name.lower().startswith("html2text"):
            offer_path: Path = (
                out_dir / "pypi" / dist_info.name / "SOURCE_OFFER.txt"
            )
            offer_path.parent.mkdir(parents=True, exist_ok=True)
            offer_path.write_text(
                _html2text_source_offer_text(dist_info.name), encoding="utf-8"
            )

        meta_file: Path = dist_info / "METADATA"
        if not meta_file.is_file():
            continue
        try:
            msg: Message = BytesParser(policy=policy.default).parsebytes(
                meta_file.read_bytes()
            )
        except Exception:
            continue
        license_str: str = (
            str(msg.get("License-Expression") or "")
            or str(msg.get("License") or "")
        )
        if license_str.lower() in ("unknown", "n/a"):
            license_str = ""
        author: str = str(msg.get("Author") or msg.get("Maintainer") or "")
        comp: dict[str, Any] | None = _component(
            str(msg.get("Name") or ""), str(msg.get("Version") or ""),
            license_str, "pypi", author,
        )
        if comp is not None:
            components.setdefault(str(comp["purl"]), comp)


def _collect_npm(
    label: str,
    node_modules: Path,
    out_dir: Path,
    components: dict[str, dict[str, Any]],
) -> None:
    """Copy Node license files and register SBOM components.

    Args:
        label: Short label for this tree (``"backend"``/``"frontend"``);
            license files land under ``out_dir/npm-<label>/<package>/``.
        node_modules: The ``node_modules`` directory to scan.
        out_dir: Bundle root directory.
        components: SBOM component map keyed by package-url, mutated
            in place (first entry per package-url wins).
    """
    for pkg_dir in _iter_node_package_dirs(node_modules):
        rel_pkg: str = pkg_dir.relative_to(node_modules).as_posix()
        for f in sorted(pkg_dir.iterdir()):
            if f.is_file() and _is_license_filename(f.name):
                dest: Path = out_dir / f"npm-{label}" / rel_pkg / f.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(f), str(dest))
        if "sharp-libvips" in rel_pkg or rel_pkg.startswith("@img/sharp-"):
            offer_path: Path = (
                out_dir / f"npm-{label}" / rel_pkg / "LIBVIPS_SOURCE_OFFER.txt"
            )
            offer_path.parent.mkdir(parents=True, exist_ok=True)
            offer_path.write_text(
                _libvips_source_offer_text(rel_pkg), encoding="utf-8"
            )

        try:
            data: dict[str, Any] = json.loads(
                (pkg_dir / "package.json").read_text(encoding="utf-8")
            )
        except (json.JSONDecodeError, OSError):
            continue
        author_raw: Any = data.get("author")
        author_name: str
        if isinstance(author_raw, dict):
            author_name = str(author_raw.get("name", ""))
        elif isinstance(author_raw, str):
            author_name = author_raw
        else:
            author_name = ""
        comp: dict[str, Any] | None = _component(
            str(data.get("name") or pkg_dir.name),
            str(data.get("version") or ""),
            _npm_license_string(data.get("license") or data.get("licenses")),
            "npm", author_name,
        )
        if comp is not None:
            components.setdefault(str(comp["purl"]), comp)


def _merge_sboms(paths: list[str]) -> int:
    """Merge CycloneDX documents, keeping the first entry per component.

    Args:
        paths: SBOM file paths. The first is the base document and is
            overwritten with the merged result; the rest contribute
            components whose package-url is not already present.

    Returns:
        ``0`` on success.
    """
    base_path: Path = Path(paths[0])
    base: dict[str, Any] = json.loads(base_path.read_text(encoding="utf-8"))
    merged: dict[str, dict[str, Any]] = {
        str(c.get("purl", "")): c for c in base.get("components", [])
    }
    for other in paths[1:]:
        data: dict[str, Any] = json.loads(Path(other).read_text(encoding="utf-8"))
        for comp in data.get("components", []):
            purl: str = str(comp.get("purl", ""))
            if purl and purl not in merged:
                merged[purl] = comp
    base["components"] = [merged[k] for k in sorted(merged)]
    base_path.write_text(
        json.dumps(base, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Merged SBOM: {len(merged)} components -> {base_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Collect the license bundle and SBOM, or merge existing SBOMs.

    Args:
        argv: Optional argument list; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success; ``1`` when no input tree was found or a
        shipped component declares strong copyleft.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--site-packages",
        action="append",
        default=None,
        metavar="PATH",
        help="Python site-packages dir (repeatable; default: this "
             "interpreter's purelib).",
    )
    parser.add_argument(
        "--node-modules",
        action="append",
        default=[],
        metavar="LABEL=PATH",
        help="Node tree to collect, e.g. backend=/app/backend/node_modules.",
    )
    parser.add_argument(
        "--out-dir",
        default="",
        metavar="PATH",
        help="Bundle root for license texts (THIRD_PARTY_LICENSES).",
    )
    parser.add_argument(
        "--sbom-out",
        default="",
        metavar="PATH",
        help="Where to write the CycloneDX SBOM JSON.",
    )
    parser.add_argument(
        "--merge-sbom",
        nargs="+",
        default=None,
        metavar="PATH",
        help="Merge mode: first path is the base SBOM (overwritten), "
             "remaining paths contribute new components.",
    )
    args = parser.parse_args(argv)

    if args.merge_sbom:
        return _merge_sboms(args.merge_sbom)
    if not args.out_dir or not args.sbom_out:
        parser.error("--out-dir and --sbom-out are required outside --merge-sbom mode")

    site_packages_list: list[Path] = (
        [Path(p) for p in args.site_packages]
        if args.site_packages
        else [Path(sysconfig.get_paths().get("purelib", ""))]
    )
    out_dir: Path = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    components: dict[str, dict[str, Any]] = {}

    for site_packages in site_packages_list:
        _collect_pypi(site_packages, out_dir, components)
    for spec in args.node_modules:
        label: str
        raw_path: str
        if "=" not in spec:
            parser.error(f"--node-modules expects LABEL=PATH, got: {spec}")
        label, raw_path = spec.split("=", 1)
        _collect_npm(label, Path(raw_path), out_dir, components)

    if not components:
        print("WARNING: no components found in the given trees", file=sys.stderr)
        return 1

    offenders: list[str] = _strong_copyleft_offenders(components)
    if offenders:
        for offender in offenders:
            print(f"Strong copyleft in shipped component: {offender}", file=sys.stderr)
        print(
            "Refusing to build: strong-copyleft transitive dependencies found.",
            file=sys.stderr,
        )
        return 1

    sbom: dict[str, Any] = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "metadata": {
            "note": (
                "Generated by docker/collect_licenses.py from the "
                "installed site-packages and node_modules trees "
                "(direct + transitive). License strings are as declared "
                "by each package."
            ),
        },
        "components": [components[k] for k in sorted(components)],
    }
    Path(args.sbom_out).write_text(
        json.dumps(sbom, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Collected {len(components)} components -> {args.sbom_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
