"""Tests empíricos de la skill ``xlsx`` (patrón docx/pdf)."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from conftest import (
    all_py_scripts,
    has_forbidden,
    load_frontmatter,
    needs_soffice,
    run_script,
    skill_dir,
    soffice_available,
)

SKILL = "xlsx"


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


def _make_xlsx(tmp_path: Path) -> Path:
    xlsx = tmp_path / "modelo.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Hoja1"
    ws["A1"] = 10
    ws["A2"] = 20
    ws["A3"] = "=A1+A2"
    wb.save(str(xlsx))
    return xlsx


@needs_soffice
def test_recalc_ok(tmp_path: Path):
    xlsx = _make_xlsx(tmp_path)
    result = run_script(SKILL, "recalc.py", str(xlsx))
    assert result.returncode == 0, result.stderr
    import json

    data = json.loads(result.stdout)
    assert "status" in data
    assert data["status"] in ("success", "errors_found")


def test_recalc_graceful_without_soffice(tmp_path: Path):
    if soffice_available():
        pytest.skip("LibreOffice instalado: se cubre por test_recalc_ok")
    xlsx = _make_xlsx(tmp_path)
    result = run_script(SKILL, "recalc.py", str(xlsx))
    assert result.returncode == 1
    import json

    data = json.loads(result.stdout)
    assert "error" in data
    assert "LibreOffice" in data["error"] or "soffice" in data["error"]
