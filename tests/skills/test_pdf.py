"""Tests empíricos de la skill ``pdf`` (patrón docx/pdf)."""

from __future__ import annotations

from pathlib import Path

import fitz  # pymupdf
import pytest

from conftest import (
    all_py_scripts,
    has_forbidden,
    load_frontmatter,
    run_script,
    skill_dir,
)

SKILL = "pdf"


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


def _make_pdf(tmp_path: Path) -> Path:
    pdf = tmp_path / "in.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hola mundo PDF de prueba")
    doc.save(str(pdf))
    doc.close()
    return pdf


def test_check_fillable_fields_no_fields(tmp_path: Path):
    pdf = _make_pdf(tmp_path)
    result = run_script(SKILL, "check_fillable_fields.py", str(pdf))
    assert result.returncode == 0, result.stderr


def test_extract_form_field_info_no_fields(tmp_path: Path):
    pdf = _make_pdf(tmp_path)
    out = tmp_path / "out.json"
    result = run_script(SKILL, "extract_form_field_info.py", str(pdf), str(out))
    assert result.returncode == 0, result.stderr


def test_convert_pdf_to_images(tmp_path: Path):
    pdf = _make_pdf(tmp_path)
    out_dir = tmp_path / "imgs"
    result = run_script(SKILL, "convert_pdf_to_images.py", str(pdf), str(out_dir))
    assert result.returncode == 0, result.stderr
    created = list(out_dir.glob("*.png"))
    assert created, f"No se creó ninguna imagen en {out_dir}"
