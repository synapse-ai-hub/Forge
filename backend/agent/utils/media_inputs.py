"""Helpers for safely passing supported media attachments to chat models."""

from __future__ import annotations

import base64
import logging
import re
from pathlib import PurePath
from typing import Any

from backend.agent.utils.error_logger import log_error

logger = logging.getLogger(__name__)

_IMAGE_MIME_BY_EXTENSION = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_SUPPORTED_IMAGE_MIMES = frozenset(_IMAGE_MIME_BY_EXTENSION.values())
_VIDEO_MIME_BY_EXTENSION = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
}
_SUPPORTED_VIDEO_MIMES = frozenset(_VIDEO_MIME_BY_EXTENSION.values())
_IMAGE_DATA_URL = re.compile(
    r"^data:(image/(?:gif|jpeg|png|webp));base64,([A-Za-z0-9+/]+={0,2})$"
)
_VIDEO_DATA_URL = re.compile(
    r"^data:(video/(?:mp4|quicktime));base64,([A-Za-z0-9+/]+={0,2})$"
)


def get_image_mime_type(filename: str, content_type: str | None = None) -> str | None:
    """Return the supported image MIME type for a filename and upload MIME.

    Only GIF, JPEG, PNG, and WebP are accepted. A recognized upload MIME takes
    precedence when the filename has no known image extension; conflicting
    recognized metadata is rejected.

    Args:
        filename: Uploaded file name.
        content_type: MIME type reported by the upload, if available.

    Returns:
        The validated MIME type, or ``None`` when the metadata is unsupported.
    """
    declared = (content_type or "").split(";", 1)[0].strip().lower()
    extension = PurePath(filename).suffix.lower()
    extension_mime = _IMAGE_MIME_BY_EXTENSION.get(extension)

    if declared.startswith("image/"):
        if declared not in _SUPPORTED_IMAGE_MIMES:
            return None
        if extension in _VIDEO_MIME_BY_EXTENSION:
            return None
        if extension_mime and declared != extension_mime:
            return None
        return declared

    if declared not in ("", "application/octet-stream", "application/binary"):
        return None
    return extension_mime


def is_image_upload(filename: str, content_type: str | None = None) -> bool:
    """Return whether upload metadata identifies an image, supported or not.

    Args:
        filename: Uploaded file name.
        content_type: MIME type reported by the upload, if available.

    Returns:
        ``True`` when the metadata identifies an image.
    """
    declared = (content_type or "").split(";", 1)[0].strip().lower()
    return declared.startswith("image/") or PurePath(filename).suffix.lower() in _IMAGE_MIME_BY_EXTENSION


def get_video_mime_type(filename: str, content_type: str | None = None) -> str | None:
    """Validate video upload metadata and return its supported MIME type.

    Only MP4 and QuickTime videos are accepted. A recognized upload MIME takes
    precedence when the filename has no known video extension; conflicting
    recognized metadata is rejected.

    Args:
        filename: Uploaded file name.
        content_type: MIME type reported by the upload, if available.

    Returns:
        The validated MIME type, or ``None`` when the metadata is unsupported.
    """
    declared = (content_type or "").split(";", 1)[0].strip().lower()
    extension = PurePath(filename).suffix.lower()
    extension_mime = _VIDEO_MIME_BY_EXTENSION.get(extension)

    if declared.startswith("video/"):
        if declared not in _SUPPORTED_VIDEO_MIMES:
            return None
        if extension in _IMAGE_MIME_BY_EXTENSION:
            return None
        if extension_mime and declared != extension_mime:
            return None
        return declared

    if declared not in ("", "application/octet-stream", "application/binary"):
        return None
    return extension_mime


def is_video_upload(filename: str, content_type: str | None = None) -> bool:
    """Check whether upload metadata identifies a video.

    Args:
        filename: Uploaded file name.
        content_type: MIME type reported by the upload, if available.

    Returns:
        ``True`` when the MIME type or file extension identifies a video.
    """
    declared = (content_type or "").split(";", 1)[0].strip().lower()
    return declared.startswith("video/") or PurePath(filename).suffix.lower() in _VIDEO_MIME_BY_EXTENSION


def _model_supports_input(
    provider: str | None,
    model: str | None,
    modality: str,
) -> bool:
    """Check whether the model catalog declares support for an input modality.

    Args:
        provider: Provider identifier, or ``None`` when it is unavailable.
        model: Model identifier, or ``None`` when it is unavailable.
        modality: Input modality to check, such as ``"image"`` or ``"video"``.

    Returns:
        ``True`` when the catalog lists the modality for the model.
        ``False`` when the model/provider is missing, the modality is absent,
        or capability lookup fails.
    """
    provider_name = (provider or "").strip()
    model_name = (model or "").strip()
    if not provider_name or not model_name:
        return False

    try:
        if provider_name.upper() == "LOCAL":
            from backend.agent.utils.model_resolver import get_model_reasoning_options

            capabilities = get_model_reasoning_options("LOCAL", model_name)
        else:
            from backend.agent.utils.model_catalog import get_reasoning_options

            capabilities = get_reasoning_options(provider_name, model_name)
    except Exception as exc:
        logger.warning(
            "Could not read %s-input capability for %s/%s: %s",
            modality,
            provider_name,
            model_name,
            exc,
        )
        log_error(str(exc), source="media_inputs.py:_model_supports_input")
        return False

    modalities = capabilities.get("input_modalities") if isinstance(capabilities, dict) else None
    return isinstance(modalities, list) and any(
        str(value).strip().lower() == modality for value in modalities
    )


def model_supports_image_input(provider: str | None, model: str | None) -> bool:
    """Check whether a model declares image input support.

    Args:
        provider: Provider identifier, or ``None`` when it is unavailable.
        model: Model identifier, or ``None`` when it is unavailable.

    Returns:
        ``True`` when the model catalog lists image input support.
    """
    return _model_supports_input(provider, model, "image")


def model_supports_video_input(provider: str | None, model: str | None) -> bool:
    """Check whether a model declares video input support.

    Args:
        provider: Provider identifier, or ``None`` when it is unavailable.
        model: Model identifier, or ``None`` when it is unavailable.

    Returns:
        ``True`` when the provider API and model catalog support video input.
    """
    from backend.agent.llm.api_type import _resolve_api_type

    _, api_type = _resolve_api_type(provider)
    if api_type not in ("google", "openai-compatible"):
        return False
    return _model_supports_input(provider, model, "video")


def build_multimodal_user_content(
    text: str,
    images: list[tuple[str, str, bytes]],
    videos: list[tuple[str, str, bytes]] | None = None,
) -> list[dict[str, Any]]:
    """Build OpenAI-compatible text, image, and video parts for one user message.

    Args:
        text: Text content of the user message.
        images: Image filename, MIME type, and binary data tuples.
        videos: Optional video filename, MIME type, and binary data tuples.

    Returns:
        OpenAI-compatible text, image, and video content parts.

    Raises:
        ValueError: If a media MIME type is unsupported or its data is empty.
    """
    parts: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for filename, mime_type, image_data in images:
        mime = (mime_type or "").strip().lower()
        if mime not in _SUPPORTED_IMAGE_MIMES:
            raise ValueError(f"Unsupported image MIME type for {filename}: {mime_type}")
        if not image_data:
            raise ValueError(f"Image attachment is empty: {filename}")
        encoded = base64.b64encode(image_data).decode("ascii")
        parts.append({
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{encoded}"},
        })
    for filename, mime_type, video_data in videos or []:
        mime = (mime_type or "").strip().lower()
        if mime not in _SUPPORTED_VIDEO_MIMES:
            raise ValueError(f"Unsupported video MIME type for {filename}: {mime_type}")
        if not video_data:
            raise ValueError(f"Video attachment is empty: {filename}")
        encoded = base64.b64encode(video_data).decode("ascii")
        parts.append({
            "type": "video_url",
            "video_url": {"url": f"data:{mime};base64,{encoded}"},
        })
    return parts


def decode_image_data_url(data_url: str) -> tuple[str, bytes]:
    """Decode a supported image data URL.

    Args:
        data_url: Base64-encoded image data URL.

    Returns:
        The image MIME type and decoded bytes.

    Raises:
        ValueError: If the URL, base64 data, or decoded image is invalid.
    """
    match = _IMAGE_DATA_URL.fullmatch(data_url)
    if not match:
        raise ValueError("Invalid or unsupported image data URL.")
    try:
        image_data = base64.b64decode(match.group(2), validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid base64 image data.") from exc
    if not image_data:
        raise ValueError("Image data URL is empty.")
    return match.group(1), image_data


def decode_video_data_url(data_url: str) -> tuple[str, bytes]:
    """Decode a supported MP4 or QuickTime data URL.

    Args:
        data_url: Base64-encoded video data URL.

    Returns:
        The video MIME type and decoded bytes.

    Raises:
        ValueError: If the URL, base64 data, or decoded video is invalid.
    """
    match = _VIDEO_DATA_URL.fullmatch(data_url)
    if not match:
        raise ValueError("Invalid or unsupported video data URL.")
    try:
        video_data = base64.b64decode(match.group(2), validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid base64 video data.") from exc
    if not video_data:
        raise ValueError("Video data URL is empty.")
    return match.group(1), video_data


def to_ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert OpenAI-style image parts to Ollama's per-message images field.

    Args:
        messages: OpenAI-style conversation messages.

    Returns:
        Messages with image data moved to Ollama's ``images`` field.

    Raises:
        ValueError: If a multimodal message part or image data URL is invalid.
    """
    converted: list[dict[str, Any]] = []
    for message in messages:
        entry = dict(message)
        content = entry.get("content")
        if not isinstance(content, list):
            converted.append(entry)
            continue

        text_parts: list[str] = []
        images: list[str] = []
        for part in content:
            if not isinstance(part, dict):
                raise ValueError("Invalid multimodal message part.")
            if part.get("type") == "text":
                text_parts.append(str(part.get("text") or ""))
            elif part.get("type") == "image_url":
                image_url = part.get("image_url")
                url = image_url.get("url") if isinstance(image_url, dict) else None
                if not isinstance(url, str):
                    raise ValueError("Image message part is missing its data URL.")
                _, image_data = decode_image_data_url(url)
                images.append(base64.b64encode(image_data).decode("ascii"))
            else:
                raise ValueError(f"Unsupported multimodal message part: {part.get('type')}")

        entry["content"] = "".join(text_parts)
        if images:
            entry["images"] = images
        converted.append(entry)
    return converted
