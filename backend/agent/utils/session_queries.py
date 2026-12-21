"""Attachment queries used when loading session context.

These helpers read attachment rows (bytes and transcriptions) for the
turns that enter the LLM context. They live here so that
``backend.agent.session`` only holds the ``SessionManager`` class.
"""

import sqlite3

from backend.agent.utils.queries import load_query


def query_audio_transcriptions(
    conn: sqlite3.Connection,
    session_id: str,
) -> dict[int, list[tuple[str, str]]]:
    """Query stored audio transcriptions for a conversation.

    Args:
        conn: Open database connection.
        session_id: The session identifier.

    Returns:
        Audio filename and transcription pairs grouped by turn number.

    Raises:
        sqlite3.Error: If the database query fails.
    """
    rows = conn.execute(
        """
        SELECT turn_number, file_name, transcription
        FROM attachments
        WHERE session_id = ?
          AND LOWER(COALESCE(mime_type, '')) LIKE 'audio/%'
          AND transcription IS NOT NULL
          AND TRIM(transcription) <> ''
        ORDER BY turn_number, id
        """,
        (session_id,),
    ).fetchall()
    transcriptions: dict[int, list[tuple[str, str]]] = {}
    for row in rows:
        transcriptions.setdefault(int(row["turn_number"]), []).append(
            (str(row["file_name"]), str(row["transcription"]).strip())
        )
    return transcriptions


def query_audio_attachments(
    conn: sqlite3.Connection,
    session_id: str,
    turn_numbers: set[int],
) -> dict[int, list[tuple[str, bytes, str | None, str]]]:
    """Query audio attachment bytes and transcriptions for selected turns.

    Args:
        conn: Open database connection.
        session_id: The session identifier.
        turn_numbers: User-message turns whose audio attachments are needed.

    Returns:
        Audio filename, bytes, optional transcription, and MIME type grouped
        by turn number.

    Raises:
        sqlite3.Error: If the database query fails.
    """
    if not turn_numbers:
        return {}

    ordered_turns = sorted(turn_numbers)
    attachments: dict[int, list[tuple[str, bytes, str | None, str]]] = {}
    for offset in range(0, len(ordered_turns), 500):
        turn_batch = ordered_turns[offset:offset + 500]
        placeholders = ",".join("?" for _ in turn_batch)
        query = load_query("attachments/list_audio_for_turns.sql").format(
            turn_placeholders=placeholders,
        )
        rows = conn.execute(query, (session_id, *turn_batch)).fetchall()
        for row in rows:
            turn_number = int(row["turn_number"])
            transcription = row["transcription"]
            attachments.setdefault(turn_number, []).append(
                (
                    str(row["file_name"]),
                    bytes(row["content"] or b""),
                    str(transcription).strip() if transcription else None,
                    str(row["mime_type"]),
                )
            )
    return attachments


def query_image_attachments(
    conn: sqlite3.Connection,
    session_id: str,
    turn_numbers: set[int],
) -> dict[int, list[tuple[str, bytes, str | None, str]]]:
    """Query image attachment bytes and descriptions for selected turns.

    Args:
        conn: Open database connection.
        session_id: The session identifier.
        turn_numbers: User-message turns whose image attachments are needed.

    Returns:
        Image filename, bytes, optional description/OCR, and MIME type grouped
        by turn number.

    Raises:
        sqlite3.Error: If the database query fails.
    """
    if not turn_numbers:
        return {}

    ordered_turns = sorted(turn_numbers)
    attachments: dict[int, list[tuple[str, bytes, str | None, str]]] = {}
    for offset in range(0, len(ordered_turns), 500):
        turn_batch = ordered_turns[offset:offset + 500]
        placeholders = ",".join("?" for _ in turn_batch)
        query = load_query("attachments/list_image_for_turns.sql").format(
            turn_placeholders=placeholders,
        )
        rows = conn.execute(query, (session_id, *turn_batch)).fetchall()
        for row in rows:
            turn_number = int(row["turn_number"])
            transcription = row["transcription"]
            attachments.setdefault(turn_number, []).append(
                (
                    str(row["file_name"]),
                    bytes(row["content"] or b""),
                    str(transcription).strip() if transcription else None,
                    str(row["mime_type"]),
                )
            )
    return attachments


def query_text_attachments(
    conn: sqlite3.Connection,
    session_id: str,
    turn_numbers: set[int],
) -> dict[int, list[tuple[str, bytes, str | None, str]]]:
    """Query text-like attachment content and transcription for turns.

    Covers PDF, TXT, MD, DOCX and any attachment with NULL or text-like
    MIME type. Always returns both the binary and the transcription so the
    caller can pass the file natively when supported or fall back to text.

    Args:
        conn: Open database connection.
        session_id: The session identifier.
        turn_numbers: User-message turns whose text attachments are needed.

    Returns:
        Text filename, bytes, optional transcription, and MIME type grouped
        by turn number.

    Raises:
        sqlite3.Error: If the database query fails.
    """
    if not turn_numbers:
        return {}

    ordered_turns = sorted(turn_numbers)
    attachments: dict[int, list[tuple[str, bytes, str | None, str]]] = {}
    for offset in range(0, len(ordered_turns), 500):
        turn_batch = ordered_turns[offset:offset + 500]
        placeholders = ",".join("?" for _ in turn_batch)
        query = load_query("attachments/list_text_for_turns.sql").format(
            turn_placeholders=placeholders,
        )
        rows = conn.execute(query, (session_id, *turn_batch)).fetchall()
        for row in rows:
            turn_number = int(row["turn_number"])
            transcription = row["transcription"]
            attachments.setdefault(turn_number, []).append(
                (
                    str(row["file_name"]),
                    bytes(row["content"] or b""),
                    str(transcription).strip() if transcription else None,
                    str(row["mime_type"]) if row["mime_type"] else "",
                )
            )
    return attachments


def query_video_attachments(
    conn: sqlite3.Connection,
    session_id: str,
    turn_numbers: set[int],
) -> dict[int, list[tuple[str, bytes, str | None, str]]]:
    """Query video attachment bytes and placeholders for selected turns.

    Args:
        conn: Open database connection.
        session_id: The session identifier.
        turn_numbers: User-message turns whose video attachments are needed.

    Returns:
        Video filename, bytes, optional transcription, and MIME type grouped
        by turn number.

    Raises:
        sqlite3.Error: If the database query fails.
    """
    if not turn_numbers:
        return {}

    ordered_turns = sorted(turn_numbers)
    attachments: dict[int, list[tuple[str, bytes, str | None, str]]] = {}
    for offset in range(0, len(ordered_turns), 500):
        turn_batch = ordered_turns[offset:offset + 500]
        placeholders = ",".join("?" for _ in turn_batch)
        query = load_query("attachments/list_video_for_turns.sql").format(
            turn_placeholders=placeholders,
        )
        rows = conn.execute(query, (session_id, *turn_batch)).fetchall()
        for row in rows:
            turn_number = int(row["turn_number"])
            transcription = row["transcription"]
            attachments.setdefault(turn_number, []).append(
                (
                    str(row["file_name"]),
                    bytes(row["content"] or b""),
                    str(transcription).strip() if transcription else None,
                    str(row["mime_type"]) if row["mime_type"] else "",
                )
            )
    return attachments
