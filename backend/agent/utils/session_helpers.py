"""Helpers for session vector-memory bookkeeping.

Chunk-id rewriting used when turns are renumbered after a deletion,
and cleanup of ``vector_references`` rows. These live here so that
``backend.agent.session`` only holds the ``SessionManager`` class.
"""

import sqlite3

from backend.agent.utils.queries import load_query


def shift_turn_chunk_id(chunk_id: str, new_turn: int) -> str:
    """Return ``chunk_id`` with its ``__turn_<n>`` segment replaced.

    Chunk ids are ``"{session_id}__turn_{turn}"`` plus an optional
    ``"_c{chunk}"`` suffix, so only the digit run after the marker
    is rewritten (``__turn_1`` must not match inside ``__turn_11``).

    Args:
        chunk_id: Original Chroma chunk id.
        new_turn: Turn number to stamp into the id.

    Returns:
        The chunk id with the new turn number.
    """
    marker = "__turn_"
    idx = chunk_id.rfind(marker)
    if idx == -1:
        return chunk_id
    rest = chunk_id[idx + len(marker):]
    digits_end = 0
    for ch in rest:
        if not ch.isdigit():
            break
        digits_end += 1
    if digits_end == 0:
        return chunk_id
    suffix = rest[digits_end:]
    return f"{chunk_id[:idx]}{marker}{new_turn}{suffix}"


def turn_from_chunk_id(chunk_id: str) -> int | None:
    """Extract the turn number embedded in a Chroma chunk id.

    Args:
        chunk_id: Id like ``"{session_id}__turn_{turn}"`` with an
            optional ``"_c{chunk}"`` suffix.

    Returns:
        The turn number, or ``None`` when the id carries none.
    """
    marker = "__turn_"
    idx = chunk_id.rfind(marker)
    if idx == -1:
        return None
    digits = ""
    for ch in chunk_id[idx + len(marker):]:
        if not ch.isdigit():
            break
        digits += ch
    return int(digits) if digits else None


def delete_vector_references(conn: sqlite3.Connection, session_id: str) -> None:
    """Delete the ``vector_references`` rows of a session's indexed chunks.

    ``agent_conversations`` chunk ids are ``"{session_id}__turn_{turn}"``
    and ``"{session_id}__turn_{turn}_c{chunk}"``, so a LIKE prefix on the
    escaped session id matches exactly this session's references. Only
    root sessions are indexed, so no descendant cleanup is needed.

    Args:
        conn: Open database connection. The caller owns locking and
            committing.
        session_id: Session whose reference rows must be removed.

    Raises:
        sqlite3.Error: If the database query fails.
    """
    escaped = (
        session_id.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    pattern = f"{escaped}\\_\\_turn\\_%"
    conn.execute(
        load_query("vector_references/delete_by_session.sql"),
        ("agent_conversations", pattern),
    )
