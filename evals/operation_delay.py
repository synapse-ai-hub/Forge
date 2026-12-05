"""Shared spacing for model calls made by the evaluation pipeline."""

from __future__ import annotations

import asyncio


DEFAULT_OPERATION_DELAY_SECONDS = 20.0


class ModelOperationDelay:
    """Keep starts of consecutive model operations at least N seconds apart."""

    def __init__(self, seconds: float = DEFAULT_OPERATION_DELAY_SECONDS) -> None:
        """Initialize the model-operation spacing helper.

        Args:
            seconds: Minimum interval between operation start times.

        Returns:
            None.
        """
        self._seconds = seconds
        self._last_started: float | None = None

    async def wait(self) -> None:
        """Wait until the next model operation respects the configured interval.

        Returns:
            None.
        """
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._last_started is not None:
            remaining = self._seconds - (now - self._last_started)
            if remaining > 0:
                await asyncio.sleep(remaining)
        self._last_started = loop.time()

    async def wait_for_retry(self, delay_seconds: float) -> None:
        """Wait for a retry backoff without applying the operation interval.

        Args:
            delay_seconds: Exponential backoff before retrying the same operation.

        Returns:
            None.
        """
        await asyncio.sleep(delay_seconds)
        self._last_started = asyncio.get_running_loop().time()
