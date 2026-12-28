"""Tests for ``requires_shell`` skill-permission semantics."""

from __future__ import annotations

import pytest

from backend.agent.utils.skill_loader import requires_shell


@pytest.mark.parametrize(
    ("skill_permissions", "expected"),
    [
        (None, False),
        ({}, False),
        ({"docx": "allow"}, True),
        ({"docx": "deny"}, False),
        ({"docx": "ask"}, False),
        ({"*": "allow"}, True),
        ({"doc*": "allow"}, True),
        ({"other": "allow"}, False),
        ({"other": "allow", "docx": "allow"}, True),
        ({"*": "allow", "docx": "deny"}, False),
    ],
)
def test_requires_shell(skill_permissions: dict | None, expected: bool) -> None:
    """Shell activates only when a shell-required skill is effectively allowed.

    Args:
        skill_permissions: Skill permission mapping under test.
        expected: Expected ``requires_shell`` result.

    Returns:
        ``None``.
    """
    assert requires_shell(skill_permissions) is expected
