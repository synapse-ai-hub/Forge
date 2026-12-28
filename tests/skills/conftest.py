"""Fixtures y helpers compartidos para los tests de las skills (docx, pdf, pptx, xlsx)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from docx import Document

SKILLS_ROOT = Path(__file__).resolve().parents[2] / "backend" / "agent" / "seeds" / "skills"
PYTHON = sys.executable

# Palabras que ninguna skill adaptada puede contener (patrón P24/P52 del
# procedimiento de produccion).
FORBIDDEN = [
    "claude",
    "anthropic",
    "~/.claude",
    "pdftoppm",
    "bash",
    "chmod +x",
    "LD_PRELOAD",
]


def skill_dir(name: str) -> Path:
    return SKILLS_ROOT / name


def load_frontmatter(name: str) -> dict[str, str]:
    """Lee el bloque ``--- ... ---`` del ``SKILL.md`` de una skill.

    Solo claves de primer nivel, igual que hace
    ``backend.agent.utils.skill_loader._parse_frontmatter``.
    """
    skill_md = skill_dir(name) / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    result: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line or line[0].isspace():
            continue
        if ":" in line:
            key, _, value = line.partition(":")
            result[key.strip()] = value.strip().strip('"').strip("'")
    return result


def run_script(skill: str, script: str, *args: str) -> subprocess.CompletedProcess:
    """Ejecuta un script de una skill como lo hace la tool `script`.

    CWD = carpeta ``scripts/`` de la skill y rutas de archivos absolutas.
    """
    scripts_dir = skill_dir(skill) / "scripts"
    cmd = [PYTHON, str(scripts_dir / script), *args]
    return subprocess.run(cmd, cwd=str(scripts_dir), capture_output=True, text=True)


def all_py_scripts(skill: str) -> list[Path]:
    scripts_dir = skill_dir(skill) / "scripts"
    return sorted(p for p in scripts_dir.rglob("*.py") if p.parent.name != "__pycache__")


def has_forbidden(text: str) -> list[str]:
    low = text.lower()
    return [word for word in FORBIDDEN if word in low]


def soffice_available() -> bool:
    import os
    import shutil

    if shutil.which("soffice"):
        return True
    if os.name == "nt":
        for candidate in (
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ):
            if os.path.isfile(candidate):
                return True
    return False


needs_soffice = pytest.mark.skipif(not soffice_available(), reason="LibreOffice no instalado")


def make_docx(tmp_path: Path, filename: str = "in.docx") -> Path:
    """Crea un .docx válido con python-docx y corrige el <w:zoom> que
    python-docx escribe sin el atributo requerido w:percent (lo que
    haría fallar a validate.py por un error del documento, no de la skill)."""
    import zipfile

    doc = tmp_path / filename
    Document().save(str(doc))
    # Leer todo el contenido del ZIP en memoria antes de reescribirlo
    with zipfile.ZipFile(doc, "r") as zin:
        items = [(item.filename, zin.read(item.filename)) for item in zin.infolist()]
    settings = dict(items).get("word/settings.xml", b"").decode("utf-8")
    if "<w:zoom" in settings and 'w:percent=' not in settings:
        settings = settings.replace("<w:zoom", '<w:zoom w:percent="100"', 1)
        with zipfile.ZipFile(doc, "w", zipfile.ZIP_DEFLATED) as zout:
            for name, data in items:
                if name == "word/settings.xml":
                    data = settings.encode("utf-8")
                zout.writestr(name, data)
    return doc
