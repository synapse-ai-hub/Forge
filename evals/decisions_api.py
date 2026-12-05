"""Client for the Gemini Decisions API used by creator evals."""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from typing import Any

import requests

from evals.schema import DECISION_MODEL


DECISIONS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/decisions"
DECISIONS_TIMEOUT_SECONDS = 15
MAX_DECISIONS_RATE_LIMIT_ATTEMPTS = 5
DECISIONS_RATE_LIMIT_BACKOFF_BASE_SECONDS = 2.0
DECISIONS_RATE_LIMIT_BACKOFF_MAX_SECONDS = 60.0
DECISIONS_RATE_LIMIT_ERROR = (
    "Se alcanzo el limite de peticiones del proveedor. "
    "Proba de nuevo en un minuto."
)
DECISIONS_REQUEST_ERROR = (
    "No se pudo evaluar con el proveedor de IA. "
    "Proba de nuevo en un minuto."
)

logger = logging.getLogger(__name__)


class DecisionsApiError(Exception):
    """Raised when the Gemini Decisions API is not configured or fails."""


def get_decisions_model() -> str:
    """Return the Decisions model selected by environment or the default.

    Returns:
        The value of ``GEMINI_DECISION_MODEL``, or ``gemini-decision-1``.
    """
    return os.getenv("GEMINI_DECISION_MODEL", "").strip() or DECISION_MODEL


def _is_decisions_rate_limit(error: Exception) -> bool:
    """Check whether a failed Decisions request was rate limited.

    Args:
        error: Exception raised while sending or validating the API response.

    Returns:
        True when the response or error indicates rate limiting.
    """
    response = getattr(error, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    text = str(error).lower()
    return any(
        marker in text
        for marker in ("429", "rate limit", "rate_limit", "resource_exhausted", "quota")
    )


def _rate_limit_delay(attempt: int) -> float:
    """Calculate Gandi's jittered exponential backoff for a retry.

    Args:
        attempt: Zero-based retry index.

    Returns:
        Delay in seconds, capped at 60 seconds before jitter.
    """
    delay = min(
        DECISIONS_RATE_LIMIT_BACKOFF_BASE_SECONDS * (2**attempt),
        DECISIONS_RATE_LIMIT_BACKOFF_MAX_SECONDS,
    )
    return delay * random.uniform(0.5, 1.5)


def _post_decisions(
    payload: dict[str, Any],
    api_key: str,
    warnings: list[str] | None,
) -> dict[str, Any]:
    """Send one Decisions payload, retrying rate limits as Gandi does.

    Args:
        payload: Model, input text, and typed question payload.
        api_key: Google API key sent in the ``x-goog-api-key`` header.
        warnings: Optional list that receives recovered-retry messages.

    Returns:
        Parsed JSON object from the Decisions API.

    Raises:
        DecisionsApiError: If the request fails or retries are exhausted.
    """
    last_error: Exception | None = None
    for attempt in range(MAX_DECISIONS_RATE_LIMIT_ATTEMPTS):
        try:
            response = requests.post(
                DECISIONS_ENDPOINT,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                timeout=DECISIONS_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            response_data = response.json()
            if not isinstance(response_data, dict):
                raise ValueError("Decisions API response must be a JSON object.")
            return response_data
        except (requests.RequestException, ValueError) as exc:
            if not _is_decisions_rate_limit(exc):
                raise DecisionsApiError(DECISIONS_REQUEST_ERROR) from exc
            last_error = exc
            delay = _rate_limit_delay(attempt)
            warning = (
                f"[DECISIONS] Rate limited (attempt "
                f"{attempt + 1}/{MAX_DECISIONS_RATE_LIMIT_ATTEMPTS}), "
                f"retrying in {delay:.1f}s."
            )
            logger.warning("%s", warning)
            if warnings is not None:
                warnings.append(warning)
            time.sleep(delay)

    raise DecisionsApiError(DECISIONS_RATE_LIMIT_ERROR) from last_error


async def request_decisions(
    input_text: str,
    questions: dict[str, Any],
    timeout_seconds: float | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Call Gemini Decisions directly using Gandi's request contract.

    Args:
        input_text: Text evaluated by the decision model.
        questions: Typed Decisions API questions, including instructions and
            criteria.
        timeout_seconds: Optional maximum duration for the complete request
            and retry sequence.
        warnings: Optional list that receives recovered-retry messages.

    Returns:
        Parsed JSON object from the Decisions API.

    Raises:
        DecisionsApiError: If the API key is missing or the API request fails.
        TimeoutError: If the complete operation exceeds ``timeout_seconds``.
    """
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key or api_key in {
        "your-google-key-here",
        "your-gemini-key-here",
    }:
        raise DecisionsApiError(
            "Proveedor de IA no configurado. Proba de nuevo en un minuto."
        )

    payload = {
        "model": get_decisions_model(),
        "input": input_text,
        "questions": questions,
    }
    operation = asyncio.to_thread(_post_decisions, payload, api_key, warnings)
    if timeout_seconds is None:
        return await operation
    try:
        return await asyncio.wait_for(operation, timeout=timeout_seconds)
    except TimeoutError as exc:
        raise TimeoutError(
            f"Gemini Decisions excedió {timeout_seconds:g} segundos."
        ) from exc
