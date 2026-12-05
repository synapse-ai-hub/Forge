"""Tests for the shared Groq audio transcription path."""

from __future__ import annotations

import asyncio
import sys
from io import BytesIO
from types import ModuleType, SimpleNamespace

import pytest
from backend.agent.utils import provider_keys
from backend.agent.utils.audio_transcription import (
    GROQ_TRANSCRIPTION_MODEL,
    GROQ_TRANSCRIPTION_URL,
    TranscriptionConfigurationError,
    UnsupportedAudioFormatError,
    _audio_upload_details,
    transcribe_audio_with_groq,
)
from starlette.datastructures import Headers, UploadFile


def test_audio_upload_details_preserve_browser_webm_type() -> None:
    """Normalize MediaRecorder's WebM content type and filename for Groq."""
    assert _audio_upload_details(
        b"webm-data",
        "voice.webm",
        "audio/webm;codecs=opus",
    ) == ("recording.webm", "audio/webm")


def test_audio_upload_details_detect_telegram_ogg_content() -> None:
    """Detect Telegram's OGG voice bytes even when only a generic filename is given."""
    assert _audio_upload_details(
        b"OggSvoice-data",
        "voice.ogg",
        None,
    ) == ("recording.ogg", "audio/ogg")


def test_audio_upload_details_reject_unsupported_formats() -> None:
    """Reject uploads that are not recognizable audio formats."""
    with pytest.raises(UnsupportedAudioFormatError):
        _audio_upload_details(b"not-audio", "recording.bin", "application/octet-stream")


def test_transcribe_audio_uses_groq_whisper_and_returns_trimmed_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Send browser audio through the same Groq model Telegram uses."""
    monkeypatch.setattr(provider_keys, "get_key", lambda provider: "groq-test-key")
    usage_module = ModuleType("backend.agent.utils.spend_handler")
    usage_module.record_external_usage = lambda *_args, **_kwargs: None
    monkeypatch.setitem(sys.modules, "backend.agent.utils.spend_handler", usage_module)

    class StubClient:
        """Capture a transcription request without calling Groq."""

        request: dict[str, object] = {}

        async def post(self, url: str, **kwargs: object) -> SimpleNamespace:
            """Record the request and return a fake transcription response."""
            self.request = {"url": url, **kwargs}
            return SimpleNamespace(
                status_code=200,
                text="",
                json=lambda: {"text": "  transcripción de prueba  "},
            )

    client = StubClient()
    transcript = asyncio.run(
        transcribe_audio_with_groq(
            b"webm-data",
            filename="voice.webm",
            content_type="audio/webm",
            client=client,  # type: ignore[arg-type]
        )
    )

    assert transcript == "transcripción de prueba"
    assert client.request["url"] == GROQ_TRANSCRIPTION_URL
    assert client.request["data"] == {
        "model": GROQ_TRANSCRIPTION_MODEL,
        "language": "es",
    }
    assert client.request["files"] == {
        "file": ("recording.webm", b"webm-data", "audio/webm"),
    }

    asyncio.run(
        transcribe_audio_with_groq(
            b"webm-data",
            filename="voice.webm",
            content_type="audio/webm",
            language=None,
            client=client,  # type: ignore[arg-type]
        )
    )
    assert client.request["data"] == {"model": GROQ_TRANSCRIPTION_MODEL}


def test_transcribe_audio_requires_groq_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail clearly when Groq is not configured."""
    monkeypatch.setattr(provider_keys, "get_key", lambda _provider: None)

    with pytest.raises(TranscriptionConfigurationError, match="API key de Groq"):
        asyncio.run(transcribe_audio_with_groq(b"OggSvoice"))


def test_chat_transcription_endpoint_returns_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return transcription text from the upload endpoint without saving audio."""
    instances = ModuleType("backend.instances")
    instances.agent = SimpleNamespace(provider="google", _resolved_model="test-model")
    instances.session_manager = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "backend.instances", instances)

    from backend.routes import chat

    async def fake_transcription(
        content: bytes,
        *,
        filename: str,
        content_type: str | None,
        language: str | None,
    ) -> str:
        """Return a fixed transcript after validating the endpoint arguments.

        Args:
            content: Uploaded audio bytes.
            filename: Original upload filename.
            content_type: MIME type reported by the upload.
            language: Optional transcription language hint.

        Returns:
            The fake transcript.
        """
        assert content == b"webm-data"
        assert filename == "voice.webm"
        assert content_type == "audio/webm"
        assert language is None
        return "hola desde audio"

    monkeypatch.setattr(
        "backend.agent.utils.audio_transcription.transcribe_audio_with_groq",
        fake_transcription,
    )
    upload = UploadFile(
        filename="voice.webm",
        file=BytesIO(b"webm-data"),
        headers=Headers({"content-type": "audio/webm"}),
    )
    response = asyncio.run(chat.transcribe_chat_audio(audio=upload))

    assert response.status_code == 200
    assert response.body == b'{"status":"success","transcript":"hola desde audio"}'
