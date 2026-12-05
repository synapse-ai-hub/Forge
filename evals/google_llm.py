"""Direct Google GenAI text calls for creator evaluation workflows."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from typing import Any

from google import genai
from google.genai import types

from backend.agent.loop.constants import LLM_BACKOFF_BASE_SECONDS, MAX_LLM_RETRIES
from backend.agent.utils.rate_limit_handler import (
    classify_error_category,
    get_retry_delay,
)
from evals.operation_delay import ModelOperationDelay


logger = logging.getLogger(__name__)


class GoogleLlmError(RuntimeError):
    """Raised when a direct Google GenAI text operation fails."""


async def generate_google_content(
    *,
    model: str,
    contents: str,
    throttle: ModelOperationDelay,
    timeout_seconds: float,
    operation_name: str,
    warnings: list[str] | None = None,
    system_instruction: str | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    json_output: bool = False,
) -> str:
    """Generate text directly through Google GenAI with app retry behavior.

    Args:
        model: Google model identifier.
        contents: User input sent as the model contents.
        throttle: Shared spacing between distinct model operations.
        timeout_seconds: Maximum duration of each API attempt.
        operation_name: Label used in retry and error messages.
        warnings: Optional list that receives recovered-retry messages.
        system_instruction: Optional system instruction for the model.
        temperature: Optional sampling temperature.
        top_p: Optional nucleus-sampling value.
        json_output: Whether to request an ``application/json`` response.

    Returns:
        The generated response text, or an empty string if no text was returned.

    Raises:
        GoogleLlmError: If Google credentials are missing or an API attempt
            fails without a recoverable retry.
        TimeoutError: If an API attempt exceeds ``timeout_seconds``.
    """
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key or api_key in {"your-google-key-here", "your-gemini-key-here"}:
        raise GoogleLlmError("GOOGLE_API_KEY no está configurada.")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds debe ser mayor que cero.")

    config_values: dict[str, Any] = {}
    if temperature is not None:
        config_values["temperature"] = temperature
    if top_p is not None:
        config_values["top_p"] = top_p
    if system_instruction:
        config_values["system_instruction"] = system_instruction
    if json_output:
        config_values["response_mime_type"] = "application/json"

    client = genai.Client(
        api_key=api_key,
        http_options={"api_version": "v1beta"},
    )
    try:
        await throttle.wait()
        for retry_index in range(MAX_LLM_RETRIES + 1):
            try:
                response = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=model,
                        contents=contents,
                        config=types.GenerateContentConfig(**config_values),
                    ),
                    timeout=timeout_seconds,
                )
                return response.text or ""
            except TimeoutError as exc:
                raise TimeoutError(
                    f"{operation_name} excedió {timeout_seconds:g} segundos."
                ) from exc
            except Exception as exc:
                error = RuntimeError(str(exc))
                category = classify_error_category(error)
                if (
                    category not in {"rate_limit", "transient"}
                    or retry_index >= MAX_LLM_RETRIES
                ):
                    raise GoogleLlmError(f"{operation_name}: {exc}") from exc

                delay = max(
                    LLM_BACKOFF_BASE_SECONDS * (2**retry_index),
                    get_retry_delay(error, LLM_BACKOFF_BASE_SECONDS, 60.0),
                )
                warning = (
                    f"{operation_name}: error {category} en intento "
                    f"{retry_index + 1}/{MAX_LLM_RETRIES + 1}; "
                    f"reintento en {delay:g}s."
                )
                logger.warning("%s", warning)
                print(f"AVISO: {warning}", file=sys.stderr)
                if warnings is not None:
                    warnings.append(warning)
                await throttle.wait_for_retry(delay)

        raise GoogleLlmError(f"{operation_name} agotó los reintentos.")
    finally:
        await client.aio.aclose()
