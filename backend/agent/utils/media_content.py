"""Parse generated media embedded in persisted assistant messages."""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urlsplit

_MEDIA_TAG_RE = re.compile(
    r"<(?P<tag>img|audio|video)\b(?P<attributes>[^>]*)>"
    r"(?:\s*</(?P=tag)\s*>)?",
    re.IGNORECASE,
)
_SRC_ATTRIBUTE_RE = re.compile(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_ALT_ATTRIBUTE_RE = re.compile(r"""\balt\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_DATA_URL_RE = re.compile(
    r"^data:(?P<mime>(?:image/(?:gif|jpeg|png|webp)|"
    r"audio/(?:flac|mp4|mpeg|ogg|wav|webm)|video/(?:mp4|quicktime)));"
    r"base64,(?P<data>[A-Za-z0-9+/]+={0,2})$",
    re.IGNORECASE,
)


def extract_media_blocks(content: str) -> list[dict[str, Any]]:
    """Split persisted assistant content into text and generated-media blocks.

    Args:
        content: Assistant message text that may contain HTML media tags.

    Returns:
        Ordered text and media blocks. Data URLs are returned as base64 payloads;
        non-data URLs are kept as media URLs.
    """
    blocks: list[dict[str, Any]] = []
    cursor = 0
    for match in _MEDIA_TAG_RE.finditer(content):
        preceding_text = content[cursor : match.start()]
        if preceding_text.strip():
            blocks.append({"type": "text", "content": preceding_text})

        src_match = _SRC_ATTRIBUTE_RE.search(match.group("attributes"))
        if src_match is None:
            blocks.append({"type": "text", "content": match.group(0)})
            cursor = match.end()
            continue

        src = html.unescape(src_match.group(1) or src_match.group(2) or "").strip()
        media_type = match.group("tag").lower()
        if media_type == "img":
            media_type = "image"
        block: dict[str, Any] = {"type": media_type}
        data_match = _DATA_URL_RE.fullmatch(src)
        if (
            data_match
            and len(data_match.group("data")) % 4 == 0
            and data_match.group("mime").split("/", 1)[0].lower() == media_type
        ):
            block["mime"] = data_match.group("mime").lower()
            if media_type == "video":
                block["url"] = src
            else:
                block["b64"] = data_match.group("data")
        elif _is_safe_media_url(src, media_type):
            block["url"] = src
        else:
            blocks.append({"type": "text", "content": match.group(0)})
            cursor = match.end()
            continue

        alt_match = _ALT_ATTRIBUTE_RE.search(match.group("attributes"))
        if alt_match:
            block["file_name"] = html.unescape(
                alt_match.group(1) or alt_match.group(2) or ""
            )
        blocks.append(block)
        cursor = match.end()

    trailing_text = content[cursor:]
    if trailing_text.strip():
        blocks.append({"type": "text", "content": trailing_text})
    return blocks or ([{"type": "text", "content": content}] if content else [])


def _is_safe_media_url(source: str, media_type: str) -> bool:
    """Check whether an embedded media URL uses an allowed scheme.

    Args:
        source: Source URL extracted from an assistant media tag.
        media_type: The media tag type.

    Returns:
        ``True`` for HTTP(S) URLs and generated-video store paths.
    """
    try:
        parsed = urlsplit(source)
    except ValueError:
        return False
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return True
    return media_type == "video" and source.startswith("store/outputs/")


def extract_assistant_media(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect generated media blocks from a session's assistant messages.

    Args:
        messages: Session messages in chronological order.

    Returns:
        Generated image, audio, and video blocks in message order.
    """
    return [
        block
        for message in messages
        if message.get("role") == "assistant"
        for block in extract_media_blocks(message.get("content") or "")
        if block.get("type") in ("image", "audio", "video")
    ]


def render_media_block(block: dict[str, Any]) -> str:
    """Render a generated-media block as safe HTML for message persistence.

    Args:
        block: A generated image, audio, or video block.

    Returns:
        An HTML media tag with escaped attributes.

    Raises:
        ValueError: If the block type or media source is invalid.
    """
    media_type = block.get("type")
    if media_type not in ("image", "audio", "video"):
        raise ValueError(f"Unsupported media block type: {media_type}")

    mime_type = str(block.get("mime") or {
        "image": "image/png",
        "audio": "audio/mpeg",
        "video": "video/mp4",
    }[media_type])
    encoded = block.get("b64")
    source = (
        f"data:{mime_type};base64,{encoded}"
        if isinstance(encoded, str) and encoded
        else block.get("url")
    )
    if not isinstance(source, str) or not source:
        raise ValueError("Media block has no usable source.")

    escaped_source = html.escape(source, quote=True)
    if media_type == "image":
        alt = html.escape(str(block.get("file_name") or "Generated image"), quote=True)
        return f'<img src="{escaped_source}" alt="{alt}" style="max-width:100%;border-radius:8px;" />'
    if media_type == "audio":
        return f'<audio controls src="{escaped_source}" style="width:100%;"></audio>'
    return f'<video controls src="{escaped_source}" style="max-width:100%;border-radius:8px;"></video>'
