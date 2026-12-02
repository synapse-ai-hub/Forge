"""Conversions for OpenAI Responses API requests that contain video input."""

from __future__ import annotations

import json
from typing import Any


def has_video_input(messages: list[dict[str, Any]]) -> bool:
    """Return whether any message contains a video content part."""
    return any(
        isinstance(part, dict) and part.get("type") == "video_url"
        for message in messages
        for part in (message.get("content") if isinstance(message.get("content"), list) else [])
    )


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def to_responses_input(
    messages: list[dict[str, Any]],
) -> tuple[str | None, list[dict[str, Any]]]:
    """Convert OpenAI chat messages to Responses API instructions and input."""
    instructions: list[str] = []
    items: list[dict[str, Any]] = []

    for message in messages:
        role = message.get("role")
        content = message.get("content")
        if role in ("system", "developer"):
            if content:
                instructions.append(str(content))
            continue

        if role == "tool":
            call_id = message.get("tool_call_id")
            if not isinstance(call_id, str) or not call_id:
                raise ValueError("Responses API tool output is missing tool_call_id.")
            output = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            items.append({
                "type": "function_call_output",
                "call_id": call_id,
                "output": output,
            })
            continue

        if role not in ("user", "assistant"):
            continue

        api_role = role
        parts: list[dict[str, Any]] = []
        if isinstance(content, str):
            if content:
                part_type = "input_text" if role == "user" else "output_text"
                parts.append({"type": part_type, "text": content})
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    raise ValueError("Invalid Responses API message content part.")
                part_type = part.get("type")
                if part_type == "text":
                    text = str(part.get("text") or "")
                    if text:
                        text_type = "input_text" if role == "user" else "output_text"
                        parts.append({"type": text_type, "text": text})
                elif part_type == "image_url" and role == "user":
                    image = part.get("image_url")
                    url = image.get("url") if isinstance(image, dict) else None
                    if not isinstance(url, str) or not url:
                        raise ValueError("Responses API image part is missing its URL.")
                    parts.append({"type": "input_image", "image_url": url})
                elif part_type == "video_url" and role == "user":
                    video = part.get("video_url")
                    url = video.get("url") if isinstance(video, dict) else None
                    if not isinstance(url, str) or not url:
                        raise ValueError("Responses API video part is missing its URL.")
                    parts.append({"type": "input_video", "video_url": url})
                else:
                    raise ValueError(f"Unsupported Responses API message part: {part_type}")
        elif content is not None:
            part_type = "input_text" if role == "user" else "output_text"
            parts.append({"type": part_type, "text": str(content)})

        if parts:
            items.append({"role": api_role, "content": parts})

        if role == "assistant":
            for call in message.get("tool_calls") or []:
                function = _field(call, "function", call)
                call_id = _field(call, "id") or _field(call, "call_id")
                name = _field(function, "name")
                arguments = _field(function, "arguments", _field(function, "args", {}))
                if not isinstance(call_id, str) or not call_id or not isinstance(name, str) or not name:
                    raise ValueError("Responses API function call is missing its id or name.")
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments, ensure_ascii=False)
                items.append({
                    "type": "function_call",
                    "call_id": call_id,
                    "name": name,
                    "arguments": arguments,
                })

    return ("\n\n".join(instructions) or None), items


def to_responses_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Convert Chat Completions function tools to Responses function tools."""
    converted: list[dict[str, Any]] = []
    for tool in tools or []:
        function = tool.get("function", tool)
        if not isinstance(function, dict) or not isinstance(function.get("name"), str):
            raise ValueError("Invalid function tool for the Responses API.")
        converted.append({
            "type": "function",
            "name": function["name"],
            "description": function.get("description") or "",
            "parameters": function.get("parameters") or {
                "type": "object",
                "properties": {},
            },
        })
    return converted


def response_tool_calls(response: Any) -> list[dict[str, Any]]:
    """Extract normalized function calls from a Responses API result."""
    calls: list[dict[str, Any]] = []
    for item in _field(response, "output", []) or []:
        if _field(item, "type") != "function_call":
            continue
        arguments = _field(item, "arguments", "{}")
        try:
            parsed = json.loads(arguments) if isinstance(arguments, str) else arguments
        except json.JSONDecodeError:
            parsed = {}
        calls.append({
            "id": _field(item, "call_id") or _field(item, "id") or "",
            "name": _field(item, "name") or "",
            "args": parsed if isinstance(parsed, dict) else {},
        })
    return calls
