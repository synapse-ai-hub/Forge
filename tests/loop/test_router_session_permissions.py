"""Tests for explicit per-session router resource selections."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.agent.loop.helpers import _router_tool_permissions, selection_to_router_perms
from backend.agent.utils import loop_helpers


def test_empty_session_selection_does_not_restore_router_task_floor() -> None:
    """Keep an explicitly empty session selection from granting agent calls.

    Returns:
        ``None``.
    """
    permissions = selection_to_router_perms({"agentes": [], "tools": [], "skills": [], "rag": []})

    assert "task" not in _router_tool_permissions(permissions)


def test_missing_session_selection_keeps_legacy_router_defaults() -> None:
    """Retain the global floor for sessions that have no saved selection.

    Returns:
        ``None``.
    """
    assert _router_tool_permissions(None)["task"] == "allow"


def test_empty_session_selection_returns_explicit_task_permission_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deny a task call even if the router model attempts it anyway.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    permissions = _router_tool_permissions(
        selection_to_router_perms(
            {"agentes": [], "tools": [], "skills": [], "rag": []}
        )
    )
    execute_native_tool = AsyncMock()
    fake_agent = SimpleNamespace(
        tools=SimpleNamespace(
            _current_tool_permissions=permissions,
            _execute_tool=execute_native_tool,
        )
    )
    monkeypatch.setattr(loop_helpers, "log_error", lambda *_args, **_kwargs: None)

    result = asyncio.run(
        loop_helpers.execute_tool(
            fake_agent,
            {"name": "task", "args": {"agent_name": "some-agent", "prompt": "run"}},
        )
    )

    assert result["status"] == "error"
    assert result["message"] == "Permission denied for tool 'task'."
    execute_native_tool.assert_not_awaited()
