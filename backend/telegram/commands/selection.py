"""Numbered selection helpers for Telegram question flows.

Every question that asks the user to choose from a list shows the options
numbered (``1. ...``) and accepts either the number or the option text.
"""

from __future__ import annotations

import unicodedata

CANCEL_HINT = "o 'c' para cancelar"


def _norm(text: str) -> str:
    """Normalize text for comparison: lowercase without accents.

    Args:
        text: Raw text.

    Returns:
        Lowercased text with diacritics removed.
    """
    return "".join(
        c for c in unicodedata.normalize("NFD", text.lower())
        if unicodedata.category(c) != "Mn"
    )


def numbered(question: str, options: list[str]) -> str:
    """Build a question message with numbered options.

    Args:
        question: The question line (without the cancel hint).
        options: Option labels in display order.

    Returns:
        The full message with ``1. ...`` options and the cancel hint.
    """
    lines = [f"{question} (respondé con el número o el texto, {CANCEL_HINT})"]
    for i, option in enumerate(options, 1):
        lines.append(f"{i}. {option}")
    return "\n".join(lines)


def pick(text: str, options: list[str]) -> str | None:
    """Resolve a user reply to one of the options.

    Accepts a 1-based number, the exact text, or a case-insensitive match.

    Args:
        text: The raw user reply.
        options: Option labels in display order.

    Returns:
        The matched option, or None when nothing matches.
    """
    answer = text.strip()
    if not answer:
        return None
    try:
        idx = int(answer) - 1
        if 0 <= idx < len(options):
            return options[idx]
    except (ValueError, TypeError):
        pass
    exact = next((o for o in options if o == answer), None)
    if exact is not None:
        return exact
    wanted = _norm(answer)
    return next((o for o in options if _norm(o) == wanted), None)
