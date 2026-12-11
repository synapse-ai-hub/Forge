"""Shared number formatting for Telegram commands, mirroring the web UI.

The web UI formats counts with thousands separators and USD amounts with
two decimals (see ``frontend/src/components/BillingTab.tsx`` which uses
``toLocaleString()`` for tokens and ``toFixed(2)`` for USD, and
``frontend/src/components/MetricsModal.tsx`` ``formatNumber`` which uses
``toLocaleString("es-AR")`` plus ``$`` + ``toFixed(2)`` for costs).
This module replicates that exact logic in Python so ``/uso`` and
``/metricas`` show the same formatted numbers as the UI.
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def format_int_es(value: int | float | None) -> str:
    """Format an integer count with es-AR thousands separators.

    Mirrors ``MetricsModal.tsx`` ``formatNumber`` (``toLocaleString("es-AR")``)
    and ``BillingTab.tsx`` ``toLocaleString()`` for token/request counts.

    Float inputs are truncated toward zero via ``int()`` (counts only;
    fractional parts are discarded, not rounded). Non-finite floats
    (``inf``/``nan``) become 0.

    Args:
        value: The count to format. None becomes 0.

    Returns:
        The count with ``.`` as thousands separator (e.g. 1234567 -> "1.234.567").
    """
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return "0"
        number = int(value or 0)
    except (ValueError, TypeError, OverflowError):
        return "0"
    try:
        grouped = f"{abs(number):,}"
        grouped = grouped.replace(",", ".")
        if number < 0:
            return f"-{grouped}"
        return grouped
    except (ValueError, TypeError, OverflowError):
        return "0"


def format_usd(value: float | int | None) -> str:
    """Format a USD amount with two decimals and a dollar sign.

    Mirrors ``BillingTab.tsx`` (``$`` + ``toFixed(2)``, e.g. lines 215, 230)
    and ``MetricsModal.tsx`` (``$`` + ``toFixed(2)`` for costs).
    ``UsageTab.tsx`` lines 115 and 139 use ``toFixed(2)`` without the ``$``
    prefix (``{(usage.totals.cost ?? 0).toFixed(2)}`` and
    ``USD: {(p.cost ?? 0).toFixed(2)}``); this helper adds the ``$`` prefix
    used by Telegram messages.

    Rounding matches JS ``toFixed`` for amounts >= 0 via ``Decimal``
    with ``ROUND_HALF_UP`` quantized to two decimals (for negative halves
    JS rounds toward zero while ``ROUND_HALF_UP`` rounds away; amounts
    here are expected >= 0). Non-finite inputs
    (``inf``/``nan``) become ``$0.00``.

    Args:
        value: The amount in USD. None becomes 0.0.

    Returns:
        The amount as ``$`` + two decimals (e.g. 3.5 -> "$3.50").
    """
    try:
        amount = float(value or 0.0)
    except (ValueError, TypeError, OverflowError):
        amount = 0.0
    try:
        if not math.isfinite(amount):
            return "$0.00"
        quantized = Decimal(str(amount)).quantize(
            Decimal("0.00"), rounding=ROUND_HALF_UP
        )
        return f"${quantized:.2f}"
    except (ValueError, TypeError, OverflowError, InvalidOperation):
        return "$0.00"
