"""Missing decision model (404): detection, clean user message and silent approval.

Covers the new 404 flow without any LLM call: the shared detector
(``_is_model_not_found``), the ``DecisionMixin.decision`` mapping of a dead
slug to a disabled model, and ``judge_run`` approving silently (without any
notification) when the configured decision model does not exist — only the
run's own result notification is emitted by the service.
``log_error`` is stubbed, so no database is touched.
"""

from __future__ import annotations

import asyncio
import sys
import types
from collections.abc import Coroutine
from typing import Any

import pytest

from backend.agent.llm import decision as decision_mod
from backend.agent.llm.decision import (
    DECISION_MODEL_NOT_FOUND_PREFIX,
    DecisionMixin,
    _is_model_not_found,
)
from backend.agent.utils import provider_keys
from backend.agent.utils import workflow_judge as judge


def _run(coro: Coroutine[Any, Any, Any]) -> Any:
    """Run a coroutine to completion.

    Args:
        coro: Coroutine to run.

    Returns:
        Its result.
    """
    return asyncio.run(coro)


def _not_found_response() -> dict[str, Any]:
    """Build the contract answer of a decision call with a dead slug.

    Returns:
        A success response with ``available`` False and the marker prefix.
    """
    return {
        "status": "success",
        "message": f"{DECISION_MODEL_NOT_FOUND_PREFIX} 404: model 'dead-slug' not found",
        "data": {"available": False, "answers": None, "model": None, "provider": None},
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "total_time": 0},
    }


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Error 404: model 'x' not found", True),
        ("404 Not Found", True),
        ("model not found", True),
        ("MODEL NOT FOUND", True),
        ("request failed with status 404", True),
        ("timeout after 30s", False),
        ("rate limit 429 exceeded", False),
        ("connection reset by peer", False),
        ("error 14040", False),
        ("", False),
    ],
)
def test_is_model_not_found(message: str, expected: bool) -> None:
    """Detect 404 / not-found answers and nothing else.

    Args:
        message: Exception text of the failed call.
        expected: Whether it means the model slug does not exist.
    """
    assert _is_model_not_found(message) is expected


def test_is_model_not_found_empty() -> None:
    """Treat a missing message as a generic failure."""
    assert _is_model_not_found(None) is False  # type: ignore[arg-type]


class _DecisionAgent(DecisionMixin):
    """Minimal host for ``DecisionMixin.decision`` without the real agent."""

    def __init__(self) -> None:
        """Configure an enabled decision model with a dead slug."""
        self.decision_enabled = True
        self.decision_provider = "typesafe"
        self.decision_model = "dead-slug"

    def _record_spend(self, *args: Any, **kwargs: Any) -> None:
        """Ignore the spend record.

        Args:
            *args: Positional arguments (ignored).
            **kwargs: Keyword arguments (ignored).
        """


def _install_fake_sdk(monkeypatch: pytest.MonkeyPatch, failure: Exception) -> None:
    """Install a fake ``typesafe_sdk`` whose call raises ``failure``.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        failure: Exception the fake ``system_one`` raises.
    """
    module = types.ModuleType("typesafe_sdk")

    class _Client:
        """Fake async client that always fails the same way."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            """Accept any constructor arguments.

            Args:
                *args: Positional arguments (ignored).
                **kwargs: Keyword arguments (ignored).
            """

        async def system_one(self, *args: Any, **kwargs: Any) -> Any:
            """Raise the configured failure.

            Args:
                *args: Positional arguments (ignored).
                **kwargs: Keyword arguments (ignored).

            Raises:
                Exception: The configured failure.
            """
            raise failure

        async def close(self) -> None:
            """Do nothing."""

    module.AsyncTypeSafeClient = _Client
    module.Choice = lambda **kwargs: object()  # noqa: E731
    module.Noul = lambda **kwargs: object()  # noqa: E731
    module.Score = lambda **kwargs: object()  # noqa: E731
    monkeypatch.setitem(sys.modules, "typesafe_sdk", module)
    monkeypatch.setattr(
        provider_keys, "get_decision_provider", lambda provider_id: {"sdk_base_url": "http://x"}
    )
    monkeypatch.setattr(provider_keys, "get_decision_key", lambda provider_id: "k")


def test_decision_maps_missing_model_to_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Map a 404 of the decision call to a disabled model with a marker message."""
    _install_fake_sdk(monkeypatch, Exception("404: model 'dead-slug' not found"))
    logged: list[tuple[str, str]] = []
    monkeypatch.setattr(
        decision_mod, "log_error", lambda message, source="": logged.append((message, source))
    )

    response = _run(_DecisionAgent().decision({"w": "w"}, {"done": {"type": "noul"}}))

    assert response["status"] == "success"
    assert str(response["message"]).startswith(DECISION_MODEL_NOT_FOUND_PREFIX)
    assert (response["data"] or {}).get("available") is False
    assert (response["data"] or {}).get("model") is None
    assert logged and logged[0][0] == "404: model 'dead-slug' not found"


def test_decision_keeps_error_path_for_transient_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep the error path when the failure is not a missing model."""
    _install_fake_sdk(monkeypatch, TimeoutError("timeout after 30s"))
    monkeypatch.setattr(decision_mod, "log_error", lambda *args, **kwargs: None)

    response = _run(_DecisionAgent().decision({"w": "w"}, {"done": {"type": "noul"}}))

    assert response["status"] == "error"
    assert response["message"] == "timeout after 30s"


class _JudgeAgent:
    """Fake agent whose decision model slug does not exist."""

    decision_ready = True
    default_model = None
    provider = None

    def __init__(self, response: dict[str, Any]) -> None:
        """Store the decision answer to return.

        Args:
            response: Contract answer of ``decision``.
        """
        self._response = response

    def prompt(self, name: str, **kwargs: Any) -> str:
        """Return an empty prompt.

        Args:
            name: Prompt name (ignored).
            **kwargs: Extra arguments (ignored).

        Returns:
            An empty string.
        """
        return ""

    async def decision(self, state: Any, questions: Any) -> dict[str, Any]:
        """Return the configured decision answer.

        Args:
            state: Decision state (ignored).
            questions: Decision questions (ignored).

        Returns:
            The configured decision answer.
        """
        return self._response


def test_judge_run_approves_silently_on_missing_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Approve without any notification when the decision slug does not exist.

    Only the run's own result notification may reach the user; a missing
    decision model must not produce an extra one.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    notified: list[Any] = []

    async def _notify(**kwargs: Any) -> None:
        """Record the notification call.

        Args:
            **kwargs: Notification arguments.
        """
        notified.append(kwargs)

    monkeypatch.setattr(
        "backend.agent.utils.notifications_helpers.notify", _notify, raising=False
    )
    monkeypatch.setattr(judge, "log_error", lambda *args, **kwargs: None)
    agent = _JudgeAgent(_not_found_response())

    ok, reason = _run(
        judge.judge_run(agent, "wf", "run1", "desc", [{"id": "a", "type": "run"}], {"a": "ok"}, "fin")
    )

    assert (ok, reason) == (True, "")
    assert notified == [], "a missing decision model must not notify on its own"
