"""Tests for capability-gated image attachments and provider conversions."""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from collections.abc import AsyncIterator, Generator
from contextlib import contextmanager
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from backend.agent.utils import db as db_module
from backend.agent.utils import media_inputs
from backend.agent.utils import queries as queries_module
from backend.routes import file_text_extractor
from backend.routes.create.common import process_creator_attachments


@pytest.fixture(autouse=True)
def isolate_application_instances(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace application instances to keep tests isolated from the real database.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    instances = ModuleType("backend.instances")
    instances.agent = SimpleNamespace(
        provider="google",
        _resolved_model="vision-model",
    )
    monkeypatch.setitem(sys.modules, "backend.instances", instances)


def test_image_mime_type_accepts_supported_formats_and_rejects_mismatches() -> None:
    """Accept supported image metadata and reject unsupported or conflicting values."""
    assert media_inputs.get_image_mime_type("flow.PNG", "image/png") == "image/png"
    assert media_inputs.get_image_mime_type("flow.jpg", "application/octet-stream") == "image/jpeg"
    assert media_inputs.get_image_mime_type("flow.svg", "image/svg+xml") is None
    assert media_inputs.get_image_mime_type("flow.png", "image/jpeg") is None


def test_model_image_input_uses_declared_catalog_modalities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use model catalog modalities to determine image input support.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    monkeypatch.setattr(
        "backend.agent.utils.model_catalog.get_reasoning_options",
        lambda provider, model: {"input_modalities": ["text", "IMAGE"]},
    )
    assert media_inputs.model_supports_image_input("google", "vision-model")

    monkeypatch.setattr(
        "backend.agent.utils.model_catalog.get_reasoning_options",
        lambda provider, model: {"input_modalities": ["text"]},
    )
    assert not media_inputs.model_supports_image_input("google", "text-model")
    assert not media_inputs.model_supports_image_input("google", "")


def test_video_mime_type_and_capability_are_validated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Accept MP4/MOV only and use the catalog's video input modality."""
    assert media_inputs.get_video_mime_type("clip.mp4", "video/mp4") == "video/mp4"
    assert media_inputs.get_video_mime_type("clip.mov", "application/octet-stream") == "video/quicktime"
    assert media_inputs.get_video_mime_type("clip.mp4", "video/webm") is None
    assert media_inputs.get_video_mime_type("clip.png", "video/mp4") is None

    monkeypatch.setattr(
        "backend.agent.utils.model_catalog.get_reasoning_options",
        lambda provider, model: {"input_modalities": ["text", "VIDEO"]},
    )
    assert media_inputs.model_supports_video_input("google", "video-model")

    monkeypatch.setattr(
        "backend.agent.utils.model_catalog.get_reasoning_options",
        lambda provider, model: {"input_modalities": ["text", "image"]},
    )
    assert not media_inputs.model_supports_video_input("google", "image-model")


def test_audio_mime_type_handles_ambiguous_mp4_and_provider_formats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Resolve audio formats safely and gate them by model and adapter.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    assert media_inputs.get_audio_mime_type("voice.webm", "audio/webm") == "audio/webm"
    assert media_inputs.get_audio_mime_type("voice.mp4", "application/octet-stream") is None
    assert media_inputs.get_audio_mime_type("voice.mp4", "audio/mp4") == "audio/mp4"
    assert media_inputs.get_audio_mime_type("voice.mp3", "audio/wav") is None
    assert media_inputs.is_audio_upload("voice.mp4", "audio/mp4")
    assert not media_inputs.is_video_upload("voice.mp4", "audio/mp4")

    monkeypatch.setattr(
        "backend.agent.utils.model_catalog.get_reasoning_options",
        lambda _provider, _model: {"input_modalities": ["text", "audio"]},
    )
    monkeypatch.setattr(
        "backend.agent.llm.api_type._resolve_api_type",
        lambda _provider: ("GOOGLE", "google"),
    )
    assert media_inputs.model_supports_audio_input("google", "audio-model", "audio/webm")
    assert media_inputs.model_supports_audio_input(
        "google", "audio-model", "audio/webm", 12 * 1024 * 1024
    )
    assert not media_inputs.model_supports_audio_input(
        "google", "audio-model", "audio/webm", 13 * 1024 * 1024
    )

    monkeypatch.setattr(
        "backend.agent.llm.api_type._resolve_api_type",
        lambda _provider: ("OPENAI", "openai-compatible"),
    )
    assert media_inputs.model_supports_audio_input("openai", "audio-model", "audio/mpeg")
    assert not media_inputs.model_supports_audio_input("openai", "audio-model", "audio/webm")

    monkeypatch.setattr(
        "backend.agent.llm.api_type._resolve_api_type",
        lambda _provider: ("LOCAL", "ollama"),
    )
    assert not media_inputs.model_supports_audio_input("LOCAL", "audio-model", "audio/wav")


def test_audio_content_converts_to_openai_and_gemini_formats() -> None:
    """Convert audio data URLs to the documented native provider formats.

    Returns:
        ``None``.
    """
    audio = b"speech-bytes"
    content = media_inputs.build_multimodal_user_content(
        "Listen to this.",
        [],
        audios=[("voice.mp3", "audio/mpeg", audio)],
    )
    encoded = base64.b64encode(audio).decode("ascii")
    assert content[1] == {
        "type": "audio_url",
        "audio_url": {"url": f"data:audio/mpeg;base64,{encoded}"},
    }

    converted = media_inputs.to_openai_audio_messages([
        {"role": "user", "content": content},
    ])
    assert converted[0]["content"] == [
        {"type": "text", "text": "Listen to this."},
        {
            "type": "input_audio",
            "input_audio": {"data": encoded, "format": "mp3"},
        },
    ]

    from backend.agent.llm.gemini import GeminiMixin

    class TestGemini(GeminiMixin):
        """Expose the Gemini message converter for this focused test."""

    m4a_content = media_inputs.build_multimodal_user_content(
        "Listen to this.",
        [],
        audios=[("voice.m4a", "audio/mp4", audio)],
    )
    gemini_contents, _ = TestGemini()._to_gemini_contents([
        {"role": "user", "content": m4a_content},
    ])
    inline_data = gemini_contents[0].parts[1].inline_data
    assert inline_data.mime_type == "audio/m4a"
    assert bytes(inline_data.data) == audio


def test_agent_loop_exposes_multimodal_builder_for_attached_audio() -> None:
    """Keep the loop's attached-audio builder available at runtime.

    Returns:
        ``None``.
    """
    from backend.agent.loop.agent_loop import build_multimodal_user_content

    content = build_multimodal_user_content(
        "Listen to this.",
        [],
        audios=[("voice.wav", "audio/wav", b"speech")],
    )

    assert content[0] == {"type": "text", "text": "Listen to this."}
    assert content[1]["type"] == "audio_url"


def test_responses_api_rejects_audio_input() -> None:
    """Reject audio payloads from Responses API requests.

    Returns:
        ``None``.
    """
    from backend.agent.llm.responses import to_responses_input

    with pytest.raises(ValueError, match="does not support audio input"):
        to_responses_input([{
            "role": "user",
            "content": [{
                "type": "audio_url",
                "audio_url": {"url": "data:audio/wav;base64,YQ=="},
            }],
        }])


def test_video_content_uses_a_data_url_and_gemini_inline_data() -> None:
    """Build a video content part and convert it to Gemini's native bytes."""
    from backend.agent.llm.gemini import GeminiMixin

    video_bytes = b"video-bytes"
    content = media_inputs.build_multimodal_user_content(
        "Describe the clip.",
        [],
        [("clip.mp4", "video/mp4", video_bytes)],
    )
    assert content[1] == {
        "type": "video_url",
        "video_url": {
            "url": "data:video/mp4;base64," + base64.b64encode(video_bytes).decode("ascii"),
        },
    }

    class TestGemini(GeminiMixin):
        """Expose the Gemini message converter for this focused test."""

    gemini_contents, _ = TestGemini()._to_gemini_contents([
        {"role": "user", "content": content},
    ])
    inline_data = gemini_contents[0].parts[1].inline_data
    assert inline_data.mime_type == "video/mp4"
    assert bytes(inline_data.data) == video_bytes


def test_responses_api_maps_video_and_tools_without_losing_system_text() -> None:
    """Map chat-history video and tool output to Responses API input items."""
    from backend.agent.llm.responses import to_responses_input, to_responses_tools

    instructions, input_items = to_responses_input([
        {"role": "system", "content": "Follow the task."},
        {"role": "user", "content": [
            {"type": "text", "text": "Summarize this."},
            {"type": "video_url", "video_url": {"url": "data:video/mp4;base64,YQ=="}},
        ]},
        {"role": "assistant", "tool_calls": [
            {"id": "call-1", "name": "lookup", "args": {"query": "clip"}},
        ]},
        {"role": "tool", "tool_call_id": "call-1", "content": "Found the clip."},
    ])

    assert instructions == "Follow the task."
    assert input_items == [
        {"role": "user", "content": [
            {"type": "input_text", "text": "Summarize this."},
            {"type": "input_video", "video_url": "data:video/mp4;base64,YQ=="},
        ]},
        {
            "type": "function_call",
            "call_id": "call-1",
            "name": "lookup",
            "arguments": '{"query": "clip"}',
        },
        {
            "type": "function_call_output",
            "call_id": "call-1",
            "output": "Found the clip.",
        },
    ]
    assert to_responses_tools([{
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Look up a resource.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
        },
    }]) == [{
        "type": "function",
        "name": "lookup",
        "description": "Look up a resource.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
    }]


def test_multimodal_message_converts_to_ollama_image_field() -> None:
    """Convert OpenAI-style image parts to Ollama's images field."""
    image = b"visual-bytes"
    content = media_inputs.build_multimodal_user_content(
        "Inspect this flow.",
        [("flow.png", "image/png", image)],
    )

    converted = media_inputs.to_ollama_messages([
        {"role": "user", "content": content},
    ])

    assert converted == [{
        "role": "user",
        "content": "Inspect this flow.",
        "images": [base64.b64encode(image).decode("ascii")],
    }]


def test_ollama_stream_sends_base64_images_on_the_user_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Send image bytes in Ollama's documented per-message images field.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    from backend.agent.llm import streaming as streaming_module

    captured: dict[str, Any] = {}

    async def chat(**kwargs: Any) -> AsyncIterator[Any]:
        """Capture the Ollama request and return an empty stream.

        Args:
            **kwargs: Ollama chat request fields.

        Returns:
            An async iterator with no response chunks.
        """
        captured.update(kwargs)

        async def response_stream() -> AsyncIterator[Any]:
            """Produce an empty Ollama response stream.

            Yields:
                No chunks.
            """
            if False:
                yield None

        return response_stream()

    class TestStreamer(streaming_module.StreamingMixin):
        """Provide a stub Ollama client for the streaming adapter."""

        provider = "LOCAL"
        ollama_client = SimpleNamespace(chat=chat)

        def _record_spend(self, *_args: Any) -> None:
            """Ignore usage persistence for this adapter test."""

    monkeypatch.setattr(
        streaming_module,
        "_resolve_api_type",
        lambda _provider: ("LOCAL", "ollama"),
    )
    content = media_inputs.build_multimodal_user_content(
        "Inspect this flow.",
        [("flow.png", "image/png", b"flow-image")],
    )

    async def collect_stream() -> list[dict[str, Any]]:
        """Collect events from the stubbed Ollama stream.

        Returns:
            Events yielded by the LLM streaming adapter.
        """
        return [
            event
            async for event in TestStreamer().llm_streaming(
                model="vision-model",
                provider="LOCAL",
                messages=[{"role": "user", "content": content}],
                reasoning="off",
            )
        ]

    assert asyncio.run(collect_stream()) == []
    assert captured["messages"] == [{
        "role": "user",
        "content": "Inspect this flow.",
        "images": ["Zmxvdy1pbWFnZQ=="],
    }]


def test_openai_compatible_stream_sends_image_url_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Send OpenAI-compatible image parts to the provider request unchanged.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    from backend.agent.llm import streaming as streaming_module

    captured: dict[str, Any] = {}

    async def create(**kwargs: Any) -> AsyncIterator[Any]:
        """Capture request data and return an empty provider stream.

        Args:
            **kwargs: OpenAI-compatible request parameters.

        Returns:
            An async iterator with one empty stream chunk.
        """
        captured.update(kwargs)

        async def response_stream() -> AsyncIterator[Any]:
            """Yield one empty response chunk.

            Yields:
                An empty OpenAI-compatible stream chunk.
            """
            yield SimpleNamespace(choices=[], usage=None)

        return response_stream()

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    class TestStreamer(streaming_module.StreamingMixin):
        """Provide a stub OpenAI client for the streaming adapter."""

        provider = "openai"
        _openai_clients = {"OPENAI": client}

        def _record_spend(self, *_args: Any) -> None:
            """Ignore usage persistence for this adapter test."""

    monkeypatch.setattr(
        streaming_module,
        "_resolve_api_type",
        lambda _provider: ("OPENAI", "openai-compatible"),
    )
    monkeypatch.setattr(streaming_module, "translate_reasoning", lambda **_kwargs: {})
    monkeypatch.setattr(
        streaming_module, "get_reasoning_streaming_config", lambda _provider: None
    )
    voices = ModuleType("backend.agent.llm.voices")
    voices.build_openai_audio_kwargs = lambda *_args: {}
    monkeypatch.setitem(sys.modules, "backend.agent.llm.voices", voices)

    content = media_inputs.build_multimodal_user_content(
        "Inspect this flow.",
        [("flow.png", "image/png", b"flow-image")],
    )
    messages = [{"role": "user", "content": content}]

    async def collect_stream() -> list[dict[str, Any]]:
        """Collect events from the stubbed provider stream.

        Returns:
            Events yielded by the LLM streaming adapter.
        """
        return [
            event
            async for event in TestStreamer().llm_streaming(
                model="vision-model",
                provider="OPENAI",
                messages=messages,
            )
        ]

    assert asyncio.run(collect_stream()) == []
    assert captured["messages"] == [{
        "role": "user",
        "content": [
            {"type": "text", "text": "Inspect this flow."},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64,Zmxvdy1pbWFnZQ=="},
            },
        ],
    }]


def test_gemini_converter_builds_inline_image_part() -> None:
    """Convert an image part to Gemini inline image data."""
    pytest.importorskip("google.genai")
    from backend.agent.llm.gemini import GeminiMixin

    image = b"visual-bytes"
    user_content = media_inputs.build_multimodal_user_content(
        "Inspect this flow.",
        [("flow.webp", "image/webp", image)],
    )

    contents, system_instruction = GeminiMixin()._to_gemini_contents([
        {"role": "user", "content": user_content},
    ])

    assert system_instruction is None
    assert contents[0].parts[0].text == "Inspect this flow."
    assert contents[0].parts[1].inline_data.mime_type == "image/webp"
    assert bytes(contents[0].parts[1].inline_data.data) == image


def test_creator_attachment_persists_image_bytes_and_returns_multimodal_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Persist creator image bytes and return multimodal input content.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    image = b"flow-image"
    upload = SimpleNamespace(
        filename="flow.png",
        content_type="image/png",
        reads=0,
    )

    async def read_upload() -> bytes:
        """Return the uploaded image bytes.

        Returns:
            The test image content.
        """
        upload.reads += 1
        return image

    upload.read = read_upload
    monkeypatch.setattr(media_inputs, "model_supports_image_input", lambda *_: True)
    monkeypatch.setattr(
        file_text_extractor,
        "extract_text_from_bytes",
        lambda *_: pytest.fail("image bytes must bypass text extraction"),
    )

    connection = Mock()

    @contextmanager
    def fake_transaction() -> Generator[Mock, None, None]:
        """Yield the mocked database connection.

        Yields:
            Mock database connection.
        """
        yield connection

    monkeypatch.setattr(db_module, "db_transaction", fake_transaction)
    monkeypatch.setattr(queries_module, "load_query", lambda path: path)
    session_manager = SimpleNamespace(get_last_turn_number=lambda _creator_id: 0)

    file_contents, raw_files, image_contents, video_contents, audio_contents = asyncio.run(
        process_creator_attachments(
            [upload],
            "creator-session",
            session_manager,
            model="vision-model",
            provider="google",
        )
    )

    assert file_contents == [
        ("flow.png", "[Imagen adjunta; contenido visual disponible para el modelo.]")
    ]
    assert raw_files == [("flow.png", image, None)]
    assert image_contents == [("flow.png", "image/png", image)]
    assert video_contents == []
    assert audio_contents == []
    assert connection.execute.call_args.args[1][4] == image


def test_creator_audio_attachment_saves_transcript_and_uses_native_audio_when_supported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Persist audio bytes and transcript, sending native audio only if supported.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    audio = b"voice-data"
    transcript = "I pronounced the word clearly."
    upload = SimpleNamespace(
        filename="pronunciation.wav",
        content_type="audio/wav",
    )

    async def read_upload() -> bytes:
        """Return the uploaded audio bytes.

        Returns:
            The audio content.
        """
        return audio

    async def fake_transcription(
        content: bytes,
        *,
        filename: str,
        content_type: str | None,
        language: str | None,
    ) -> str:
        """Return a fixed transcript after validating the transcription request.

        Args:
            content: Uploaded audio bytes.
            filename: Original upload filename.
            content_type: MIME type reported by the upload.
            language: Optional transcription language hint.

        Returns:
            The fake transcript.
        """
        assert content == audio
        assert filename == upload.filename
        assert content_type == "audio/wav"
        assert language is None
        return transcript

    upload.read = read_upload
    monkeypatch.setattr(media_inputs, "model_supports_audio_input", lambda *_args: True)
    monkeypatch.setattr(
        "backend.agent.utils.audio_transcription.transcribe_audio_with_groq",
        fake_transcription,
    )
    monkeypatch.setattr(
        file_text_extractor,
        "extract_text_from_bytes",
        lambda *_: pytest.fail("audio bytes must bypass text extraction"),
    )
    connection = Mock()

    @contextmanager
    def fake_transaction() -> Generator[Mock, None, None]:
        """Yield the mocked database connection.

        Yields:
            The mocked connection.
        """
        yield connection

    monkeypatch.setattr(db_module, "db_transaction", fake_transaction)
    monkeypatch.setattr(queries_module, "load_query", lambda path: path)
    session_manager = SimpleNamespace(get_last_turn_number=lambda _creator_id: 0)

    file_contents, raw_files, image_contents, video_contents, audio_contents = asyncio.run(
        process_creator_attachments(
            [upload],
            "creator-session",
            session_manager,
            model="audio-model",
            provider="google",
        )
    )

    assert file_contents == [(
        "pronunciation.wav",
        "[Audio adjunto; contenido de audio disponible para el modelo.]",
    )]
    assert raw_files == [("pronunciation.wav", audio, transcript)]
    assert image_contents == []
    assert video_contents == []
    assert audio_contents == [("pronunciation.wav", "audio/wav", audio)]
    assert connection.execute.call_args.args[0] == "attachments/insert_with_transcription.sql"
    assert connection.execute.call_args.args[1][4] == audio
    assert connection.execute.call_args.args[1][5] == transcript

    monkeypatch.setattr(media_inputs, "model_supports_audio_input", lambda *_args: False)
    file_contents, _, _, _, audio_contents = asyncio.run(
        process_creator_attachments(
            [upload],
            "creator-session",
            session_manager,
            model="text-model",
            provider="google",
        )
    )
    assert file_contents == [("pronunciation.wav", transcript)]
    assert audio_contents == []


def test_creator_accepts_videos_only_when_the_model_declares_support(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Persist supported video attachments and reject them before reading otherwise."""
    video_bytes = b"creator-video"
    upload = SimpleNamespace(filename="clip.mp4", content_type="video/mp4")

    async def read_upload() -> bytes:
        return video_bytes

    upload.read = read_upload
    monkeypatch.setattr(media_inputs, "model_supports_video_input", lambda *_: True)
    monkeypatch.setattr(
        file_text_extractor,
        "extract_text_from_bytes",
        lambda *_: pytest.fail("video bytes must bypass text extraction"),
    )
    connection = Mock()

    @contextmanager
    def fake_transaction() -> Generator[Mock, None, None]:
        yield connection

    monkeypatch.setattr(db_module, "db_transaction", fake_transaction)
    monkeypatch.setattr(queries_module, "load_query", lambda path: path)
    session_manager = SimpleNamespace(get_last_turn_number=lambda _creator_id: 0)

    file_contents, raw_files, image_contents, video_contents, audio_contents = asyncio.run(
        process_creator_attachments(
            [upload],
            "creator-session",
            session_manager,
            model="video-model",
            provider="google",
        )
    )

    assert file_contents == [(
        "clip.mp4",
        "[Video adjunto; contenido audiovisual disponible para el modelo.]",
    )]
    assert raw_files == [("clip.mp4", video_bytes, None)]
    assert image_contents == []
    assert video_contents == [("clip.mp4", "video/mp4", video_bytes)]
    assert audio_contents == []

    unsupported_upload = SimpleNamespace(
        filename="clip.mp4",
        content_type="video/mp4",
        reads=0,
    )

    async def read_unsupported_upload() -> bytes:
        unsupported_upload.reads += 1
        return video_bytes

    unsupported_upload.read = read_unsupported_upload
    monkeypatch.setattr(media_inputs, "model_supports_video_input", lambda *_: False)
    with pytest.raises(ValueError, match="no admite videos"):
        asyncio.run(
            process_creator_attachments(
                [unsupported_upload],
                "creator-session",
                session_manager,
                model="text-model",
                provider="google",
            )
        )
    assert unsupported_upload.reads == 0


def test_creator_passes_selected_model_and_images_to_agent_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forward the creator model override and image bytes to the agent loop.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    from backend.agent.loop import agent_loop
    from backend.routes.create import common

    selected_parameters = {"model": "selected-vision-model", "provider": "openai"}
    image_contents = [("flow.png", "image/png", b"flow-image")]
    video_contents = [("clip.mp4", "video/mp4", b"flow-video")]
    captured: dict[str, Any] = {}
    instances = sys.modules["backend.instances"]
    monkeypatch.setattr(
        instances,
        "agent",
        SimpleNamespace(tools=SimpleNamespace(tools_registry=lambda _permissions: [])),
    )
    monkeypatch.setattr(common, "find_created_item", lambda *_args: None)

    class StubAgentLoop:
        """Capture the creator turn arguments without invoking a model."""

        def __init__(self, _agent: Any, _session_manager: Any) -> None:
            """Initialize the test loop.

            Args:
                _agent: Stub agent instance.
                _session_manager: Stub creator session manager.
            """

        async def run(self, **kwargs: Any) -> AsyncIterator[str]:
            """Capture the model inputs and finish the simulated stream.

            Args:
                **kwargs: Arguments forwarded to ``AgentLoop.run``.

            Yields:
                End-of-stream marker.
            """
            captured.update(kwargs)
            yield "data: [DONE]\n\n"

    monkeypatch.setattr(agent_loop, "AgentLoop", StubAgentLoop)

    async def consume_creator_turn() -> list[str]:
        """Collect the creator SSE events.

        Returns:
            Events yielded by the creator turn.
        """
        return [
            event
            async for event in common.stream_creator_turn(
                kind="workflow",
                creator_id="creator-session",
                user_message="Inspect the attached workflow.",
                system_prompt="Create the requested workflow.",
                session_manager=object(),
                parameters=selected_parameters,
                image_contents=image_contents,
                video_contents=video_contents,
            )
        ]

    events = asyncio.run(consume_creator_turn())

    assert events == ["data: [DONE]\n\n", "data: [DONE]\n\n"]
    assert captured["parameters"] == selected_parameters
    assert captured["image_contents"] == image_contents
    assert captured["video_contents"] == video_contents


@pytest.mark.parametrize(
    ("supports_audio", "native_recording", "provider", "transcript"),
    [
        (True, False, "google", "Audio transcript."),
        (False, False, "google", "Audio transcript."),
        (True, True, "google", "Audio transcript."),
        (True, True, "google", ""),
        (True, True, "openai", "Audio transcript."),
    ],
)
def test_main_chat_uploads_multimodal_bytes_and_passes_media_input(
    monkeypatch: pytest.MonkeyPatch,
    supports_audio: bool,
    native_recording: bool,
    provider: str,
    transcript: str,
) -> None:
    """Persist attachment-only multimodal turns and pass supported media.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        supports_audio: Whether the selected model accepts native audio input.
        native_recording: Whether the audio was captured by the chat microphone.
        provider: Provider selected for the chat request.
        transcript: Transcription result persisted with the uploaded audio.

    Returns:
        ``None``.
    """
    session_events: list[tuple[str, str]] = []

    def create_session(
        session_id: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """Record creation of the new chat session.

        Args:
            session_id: Session identifier supplied to the chat route.
            metadata: Optional session metadata supplied by the route.

        Returns:
            A successful session-creation response.
        """
        del metadata
        session_events.append(("create", session_id))
        return {"status": "success"}

    test_session_manager = SimpleNamespace(
        create_session=create_session,
        get_session_metadata=lambda _session_id: {},
        get_last_turn_number=lambda _session_id: 0,
    )
    monkeypatch.setattr(
        sys.modules["backend.instances"],
        "session_manager",
        test_session_manager,
        raising=False,
    )
    from backend.routes import chat as chat_module

    image = b"main-chat-image"
    upload = SimpleNamespace(filename="flow.png", content_type="image/png")
    video = b"x" * (26 * 1024 * 1024)
    video_upload = SimpleNamespace(filename="clip.mp4", content_type="video/mp4")
    audio = b"main-chat-audio"
    audio_upload = SimpleNamespace(filename="voice.wav", content_type="audio/wav")
    transcription_calls = 0

    async def read_upload() -> bytes:
        """Return the uploaded test image.

        Returns:
            The image bytes.
        """
        return image

    upload.read = read_upload

    async def read_video_upload() -> bytes:
        """Return the uploaded test video."""
        return video

    video_upload.read = read_video_upload

    async def read_audio_upload() -> bytes:
        """Return the uploaded audio bytes.

        Returns:
            The audio content.
        """
        return audio

    audio_upload.read = read_audio_upload

    async def fake_transcription(
        content: bytes,
        *,
        filename: str,
        content_type: str | None,
        language: str | None,
    ) -> str:
        """Return a fixed transcript after validating the transcription request.

        Args:
            content: Uploaded audio bytes.
            filename: Original upload filename.
            content_type: MIME type reported by the upload.
            language: Optional transcription language hint.

        Returns:
            The fake transcript.
        """
        assert content == audio
        assert filename == audio_upload.filename
        assert content_type == "audio/wav"
        assert language is None
        nonlocal transcription_calls
        transcription_calls += 1
        return transcript

    captured: dict[str, Any] = {}
    saved_attachments: list[tuple[str, bytes, str, str | None, str | None]] = []
    test_agent = SimpleNamespace(provider=provider, _resolved_model="vision-model")
    monkeypatch.setattr(chat_module, "agent", test_agent)
    monkeypatch.setattr(chat_module, "session_manager", test_session_manager)
    monkeypatch.setattr(chat_module, "model_supports_image_input", lambda *_args: True)
    monkeypatch.setattr(chat_module, "model_supports_video_input", lambda *_args: True)
    monkeypatch.setattr(
        chat_module,
        "model_supports_audio_input",
        lambda *_args: supports_audio,
    )
    monkeypatch.setattr(
        "backend.agent.utils.audio_transcription.transcribe_audio_with_groq",
        fake_transcription,
    )

    def save_attachments(
        session_id: str,
        _turn_number: int,
        attachments: list[tuple[str, bytes, str, str | None, str | None]],
    ) -> None:
        """Record attachment persistence after the session is created.

        Args:
            session_id: Session identifier supplied to the chat route.
            _turn_number: Turn number assigned to the uploaded files.
            attachments: Files and extracted text to persist.
        """
        session_events.append(("attachments", session_id))
        saved_attachments.extend(attachments)

    monkeypatch.setattr(
        chat_module,
        "_save_attachments",
        save_attachments,
    )

    class StubAgentLoop:
        """Capture the main-chat turn inputs without calling a model."""

        def __init__(self, agent: Any, session_manager: Any) -> None:
            """Initialize the test loop.

            Args:
                agent: Stub agent instance.
                session_manager: Stub session manager.
            """

        def run(self, **kwargs: Any) -> AsyncIterator[str]:
            """Capture the loop arguments and return a terminal event.

            Args:
                **kwargs: Arguments forwarded to ``AgentLoop.run``.

            Returns:
                An async iterator with an SSE completion marker.
            """
            captured.update(kwargs)

            async def events() -> AsyncIterator[str]:
                """Yield a terminal SSE event.

                Yields:
                    End-of-stream marker.
                """
                yield "data: [DONE]\n\n"

            return events()

    async def is_disconnected() -> bool:
        """Keep the simulated chat request connected.

        Returns:
            ``False`` because the test client remains connected.
        """
        return False

    monkeypatch.setattr(chat_module, "AgentLoop", StubAgentLoop)

    async def invoke_chat() -> Any:
        """Invoke the main-chat route with multimodal attachments only.

        Returns:
            The route's streaming response.
        """
        return await chat_module.chat_endpoint(
            request=SimpleNamespace(is_disconnected=is_disconnected),
            message="",
            session_id="main-chat-session",
            chat_config=json.dumps({
                "version": 1,
                "target": {"type": "router", "name": None},
                "model": {
                    "provider": provider,
                    "model": "vision-model",
                    "parameters": {},
                },
                "resources": {
                    "agentes": [],
                    "tools": [],
                    "skills": [],
                    "rag": [],
                },
            }),
            stream_id=None,
            telegram_chat_id=None,
            native_audio_filename=audio_upload.filename if native_recording else None,
            files=[upload, video_upload, audio_upload],
        )

    response = asyncio.run(invoke_chat())

    async def read_response() -> bytes:
        """Collect the route's streaming response body.

        Returns:
            The full response body.
        """
        chunks = [chunk async for chunk in response.body_iterator]
        return b"".join(
            chunk.encode("utf-8") if isinstance(chunk, str) else chunk
            for chunk in chunks
        )

    body = asyncio.run(read_response())

    assert body == b"data: [DONE]\n\n"
    assert session_events == [
        ("create", "main-chat-session"),
        ("attachments", "main-chat-session"),
    ]
    assert saved_attachments == [
        (
            "flow.png",
            image,
            "[Imagen adjunta; contenido visual disponible para el modelo.]",
            None,
            "image/png",
        ),
        (
            "clip.mp4",
            video,
            "[Video adjunto; contenido audiovisual disponible para el modelo.]",
            None,
            "video/mp4",
        ),
        (
            "voice.wav",
            audio,
            "[Audio adjunto; contenido de audio disponible para el modelo.]"
            if supports_audio and provider == "google"
            else transcript,
            transcript,
            "audio/wav",
        ),
    ]
    assert captured["image_contents"] == [("flow.png", "image/png", image)]
    assert captured["video_contents"] == [("clip.mp4", "video/mp4", video)]
    native_audio_supported = supports_audio and provider == "google"
    assert captured["audio_contents"] == (
        [("voice.wav", "audio/wav", audio)] if native_audio_supported else None
    )
    expected_file_content = (
        "[Audio adjunto; contenido de audio disponible para el modelo.]"
        if native_audio_supported
        else transcript
    )
    assert ("voice.wav", expected_file_content) in captured["file_contents"]
    expected_guardrail_content = transcript or (
        "[Audio adjunto; contenido de audio disponible para el modelo.]"
        if native_audio_supported
        else transcript
    )
    assert (
        "voice.wav",
        expected_guardrail_content
        or "[Audio adjunto; contenido de audio disponible para el modelo.]",
    ) in captured["guardrail_file_contents"]
    assert (
        "voice.wav",
        transcript or expected_file_content,
    ) in captured["title_context"]
    assert transcription_calls == 1


def test_chat_rejects_empty_message_without_attachments() -> None:
    """Reject an empty chat turn when it has no attached files.

    Returns:
        ``None``.
    """
    from backend.routes import chat as chat_module

    async def invoke_chat() -> Any:
        """Invoke the chat route without text or files.

        Returns:
            The route's validation response.
        """
        return await chat_module.chat_endpoint(
            request=SimpleNamespace(),
            message="",
            session_id="empty-chat-session",
            chat_config=None,
            stream_id=None,
            telegram_chat_id=None,
            files=None,
        )

    response = asyncio.run(invoke_chat())

    assert response.status_code == 422
    assert b"Escrib" in response.body


def test_new_chat_creates_session_before_audio_only_media_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create the session and defer its title context until a media-only turn.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    from backend.agent.loop import media_oneshot
    from backend.routes import chat as chat_module

    session_ids: set[str] = set()
    dispatch_order: list[str] = []
    audio = b"spoken audio"
    audio_upload = SimpleNamespace(filename="voice.wav", content_type="audio/wav")

    async def read_audio_upload() -> bytes:
        """Return the uploaded audio bytes.

        Returns:
            The test audio content.
        """
        return audio

    audio_upload.read = read_audio_upload

    def create_session(
        session_id: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        """Create a fake session for the media-only request.

        Args:
            session_id: Session identifier supplied to the chat route.
            metadata: Optional session metadata supplied by the route.

        Returns:
            A successful session-creation response.
        """
        del metadata
        session_ids.add(session_id)
        dispatch_order.append("create_session")
        return {"status": "success"}

    test_session_manager = SimpleNamespace(
        create_session=create_session,
        get_session_metadata=lambda _session_id: {},
        get_last_turn_number=lambda _session_id: 0,
    )
    test_agent = SimpleNamespace(provider="google", _resolved_model="tts-model")
    monkeypatch.setattr(chat_module, "agent", test_agent)
    monkeypatch.setattr(chat_module, "session_manager", test_session_manager)
    monkeypatch.setattr(chat_module, "model_supports_audio_input", lambda *_args: True)
    monkeypatch.setattr(
        "backend.agent.utils.audio_transcription.transcribe_audio_with_groq",
        lambda *_args, **_kwargs: asyncio.sleep(0, result="Recognized speech."),
    )
    monkeypatch.setattr(chat_module, "_save_attachments", lambda *_args: None)
    monkeypatch.setattr(
        "backend.agent.utils.model_catalog.get_reasoning_options",
        lambda *_args: {"output_modalities": ["audio"]},
    )

    def run_media_turn(**kwargs: Any) -> AsyncIterator[str]:
        """Assert the session exists before starting the media-only turn.

        Args:
            **kwargs: Arguments forwarded to ``run_media_oneshot``.

        Returns:
            An async iterator containing a terminal SSE event.
        """
        assert kwargs["session_id"] in session_ids
        assert kwargs["audio_contents"] == [("voice.wav", "audio/wav", audio)]
        assert kwargs["title_context"] == [("voice.wav", "Recognized speech.")]
        dispatch_order.append("run_media_oneshot")

        async def events() -> AsyncIterator[str]:
            """Yield a terminal event for the simulated media turn.

            Yields:
                An SSE stream completion marker.
            """
            yield "data: [DONE]\n\n"

        return events()

    monkeypatch.setattr(media_oneshot, "run_media_oneshot", run_media_turn)

    async def is_disconnected() -> bool:
        """Keep the simulated chat request connected.

        Returns:
            ``False`` because the test client remains connected.
        """
        return False

    async def invoke_chat() -> Any:
        """Invoke the chat route with a new audio-only-model session.

        Returns:
            The route's streaming response.
        """
        return await chat_module.chat_endpoint(
            request=SimpleNamespace(is_disconnected=is_disconnected),
            message="Speak this text.",
            session_id="new-tts-session",
            chat_config=None,
            stream_id=None,
            telegram_chat_id=None,
            native_audio_filename=audio_upload.filename,
            files=[audio_upload],
        )

    response = asyncio.run(invoke_chat())

    async def read_response() -> bytes:
        """Collect the media-only route response.

        Returns:
            The complete response body.
        """
        chunks = [chunk async for chunk in response.body_iterator]
        return b"".join(
            chunk.encode("utf-8") if isinstance(chunk, str) else chunk
            for chunk in chunks
        )

    body = asyncio.run(read_response())

    assert response.status_code == 200
    assert body == b"data: [DONE]\n\n"
    assert dispatch_order == ["create_session", "run_media_oneshot"]


def test_new_chat_returns_error_when_session_creation_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop the chat request when its new session cannot be created.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    from backend.routes import chat as chat_module

    monkeypatch.setattr(
        chat_module,
        "session_manager",
        SimpleNamespace(
            get_session_metadata=lambda _session_id: {},
            create_session=lambda _session_id, metadata=None: {
                "status": "error",
                "message": "database unavailable",
            }
        ),
    )

    async def invoke_chat() -> Any:
        """Invoke the chat route without a usable session manager.

        Returns:
            The route's error response.
        """
        return await chat_module.chat_endpoint(
            request=SimpleNamespace(),
            message="Hello.",
            session_id="session-create-failure",
            chat_config=None,
            stream_id=None,
            telegram_chat_id=None,
            files=None,
        )

    response = asyncio.run(invoke_chat())

    assert response.status_code == 500
    assert response.body == (
        b'{"status":"error","message":"database unavailable"}'
    )


def test_creator_uses_current_chat_model_when_no_override_is_selected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the chat model when creators have no model override.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    image = b"flow-image"
    upload = SimpleNamespace(filename="flow.png", content_type="image/png")

    async def read_upload() -> bytes:
        """Return the uploaded image bytes.

        Returns:
            The test image content.
        """
        return image

    upload.read = read_upload
    checked_models = []
    monkeypatch.setattr(
        media_inputs,
        "model_supports_image_input",
        lambda provider, model: checked_models.append((provider, model)) or True,
    )
    monkeypatch.setattr(
        file_text_extractor,
        "extract_text_from_bytes",
        lambda *_: pytest.fail("image bytes must bypass text extraction"),
    )
    connection = Mock()

    @contextmanager
    def fake_transaction() -> Generator[Mock, None, None]:
        """Yield the mocked database connection.

        Yields:
            Mock database connection.
        """
        yield connection

    monkeypatch.setattr(db_module, "db_transaction", fake_transaction)
    monkeypatch.setattr(queries_module, "load_query", lambda path: path)
    session_manager = SimpleNamespace(get_last_turn_number=lambda _creator_id: 0)

    _, raw_files, image_contents, video_contents, audio_contents = asyncio.run(
        process_creator_attachments([upload], "creator-session", session_manager)
    )

    assert checked_models == [("google", "vision-model")]
    assert raw_files == [("flow.png", image, None)]
    assert image_contents == [("flow.png", "image/png", image)]
    assert video_contents == []
    assert audio_contents == []
    assert connection.execute.call_args.args[1][4] == image


def test_creator_rejects_images_when_effective_model_lacks_support(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject images when the effective model does not support them.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    upload = SimpleNamespace(
        filename="flow.png",
        content_type="image/png",
        reads=0,
    )

    async def read_upload() -> bytes:
        """Return the uploaded image bytes.

        Returns:
            The test image content.
        """
        upload.reads += 1
        return b"flow-image"

    upload.read = read_upload
    monkeypatch.setattr(media_inputs, "model_supports_image_input", lambda *_: False)
    session_manager = SimpleNamespace(get_last_turn_number=lambda _creator_id: 0)

    with pytest.raises(ValueError, match="no admite imágenes"):
        asyncio.run(
            process_creator_attachments(
                [upload],
                "creator-session",
                session_manager,
                model="text-model",
                provider="google",
            )
        )
    assert upload.reads == 0


def test_creator_surfaces_attachment_persistence_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Propagate attachment persistence failures to the creator request.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    upload = SimpleNamespace(filename="notes.txt", content_type="text/plain")

    async def read_upload() -> bytes:
        """Return the uploaded text attachment bytes.

        Returns:
            The test attachment content.
        """
        return b"notes"

    upload.read = read_upload
    monkeypatch.setattr(
        file_text_extractor,
        "extract_text_from_bytes",
        lambda *_: SimpleNamespace(success=True, text="notes"),
    )

    class FailedTransaction:
        """Context manager that simulates a failed database transaction."""

        def __enter__(self) -> None:
            """Raise the simulated database write failure.

            Raises:
                RuntimeError: Always, to simulate a failed transaction.
            """
            raise RuntimeError("database write failed")

        def __exit__(self, *_args: Any) -> bool:
            """Allow the simulated transaction exception to propagate.

            Args:
                *_args: Exception details supplied by the context manager protocol.

            Returns:
                ``False`` so the exception is not suppressed.
            """
            return False

    monkeypatch.setattr(db_module, "db_transaction", FailedTransaction)
    session_manager = SimpleNamespace(get_last_turn_number=lambda _creator_id: 0)

    with pytest.raises(RuntimeError, match="database write failed"):
        asyncio.run(
            process_creator_attachments(
                [upload],
                "creator-session",
                session_manager,
            )
        )


def test_creator_rejects_more_files_than_the_attachment_limit() -> None:
    """Reject creator requests that exceed the attachment count limit."""
    uploads = [
        SimpleNamespace(filename=f"file-{index}.txt", content_type="text/plain")
        for index in range(4)
    ]
    session_manager = SimpleNamespace(get_last_turn_number=lambda _creator_id: 0)

    with pytest.raises(ValueError, match="hasta 3 archivos"):
        asyncio.run(
            process_creator_attachments(
                uploads,
                "creator-session",
                session_manager,
            )
        )


def test_video_stream_uses_responses_api_and_preserves_tool_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Send video input through Responses API and normalize streamed tool calls."""
    from backend.agent.llm import streaming as streaming_module

    captured: dict[str, Any] = {}
    tool_call = SimpleNamespace(
        type="function_call",
        call_id="call-1",
        id="fc-1",
        name="lookup",
        arguments='{"query":"clip"}',
    )
    completed = SimpleNamespace(
        output_text="The clip shows a river.",
        output=[tool_call],
        usage=SimpleNamespace(input_tokens=5, output_tokens=7, total_tokens=12),
    )

    async def create(**kwargs: Any) -> AsyncIterator[Any]:
        captured.update(kwargs)

        async def events() -> AsyncIterator[Any]:
            yield SimpleNamespace(type="response.output_text.delta", delta="The clip shows a river.")
            yield SimpleNamespace(type="response.completed", response=completed)

        return events()

    class TestStreamer(streaming_module.StreamingMixin):
        provider = "openrouter"
        _openai_clients = {"openrouter": SimpleNamespace(responses=SimpleNamespace(create=create))}

        def clean(self, text: str) -> str:
            return text

        def _record_spend(self, *_args: Any) -> None:
            pass

    monkeypatch.setattr(
        streaming_module,
        "_resolve_api_type",
        lambda _provider: ("openrouter", "openai-compatible"),
    )
    monkeypatch.setattr(streaming_module, "translate_reasoning", lambda **_kwargs: {})

    async def collect() -> list[dict[str, Any]]:
        return [
            event
            async for event in TestStreamer().llm_streaming(
                model="video-model",
                messages=[{
                    "role": "user",
                    "content": media_inputs.build_multimodal_user_content(
                        "Summarize this.",
                        [],
                        [("clip.mp4", "video/mp4", b"video")],
                    ),
                }],
            )
        ]

    events = asyncio.run(collect())

    assert captured["input"] == [{
        "role": "user",
        "content": [
            {"type": "input_text", "text": "Summarize this."},
            {
                "type": "input_video",
                "video_url": "data:video/mp4;base64,dmlkZW8=",
            },
        ],
    }]
    assert captured["stream"] is True
    assert any(event == {"type": "chunk", "content": "The clip shows a river."} for event in events)
    assert any(
        event["type"] == "tool_calls_detected"
        and event["content"] == [{"id": "call-1", "name": "lookup", "args": {"query": "clip"}}]
        for event in events
    )


def test_video_completion_uses_responses_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Route non-streaming video requests through the Responses API."""
    from backend.agent.llm import completion as completion_module

    captured: dict[str, Any] = {}

    async def create(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return SimpleNamespace(
            output_text="A river flows through the scene.",
            output=[],
            usage=SimpleNamespace(input_tokens=4, output_tokens=6, total_tokens=10),
        )

    class TestCompletion(completion_module.CompletionMixin):
        provider = "openrouter"
        _openai_clients = {"openrouter": SimpleNamespace(responses=SimpleNamespace(create=create))}

        def clean(self, text: str) -> str:
            return text

        def _normalize_tool_calls(self, calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return calls

        def _record_spend(self, *_args: Any) -> None:
            pass

    monkeypatch.setattr(
        completion_module,
        "_resolve_api_type",
        lambda _provider: ("openrouter", "openai-compatible"),
    )
    monkeypatch.setattr(completion_module, "translate_reasoning", lambda **_kwargs: {})

    result = asyncio.run(
        TestCompletion().llm_process(
            model="video-model",
            provider="openrouter",
            messages=[{
                "role": "user",
                "content": media_inputs.build_multimodal_user_content(
                    "Summarize this.",
                    [],
                    [("clip.mp4", "video/mp4", b"video")],
                ),
            }],
        )
    )

    assert captured["input"][0]["content"][1]["type"] == "input_video"
    assert result["status"] == "success"
    assert result["data"] == "A river flows through the scene."


def test_rag_applies_the_larger_limit_only_to_videos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Allow videos above the normal cap while keeping text files at 50 MB."""
    from backend.routes import rag as rag_module

    video_limit = 3 * 1024 * 1024
    normal_limit = 2 * 1024 * 1024
    monkeypatch.setattr(rag_module, "MAX_VIDEO_BYTES", video_limit)
    monkeypatch.setattr(rag_module, "MAX_BYTES", normal_limit)

    class Upload:
        def __init__(self, filename: str, content: bytes) -> None:
            self.filename = filename
            self.content = content
            self.offset = 0

        async def read(self, size: int) -> bytes:
            chunk = self.content[self.offset : self.offset + size]
            self.offset += len(chunk)
            return chunk

    content = b"x" * (normal_limit + 512 * 1024)
    video_upload = Upload("clip.mp4", content)
    text_upload = Upload("notes.txt", content)
    indexed: list[tuple[str, bytes, str]] = []

    async def fake_index(
        _db: Any,
        _collection: str,
        filename: str,
        content_bytes: bytes,
        media_kind: str,
        results: list[dict[str, Any]],
        _errors: list[dict[str, Any]],
    ) -> None:
        indexed.append((filename, content_bytes, media_kind))
        results.append({"filename": filename, "chunks": 1})

    class FakeDb:
        def get_collection(self, _name: str) -> None:
            return None

    monkeypatch.setattr(rag_module, "get_vector_db", lambda: FakeDb())
    monkeypatch.setattr(rag_module, "_index_media_file", fake_index)
    monkeypatch.setattr(
        rag_module,
        "extract_text_from_bytes",
        lambda *_: pytest.fail("oversized text file must be rejected before extraction"),
    )

    response = asyncio.run(
        rag_module.upload_files(
            "test-collection",
            [video_upload, text_upload],
            chunk_size=None,
            overlap=None,
        )
    )

    assert response["status"] == "success", response
    assert indexed == [("clip.mp4", content, "video")]
    assert response["data"]["processed"] == [{"filename": "clip.mp4", "chunks": 1}]
    assert response["data"]["errors"] == [{
        "filename": "notes.txt",
        "error": "Excede el tamaño máximo de 2 MB.",
    }]
