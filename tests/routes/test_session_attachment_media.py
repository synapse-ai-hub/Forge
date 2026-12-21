"""Tests for restoring attached audio metadata and media responses."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from backend.agent.session_config import default_chat_config
from backend.agent.utils import model_resolver, sessions_helpers
from backend.routes import chat, sessions
from starlette.requests import Request


def _request_with_range(value: str | None = None) -> Request:
    """Create an incoming request with an optional Range header.

    Args:
        value: Byte-range header value, or ``None`` for a full response.

    Returns:
        A Starlette request suitable for invoking a route directly.
    """
    headers = [(b"range", value.encode("ascii"))] if value else []
    return Request({
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": headers,
        "query_string": b"",
    })


def _attachment_database() -> sqlite3.Connection:
    """Create an in-memory attachment database for route tests.

    Returns:
        An in-memory SQLite connection with one persisted audio attachment.
    """
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute(
        """
        CREATE TABLE attachments (
            id INTEGER PRIMARY KEY,
            session_id TEXT NOT NULL,
            turn_number INTEGER NOT NULL,
            file_name TEXT NOT NULL,
            size INTEGER,
            content BLOB,
            transcription TEXT,
            mime_type TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        INSERT INTO attachments (
            id, session_id, turn_number, file_name, size, content,
            transcription, mime_type, created_at
        ) VALUES (1, 'session-1', 1, 'voice.mp4', 5, ?, 'hello', 'audio/mp4', 'now')
        """,
        (b"audio",),
    )
    return connection


def test_history_attachment_metadata_contains_persisted_audio_mime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expose the stored audio MIME type to the restored conversation UI.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    connection = _attachment_database()
    monkeypatch.setattr(sessions_helpers, "get_connection", lambda: connection)

    assert sessions.fetch_attachments("session-1") == {
        1: [{"id": 1, "name": "voice.mp4", "size": 5, "mime_type": "audio/mp4"}]
    }
    connection.close()


def test_attachment_endpoint_uses_persisted_audio_mime_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Serve the attachment with its saved MIME type rather than its extension.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    connection = _attachment_database()
    monkeypatch.setattr(sessions, "get_connection", lambda: connection)

    response = asyncio.run(
        sessions.open_attachment_by_id("session-1", 1, _request_with_range())
    )

    assert response.body == b"audio"
    assert response.media_type == "audio/mp4"
    connection.close()


def test_attachment_endpoint_serves_partial_content_for_audio_seek(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return only the requested bytes when the browser seeks in an audio file.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    connection = _attachment_database()
    monkeypatch.setattr(sessions, "get_connection", lambda: connection)

    response = asyncio.run(
        sessions.open_attachment_by_id(
            "session-1",
            1,
            _request_with_range("bytes=1-3"),
        )
    )

    assert response.status_code == 206
    assert response.body == b"udi"
    assert response.headers["content-range"] == "bytes 1-3/5"
    assert response.headers["accept-ranges"] == "bytes"
    connection.close()


def test_attachment_endpoint_rejects_unsatisfiable_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return 416 and the total size when a requested range is out of bounds.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    connection = _attachment_database()
    monkeypatch.setattr(sessions, "get_connection", lambda: connection)

    response = asyncio.run(
        sessions.open_attachment_by_id(
            "session-1",
            1,
            _request_with_range("bytes=9-10"),
        )
    )

    assert response.status_code == 416
    assert response.headers["content-range"] == "bytes */5"
    connection.close()


def test_loading_local_model_session_resolves_its_ollama_context_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve the context window for the model saved on a local session.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    chat_config = default_chat_config()
    chat_config["model"].update({"provider": "LOCAL", "model": "gemma4:e2b"})
    fake_session_manager = SimpleNamespace(
        load_messages=lambda _session_id: [],
        get_session_metadata=lambda _session_id: {"chat_config": chat_config},
    )
    ollama_lookup = Mock(return_value=8192)
    monkeypatch.setattr(sessions, "session_manager", fake_session_manager)
    monkeypatch.setattr(sessions, "fetch_attachments", lambda _session_id: {})
    monkeypatch.setattr(model_resolver, "get_ollama_context_window", ollama_lookup)

    result = asyncio.run(sessions.get_session("local-session"))

    assert result["data"]["context"]["context_window"] == 8192
    ollama_lookup.assert_called_once_with("gemma4:e2b")


def test_session_history_converts_generated_media_html_to_media_blocks() -> None:
    """Render persisted assistant media as actual media blocks on reload.

    Returns:
        ``None``.
    """
    blocks = sessions.build_blocks([{
        "role": "assistant",
        "content": (
            'Generated: <img src="data:image/png;base64,YQ==" alt="chart" />'
            '<audio controls src="data:audio/mpeg;base64,Yg=="></audio>'
        ),
    }])

    assert blocks == [
        {"type": "text", "content": "Generated: "},
        {
            "type": "image",
            "mime": "image/png",
            "b64": "YQ==",
            "file_name": "chart",
        },
        {"type": "audio", "mime": "audio/mpeg", "b64": "Yg=="},
    ]


def test_chat_attachment_save_persists_audio_mime_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """Persist the validated MIME type used to restore audio playback.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    connection = _attachment_database()
    connection.execute("DELETE FROM attachments")

    @contextmanager
    def transaction() -> Iterator[sqlite3.Connection]:
        """Yield the in-memory connection as a database transaction.

        Yields:
            The attachment database connection.
        """
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    monkeypatch.setattr(chat, "db_transaction", transaction)
    chat._save_attachments(
        "session-1", 1, [("voice.m4a", b"audio", "transcript", "transcript", "audio/mp4")]
    )

    row = connection.execute(
        "SELECT transcription, mime_type FROM attachments WHERE file_name = 'voice.m4a'"
    ).fetchone()
    assert tuple(row) == ("transcript", "audio/mp4")
    connection.close()
