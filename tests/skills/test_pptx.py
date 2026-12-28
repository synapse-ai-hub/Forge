"""Tests empíricos de la skill ``pptx`` (patrón docx/pdf)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from pptx import Presentation

from conftest import (
    SKILLS_ROOT,
    all_py_scripts,
    has_forbidden,
    load_frontmatter,
    needs_soffice,
    run_script,
    skill_dir,
)

SKILL = "pptx"


# ---------------------------------------------------------------------------
# Frontmatter (P1-P5 del procedimiento)
# ---------------------------------------------------------------------------

def test_frontmatter_keys():
    fm = load_frontmatter(SKILL)
    assert fm["name"] == SKILL
    assert fm["description"], "description obligatoria"
    assert "triggers" in fm, "triggers debe ir en primer nivel"
    assert "\n" not in fm["triggers"], "triggers en una sola línea"
    assert "," in fm["triggers"], "triggers separados por coma"


def test_no_forbidden_references():
    """Cero menciones a Claude/Anthropic, pdftoppm, bash, etc. (P5, P24)."""
    skill_md = skill_dir(SKILL) / "SKILL.md"
    hits = has_forbidden(skill_md.read_text(encoding="utf-8"))
    assert not hits, f"Referencias prohibidas en SKILL.md: {hits}"
    for script in all_py_scripts(SKILL):
        hits = has_forbidden(script.read_text(encoding="utf-8"))
        assert not hits, f"Referencias prohibidas en {script.name}: {hits}"


# ---------------------------------------------------------------------------
# Scripts compilan (Paso 7 del procedimiento)
# ---------------------------------------------------------------------------

def test_all_python_scripts_compile():
    for script in all_py_scripts(SKILL):
        import py_compile

        py_compile.compile(str(script), doraise=True)


# ---------------------------------------------------------------------------
# slide_text.py
# ---------------------------------------------------------------------------

def test_slide_text(tmp_path: Path):
    deck = tmp_path / "deck.pptx"
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0])
    prs.save(str(deck))

    result = run_script(SKILL, "slide_text.py", str(deck))
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "<!-- Slide number: 1 -->" in out
    # sin datos de gráficos ni tablas, solo marcadores de slide


# ---------------------------------------------------------------------------
# thumbnail.py (salida junto al input, nunca en scripts/)
# ---------------------------------------------------------------------------

@needs_soffice
def test_thumbnail(tmp_path: Path):
    deck = tmp_path / "deck.pptx"
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0])
    prs.save(str(deck))

    result = run_script(SKILL, "thumbnail.py", str(deck), "mi-grid")
    assert result.returncode == 0, result.stderr
    created = tmp_path / "mi-grid.jpg"
    assert created.is_file(), f"No se creó {created} (salió en scripts/ o no salió)"
    assert created.stat().st_size > 0


# ---------------------------------------------------------------------------
# office/validate.py
# ---------------------------------------------------------------------------

@needs_soffice
def test_validate_ok(tmp_path: Path):
    deck = tmp_path / "deck.pptx"
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0])
    prs.save(str(deck))

    result = run_script(SKILL, "office/validate.py", str(deck))
    assert result.returncode == 0, result.stderr


# ---------------------------------------------------------------------------
# office/unpack.py + office/pack.py (roundtrip)
# ---------------------------------------------------------------------------

@needs_soffice
def test_unpack_pack_roundtrip(tmp_path: Path):
    deck = tmp_path / "deck.pptx"
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[0])
    prs.save(str(deck))

    unpacked = tmp_path / "unpacked"
    r = run_script(SKILL, "office/unpack.py", str(deck), str(unpacked))
    assert r.returncode == 0, r.stderr
    assert (unpacked / "ppt" / "presentation.xml").is_file()

    out = tmp_path / "out.pptx"
    r = run_script(SKILL, "office/pack.py", str(unpacked), str(out))
    assert r.returncode == 0, r.stderr
    assert out.is_file()
    # zip válido y sin entradas de carpeta
    with zipfile.ZipFile(out) as zf:
        assert not any(i.is_dir() for i in zf.infolist())
