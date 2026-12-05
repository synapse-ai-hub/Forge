"""Groq-backed audio transcription shared by chat and Telegram."""

from __future__ import annotations

import time

import httpx

from backend.agent.utils.media_inputs import get_audio_mime_type

GROQ_TRANSCRIPTION_MODEL = "whisper-large-v3-turbo"
GROQ_TRANSCRIPTION_URL = "https://api.groq.com/openai/v1/audio/transcriptions"

_EXTENSIONS_BY_AUDIO_TYPE = {
    "audio/flac": ".flac",
    "audio/mp4": ".mp4",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/webm": ".webm",
}


class TranscriptionConfigurationError(RuntimeError):
    """Raised when the Groq transcription service is not configured."""


class TranscriptionProviderError(RuntimeError):
    """Raised when Groq rejects or cannot process an audio transcription."""


class UnsupportedAudioFormatError(ValueError):
    """Raised when an audio upload format is not supported."""


def _audio_upload_details(
    content: bytes,
    filename: str,
    content_type: str | None,
) -> tuple[str, str]:
    """Resolve the provider filename and media type for an audio upload.

    Args:
        content: Audio file bytes used to inspect its signature.
        filename: Original upload filename used as a fallback for format
            detection.
        content_type: MIME type reported by the upload, if available.

    Returns:
        A tuple containing a safe filename and the supported audio MIME type.

    Raises:
        UnsupportedAudioFormatError: If the upload format cannot be identified
            or is not supported.
    """
    media_type = get_audio_mime_type(filename, content_type, content)
    if media_type is None or media_type not in _EXTENSIONS_BY_AUDIO_TYPE:
        raise UnsupportedAudioFormatError("Formato de audio no compatible.")

    provider_filename = f"recording{_EXTENSIONS_BY_AUDIO_TYPE[media_type]}"
    return provider_filename, media_type


async def transcribe_audio_with_groq(
    content: bytes,
    *,
    filename: str = "voice.ogg",
    content_type: str | None = None,
    language: str | None = "es",
    client: httpx.AsyncClient | None = None,
) -> str:
    """Transcribe audio with the Groq Whisper model used by Telegram.

    Args:
        content: Audio file bytes to transcribe.
        filename: Original upload filename, used to identify the format when
            the MIME type and file signature are inconclusive.
        content_type: MIME type reported by the upload, if available.
        language: Optional language hint. ``None`` enables automatic detection.
        client: Optional async HTTP client to use for the provider request.

    Returns:
        The trimmed transcript returned by Groq.

    Raises:
        TranscriptionConfigurationError: If no Groq API key is configured.
        UnsupportedAudioFormatError: If the audio format is unsupported.
        TranscriptionProviderError: If Groq returns an error or invalid
            transcription response.
        httpx.HTTPError: If the HTTP request fails.
    """
    from backend.agent.utils.provider_keys import get_key

    api_key = get_key("GROQ")
    if not api_key:
        raise TranscriptionConfigurationError(
            "No hay API key de Groq configurada para la transcripción de audio."
        )

    provider_filename, media_type = _audio_upload_details(
        content,
        filename,
        content_type,
    )
    transcription_options = {"model": GROQ_TRANSCRIPTION_MODEL}
    if language is not None:
        transcription_options["language"] = language
    request_options = {
        "headers": {"Authorization": f"Bearer {api_key}"},
        "files": {"file": (provider_filename, content, media_type)},
        "data": transcription_options,
        "timeout": 30.0,
    }

    started_at = time.time()
    if client is None:
        async with httpx.AsyncClient(timeout=30.0) as request_client:
            response = await request_client.post(
                GROQ_TRANSCRIPTION_URL,
                **request_options,
            )
    else:
        response = await client.post(GROQ_TRANSCRIPTION_URL, **request_options)

    duration = round(time.time() - started_at, 2)
    if response.status_code != 200:
        raise TranscriptionProviderError(
            f"Groq Whisper API error: {response.status_code} — {response.text[:200]}"
        )

    try:
        response_data = response.json()
    except ValueError as exc:
        raise TranscriptionProviderError(
            "Groq Whisper API returned an invalid response."
        ) from exc
    transcript = response_data.get("text")
    if not isinstance(transcript, str):
        raise TranscriptionProviderError(
            "Groq Whisper API response did not contain a transcript."
        )
    transcript = transcript.strip()
    try:
        from backend.agent.utils.spend_handler import record_external_usage

        record_external_usage(
            "transcription",
            "groq",
            GROQ_TRANSCRIPTION_MODEL,
            1,
            duration=duration,
        )
    except Exception:
        pass
    return transcript
