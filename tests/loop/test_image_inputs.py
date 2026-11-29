"""Tests for capability-gated image attachments and provider conversions."""

from __future__ import annotations

import asyncio
import base64
import sys
from contextlib import contextmanager
from types import ModuleType, SimpleNamespace
from typing import Any, AsyncIterator, Generator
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

    file_contents, raw_files, image_contents = asyncio.run(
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
    assert raw_files == [("flow.png", image)]
    assert image_contents == [("flow.png", "image/png", image)]
    assert connection.execute.call_args.args[1][4] == image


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
            )
        ]

    events = asyncio.run(consume_creator_turn())

    assert events == ["data: [DONE]\n\n", "data: [DONE]\n\n"]
    assert captured["parameters"] == selected_parameters
    assert captured["image_contents"] == image_contents


def test_main_chat_uploads_image_bytes_and_passes_image_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Persist a main-chat image attachment and pass its bytes to the loop.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    test_session_manager = SimpleNamespace(get_last_turn_number=lambda _session_id: 0)
    monkeypatch.setattr(
        sys.modules["backend.instances"],
        "session_manager",
        test_session_manager,
        raising=False,
    )
    from backend.routes import chat as chat_module

    image = b"main-chat-image"
    upload = SimpleNamespace(filename="flow.png", content_type="image/png")

    async def read_upload() -> bytes:
        """Return the uploaded test image.

        Returns:
            The image bytes.
        """
        return image

    upload.read = read_upload
    captured: dict[str, Any] = {}
    saved_attachments: list[tuple[str, bytes, str]] = []
    test_agent = SimpleNamespace(provider="openai", _resolved_model="vision-model")
    monkeypatch.setattr(chat_module, "agent", test_agent)
    monkeypatch.setattr(chat_module, "session_manager", test_session_manager)
    monkeypatch.setattr(chat_module, "model_supports_image_input", lambda *_args: True)
    monkeypatch.setattr(
        chat_module,
        "_save_attachments",
        lambda _session_id, _turn_number, attachments: saved_attachments.extend(attachments),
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
        """Invoke the main-chat route with one image attachment.

        Returns:
            The route's streaming response.
        """
        return await chat_module.chat_endpoint(
            request=SimpleNamespace(is_disconnected=is_disconnected),
            message="Inspect this flow.",
            session_id="main-chat-session",
            stream_id=None,
            telegram_chat_id=None,
            files=[upload],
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
    assert saved_attachments == [
        (
            "flow.png",
            image,
            "[Imagen adjunta; contenido visual disponible para el modelo.]",
        )
    ]
    assert captured["image_contents"] == [("flow.png", "image/png", image)]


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

    _, raw_files, image_contents = asyncio.run(
        process_creator_attachments([upload], "creator-session", session_manager)
    )

    assert checked_models == [("google", "vision-model")]
    assert raw_files == [("flow.png", image)]
    assert image_contents == [("flow.png", "image/png", image)]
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
