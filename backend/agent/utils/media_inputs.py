"""Helpers for safely passing supported image attachments to chat models."""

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
_IMAGE_DATA_URL = re.compile(
    r"^data:(image/(?:gif|jpeg|png|webp));base64,([A-Za-z0-9+/]+={0,2})$"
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
    extension_mime = _IMAGE_MIME_BY_EXTENSION.get(PurePath(filename).suffix.lower())

    if declared.startswith("image/"):
        if declared not in _SUPPORTED_IMAGE_MIMES:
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


def model_supports_image_input(provider: str | None, model: str | None) -> bool:
    """Check whether a model declares image input support.

    Args:
        provider: Provider identifier.
        model: Model identifier.

    Returns:
        ``True`` only when the model catalog declares image input support.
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
            "Could not read image-input capability for %s/%s: %s",
            provider_name,
            model_name,
            exc,
        )
        log_error(str(exc), source="media_inputs.py:model_supports_image_input")
        return False

    modalities = capabilities.get("input_modalities") if isinstance(capabilities, dict) else None
    return isinstance(modalities, list) and any(
        str(modality).strip().lower() == "image" for modality in modalities
    )


def build_multimodal_user_content(
    text: str,
    images: list[tuple[str, str, bytes]],
) -> list[dict[str, Any]]:
    """Build OpenAI-compatible text and image parts for one user message.

    Args:
        text: Text content of the user message.
        images: Image filename, MIME type, and binary data tuples.

    Returns:
        OpenAI-compatible text and image content parts.

    Raises:
        ValueError: If an image MIME type is unsupported or its data is empty.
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
