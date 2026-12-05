"""Tests for attachment columns in the fresh database schema."""

from __future__ import annotations

import sqlite3

from backend.agent.ddl_setup import setup_database


def test_fresh_attachment_schema_includes_audio_metadata() -> None:
    """Create the fresh schema with audio metadata and no session foreign key.

    Returns:
        ``None``.
    """
    connection = sqlite3.connect(":memory:")
    try:
        setup_database(connection)

        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(attachments)")
        }
        assert {"transcription", "mime_type"} <= columns
        assert connection.execute(
            "PRAGMA foreign_key_list(attachments)"
        ).fetchall() == []
    finally:
        connection.close()
