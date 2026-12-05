"""Tests for the Gemini Decisions API request contract."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import Mock

import pytest
import requests

from evals import decisions_api


def _response(status_code: int, data: dict[str, Any]) -> requests.Response:
    """Create a JSON HTTP response for the mocked Decisions endpoint.

    Args:
        status_code: HTTP status code to expose.
        data: JSON response body.

    Returns:
        A configured ``requests.Response`` instance.
    """
    response = requests.Response()
    response.status_code = status_code
    response.url = decisions_api.DECISIONS_ENDPOINT
    response._content = json.dumps(data).encode("utf-8")
    return response


def test_post_decisions_uses_gemini_api_request_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Send the Gandi endpoint, payload, timeout, and API-key header.

    Args:
        monkeypatch: Pytest fixture used to replace the HTTP request.

    Returns:
        None.
    """
    payload = {
        "model": "gemini-decision-1",
        "input": '{"case": "sample"}',
        "questions": {"reply": {"type": "noul"}},
    }
    response_body = {"answers": {"reply": {"noul": 0.9}}}
    post = Mock(return_value=_response(200, response_body))
    monkeypatch.setattr(decisions_api.requests, "post", post)

    result = decisions_api._post_decisions(payload, "test-key", None)

    assert result == response_body
    post.assert_called_once_with(
        decisions_api.DECISIONS_ENDPOINT,
        json=payload,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": "test-key",
        },
        timeout=15,
    )


def test_request_decisions_uses_google_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read GOOGLE_API_KEY rather than a Gemini-specific environment name.

    Args:
        monkeypatch: Pytest fixture used to set environment variables.

    Returns:
        None.
    """
    monkeypatch.setenv("GOOGLE_API_KEY", "google-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "wrong-test-key")
    response_body = {"answers": {"reply": {"noul": 0.9}}}
    post = Mock(return_value=response_body)
    monkeypatch.setattr(decisions_api, "_post_decisions", post)

    result = asyncio.run(
        decisions_api.request_decisions(
            "input",
            {"reply": {"type": "noul"}},
        )
    )

    assert result == response_body
    post.assert_called_once_with(
        {
            "model": decisions_api.get_decisions_model(),
            "input": "input",
            "questions": {"reply": {"type": "noul"}},
        },
        "google-test-key",
        None,
    )


def test_post_decisions_retries_429_with_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retry a rate-limited request and record the recovered retry.

    Args:
        monkeypatch: Pytest fixture used to replace network and sleep calls.

    Returns:
        None.
    """
    response_body = {"answers": {"reply": {"noul": 0.9}}}
    post = Mock(
        side_effect=[
            _response(429, {"error": "rate limited"}),
            _response(200, response_body),
        ]
    )
    sleep = Mock()
    monkeypatch.setattr(decisions_api.requests, "post", post)
    monkeypatch.setattr(
        decisions_api,
        "_rate_limit_delay",
        Mock(return_value=2.0),
    )
    monkeypatch.setattr(decisions_api.time, "sleep", sleep)
    warnings: list[str] = []

    result = decisions_api._post_decisions({}, "test-key", warnings)

    assert result == response_body
    assert post.call_count == 2
    sleep.assert_called_once_with(2.0)
    assert len(warnings) == 1


def test_rate_limit_delay_uses_capped_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Apply Gandi's exponential delay before the configured jitter.

    Args:
        monkeypatch: Pytest fixture used to make jitter deterministic.

    Returns:
        None.
    """
    monkeypatch.setattr(
        decisions_api.random,
        "uniform",
        Mock(return_value=1.0),
    )

    assert [
        decisions_api._rate_limit_delay(attempt)
        for attempt in (0, 1, 2, 3, 4, 5)
    ] == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0]


def test_post_decisions_does_not_retry_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fail immediately for non-429 responses, matching Gandi's behavior.

    Args:
        monkeypatch: Pytest fixture used to replace the HTTP request.

    Returns:
        None.

    Raises:
        DecisionsApiError: If the API returns a non-retryable failure.
    """
    post = Mock(return_value=_response(503, {"error": "unavailable"}))
    monkeypatch.setattr(decisions_api.requests, "post", post)

    with pytest.raises(decisions_api.DecisionsApiError):
        decisions_api._post_decisions({}, "test-key", None)

    post.assert_called_once()
