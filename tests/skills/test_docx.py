"""Tests empíricos de la skill ``docx`` (patrón docx/pdf)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from docx import Document

from conftest import (
    all_py_scripts,
    has_forbidden,
    load_frontmatter,
    make_docx,
    needs_soffice,
    run_script,
    skill_dir,
)

SKILL = "docx"


def test_frontmatter_keys():
    fm = load_frontmatter(SKILL)
    assert fm["name"] == SKILL
    assert fm["description"], "description obligatoria"
    assert "triggers" in fm, "triggers debe ir en primer nivel"
    assert "\n" not in fm["triggers"], "triggers en una sola línea"
    assert "," in fm["triggers"], "triggers separados por coma"


def test_no_forbidden_references():
    skill_md = skill_dir(SKILL) / "SKILL.md"
    hits = has_forbidden(skill_md.read_text(encoding="utf-8"))
    assert not hits, f"Referencias prohibidas en SKILL.md: {hits}"
    for script in all_py_scripts(SKILL):
        hits = has_forbidden(script.read_text(encoding="utf-8"))
        assert not hits, f"Referencias prohibidas en {script.name}: {hits}"


def test_all_python_scripts_compile():
    for script in all_py_scripts(SKILL):
        import py_compile

        py_compile.compile(str(script), doraise=True)


def test_docx_path_reports_missing_module():
    """docx_path.py falla con código 1 y mensaje claro si falta el módulo."""
    result = run_script(SKILL, "docx_path.py")
    assert result.returncode == 1
    assert "docx module not found" in result.stderr or "SYNAPSE_PROJECT_ROOT" in result.stderr


@needs_soffice
def test_unpack_pack_roundtrip(tmp_path: Path):
    doc = tmp_path / "in.docx"
    Document().save(str(doc))

    unpacked = tmp_path / "unpacked"
    r = run_script(SKILL, "office/unpack.py", str(doc), str(unpacked))
    assert r.returncode == 0, r.stderr
    assert (unpacked / "word" / "document.xml").is_file()

    out = tmp_path / "out.docx"
    r = run_script(SKILL, "office/pack.py", str(unpacked), str(out))
    assert r.returncode == 0, r.stderr
    assert out.is_file()
    with zipfile.ZipFile(out) as zf:
        assert not any(i.is_dir() for i in zf.infolist())


@needs_soffice
def test_validate_ok(tmp_path: Path):
    doc = make_docx(tmp_path, "in.docx")

    result = run_script(SKILL, "office/validate.py", str(doc))
    assert result.returncode == 0, result.stderr
