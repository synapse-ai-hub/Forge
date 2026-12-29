"""Tests for the attribution shipped with the adapted Anthropic skills.

Covers ``backend/agent/seeds/skills/{docx,pdf,pptx,xlsx}``: each
adapted skill must carry the upstream Apache-2.0 license text, a
NOTICE naming Anthropic as origin, a ``license:`` frontmatter field
and modification notices in its scripts. ``doc-coauthoring`` upstream
carries no license at all, so the shipped copy is an own rewrite under
Apache-2.0 with no upstream text.
"""

from __future__ import annotations

from pathlib import Path

_APACHE_SKILLS: tuple[str, ...] = ("docx", "pdf", "pptx", "xlsx")
_SKILLS_DIR: Path = (
    Path(__file__).resolve().parents[2]
    / "backend" / "agent" / "seeds" / "skills"
)
_MODIFIED_MARKER: str = "Modified by SYNAPSE AI SAS"


def test_adapted_skills_ship_license_and_notice() -> None:
    """Each adapted skill ships the Apache text and an attribution NOTICE."""
    for skill in _APACHE_SKILLS:
        folder: Path = _SKILLS_DIR / skill
        license_path: Path = folder / "LICENSE.txt"
        assert license_path.is_file(), f"{skill}: LICENSE.txt missing"
        license_text: str = license_path.read_text(encoding="utf-8")
        assert "Apache License" in license_text
        assert "Version 2.0" in license_text

        notice_path: Path = folder / "NOTICE"
        assert notice_path.is_file(), f"{skill}: NOTICE missing"
        notice_text: str = notice_path.read_text(encoding="utf-8")
        assert "Anthropic" in notice_text
        assert "Apache-2.0" in notice_text
        assert "github.com/anthropics/skills" in notice_text


def test_adapted_skills_mark_modified_files() -> None:
    """SKILL.md declares the license and every script states it changed."""
    for skill in _APACHE_SKILLS:
        folder: Path = _SKILLS_DIR / skill
        skill_md: str = (folder / "SKILL.md").read_text(encoding="utf-8")
        frontmatter: str = skill_md.split("---")[1]
        assert "license: Complete terms in LICENSE.txt" in frontmatter
        assert "adapted-from:" in frontmatter
        assert "modified-by:" in frontmatter
        assert "Anthropic" in frontmatter
        # The change notice lives in frontmatter metadata, not in the
        # skill body the agent reads (token noise).
        assert "**Adaptado:**" not in skill_md

        scripts: list[Path] = [
            p for p in folder.rglob("*.py") if "__pycache__" not in p.parts
        ]
        assert scripts, f"{skill}: expected adapted scripts"
        for script in scripts:
            head: str = "\n".join(
                script.read_text(encoding="utf-8", errors="ignore").splitlines()[:3]
            )
            assert _MODIFIED_MARKER in head, f"{script}: modification notice missing"


def test_doc_coauthoring_is_own_work() -> None:
    """The shipped doc-coauthoring skill is our own Apache-2.0 text.

    Upstream (anthropics/skills) ships that skill with no license at
    all, so this repo carries its own rewrite instead of the adapted
    upstream text: it must declare Apache-2.0 and carry no Anthropic
    attribution/adaptation notice.
    """
    skill_md: Path = _SKILLS_DIR / "doc-coauthoring" / "SKILL.md"
    assert skill_md.is_file()
    content: str = skill_md.read_text(encoding="utf-8")
    frontmatter: str = content.split("---")[1]
    assert "license: Apache-2.0" in frontmatter
    assert "Anthropic" not in content
    assert "github.com/anthropics/skills" not in content
    assert "Adaptado" not in content
