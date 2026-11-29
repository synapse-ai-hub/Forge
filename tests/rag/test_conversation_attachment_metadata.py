from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from backend.agent.utils.rag_helpers import (
    _get_turn_attachment_names,
    _turn_metadata,
)


def test_turn_attachment_names_are_scoped_to_session_and_turn(monkeypatch) -> None:
    @contextmanager
    def get_test_connection() -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            "CREATE TABLE attachments (id INTEGER PRIMARY KEY, session_id TEXT, "
            "turn_number INTEGER, file_name TEXT)"
        )
        conn.executemany(
            "INSERT INTO attachments (session_id, turn_number, file_name) VALUES (?, ?, ?)",
            [
                ("session-a", 3, "primera.png"),
                ("session-a", 3, "informe.pdf"),
                ("session-a", 4, "otro-turno.txt"),
                ("session-b", 3, "otra-sesion.jpg"),
            ],
        )
        try:
            yield conn
        finally:
            conn.close()

    monkeypatch.setattr("backend.agent.utils.db.get_connection", get_test_connection)

    assert _get_turn_attachment_names("session-a", 3) == [
        "primera.png",
        "informe.pdf",
    ]


def test_turn_metadata_includes_attachment_names_only_when_present() -> None:
    metadata = _turn_metadata(
        "session-a",
        "Título",
        3,
        ["primera.png", "informe.pdf"],
    )

    assert json.loads(metadata["attachment_names"]) == ["primera.png", "informe.pdf"]
    assert "attachment_names" not in _turn_metadata("session-a", "Título", 4)
