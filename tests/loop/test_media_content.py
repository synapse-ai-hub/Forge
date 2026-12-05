"""Tests for persisted generated-media parsing."""

from __future__ import annotations

import pytest
from backend.agent.llm import api_type
from backend.agent.utils import media_inputs
from backend.agent.utils.media_content import (
    extract_assistant_media,
    extract_media_blocks,
    render_media_block,
)


def test_extract_media_blocks_preserves_order_and_decodes_data_url_metadata() -> None:
    """Split text and generated image/audio/video sources in order.

    Returns:
        ``None``.
    """
    content = (
        'Before <img src="data:image/png;base64,aGVsbG8=" alt="chart" /> '
        '<audio controls src="data:audio/mpeg;base64,YQ=="></audio> '
        '<video controls src="https://media.example/video.mp4"></video> after'
    )

    assert extract_media_blocks(content) == [
        {"type": "text", "content": "Before "},
        {
            "type": "image",
            "mime": "image/png",
            "b64": "aGVsbG8=",
            "file_name": "chart",
        },
        {"type": "audio", "mime": "audio/mpeg", "b64": "YQ=="},
        {"type": "video", "url": "https://media.example/video.mp4"},
        {"type": "text", "content": " after"},
    ]


def test_extract_assistant_media_ignores_non_assistant_rows() -> None:
    """Collect generated media only from assistant content.

    Returns:
        ``None``.
    """
    messages = [
        {"role": "user", "content": '<img src="https://media.example/user.png" />'},
        {"role": "assistant", "content": '<img src="data:image/png;base64,YQ==" />'},
    ]

    assert extract_assistant_media(messages) == [
        {"type": "image", "mime": "image/png", "b64": "YQ=="}
    ]


def test_unsafe_media_sources_remain_sanitizable_text() -> None:
    """Do not convert script-capable URLs into rendered media blocks.

    Returns:
        ``None``.
    """
    content = '<img src="javascript:alert(1)" />'

    assert extract_media_blocks(content) == [{"type": "text", "content": content}]


def test_unsupported_data_url_mime_remains_text() -> None:
    """Keep unsupported embedded formats out of rendered media blocks.

    Returns:
        ``None``.
    """
    content = '<img src="data:image/svg+xml;base64,PHN2Zz4=" />'

    assert extract_media_blocks(content) == [{"type": "text", "content": content}]


def test_render_media_block_escapes_media_attributes() -> None:
    """Escape media source and alt text before persisting a tag.

    Returns:
        ``None``.
    """
    rendered = render_media_block({
        "type": "image",
        "url": 'https://media.example/image.png?x="quoted"',
        "file_name": 'image "one"',
    })

    assert rendered == (
        '<img src="https://media.example/image.png?x=&quot;quoted&quot;" '
        'alt="image &quot;one&quot;" style="max-width:100%;border-radius:8px;" />'
    )


@pytest.mark.asyncio
async def test_delegated_media_builds_parent_multimodal_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pass supported generated image, audio, and video to the parent model.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    monkeypatch.setattr(api_type, "_resolve_api_type", lambda provider: (provider or "", "google"))
    monkeypatch.setattr(media_inputs, "model_supports_image_input", lambda *_args: True)
    monkeypatch.setattr(media_inputs, "model_supports_video_input", lambda *_args: True)
    monkeypatch.setattr(media_inputs, "model_supports_audio_input", lambda *_args: True)

    parts = await media_inputs.build_delegated_media_user_content(
        [
            {"type": "image", "mime": "image/png", "b64": "YQ=="},
            {"type": "video", "url": "data:video/mp4;base64,Yg=="},
            {"type": "audio", "mime": "audio/mpeg", "b64": "Yw=="},
        ],
        "media-agent",
        "google",
        "vision-model",
    )

    assert [part["type"] for part in parts] == [
        "text",
        "image_url",
        "video_url",
        "audio_url",
    ]
    assert parts[1]["image_url"]["url"] == "data:image/png;base64,YQ=="
    assert parts[2]["video_url"]["url"] == "data:video/mp4;base64,Yg=="
    assert parts[3]["audio_url"]["url"] == "data:audio/mpeg;base64,Yw=="


@pytest.mark.asyncio
async def test_delegated_media_does_not_send_unsupported_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Describe unsupported generated media without creating a bad model part.

    Args:
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        ``None``.
    """
    monkeypatch.setattr(api_type, "_resolve_api_type", lambda provider: (provider or "", "google"))
    monkeypatch.setattr(media_inputs, "model_supports_image_input", lambda *_args: False)

    parts = await media_inputs.build_delegated_media_user_content(
        [{"type": "image", "mime": "image/png", "b64": "YQ=="}],
        "media-agent",
        "google",
        "text-only-model",
    )

    assert len(parts) == 1
    assert "could not be passed as model input" in parts[0]["text"]
