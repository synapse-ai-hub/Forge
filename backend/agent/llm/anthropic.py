"""Anthropic-native message and tool conversions."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from backend.agent.utils.media_inputs import decode_image_data_url


class AnthropicMixin:
    """Translate the internal chat representation to Anthropic Messages."""

    def _to_anthropic_messages(
        self, messages: list[dict[str, Any]]
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Convert internal messages, tool calls, results, and image parts.

        Args:
            messages: Internal OpenAI-shaped conversation history.

        Returns:
            The combined system instruction and Anthropic message list.

        Raises:
            ValueError: If a message or multimodal content part is invalid.
        """
        system_parts: list[str] = []
        converted: list[dict[str, Any]] = []
        pending_tool_results: list[dict[str, Any]] = []

        def flush_tool_results() -> None:
            """Append buffered tool results as one Anthropic user message."""
            if pending_tool_results:
                converted.append(
                    {"role": "user", "content": list(pending_tool_results)}
                )
                pending_tool_results.clear()

        def content_blocks(content: Any, *, allow_images: bool) -> list[dict[str, Any]]:
            """Convert internal text and image parts to Anthropic content blocks.

            Args:
                content: String or OpenAI-style list of content parts.
                allow_images: Whether image URL parts are valid for this role.

            Returns:
                Anthropic text and image content blocks.

            Raises:
                ValueError: If a content part is malformed or unsupported.
            """
            if isinstance(content, str):
                return [{"type": "text", "text": content}] if content else []
            if content is None:
                return []
            if not isinstance(content, list):
                return [{"type": "text", "text": str(content)}]

            blocks: list[dict[str, Any]] = []
            for part in content:
                if not isinstance(part, dict):
                    raise ValueError("Invalid Anthropic message content part.")
                if part.get("type") == "text":
                    text = str(part.get("text") or "")
                    if text:
                        blocks.append({"type": "text", "text": text})
                elif part.get("type") == "image_url" and allow_images:
                    image_url = part.get("image_url")
                    url = image_url.get("url") if isinstance(image_url, dict) else None
                    if not isinstance(url, str) or not url:
                        raise ValueError("Anthropic image part is missing its URL.")
                    if url.startswith("data:"):
                        mime_type, image_data = decode_image_data_url(url)
                        blocks.append({
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": mime_type,
                                "data": base64.b64encode(image_data).decode("ascii"),
                            },
                        })
                    else:
                        blocks.append({
                            "type": "image",
                            "source": {"type": "url", "url": url},
                        })
                else:
                    raise ValueError(
                        f"Unsupported Anthropic message content part: {part.get('type')}"
                    )
            return blocks

        for message in messages:
            role = message.get("role")
            if role in ("system", "developer"):
                flush_tool_results()
                text = message.get("content")
                if text:
                    system_parts.append(str(text))
                continue

            if role == "tool":
                tool_call_id = message.get("tool_call_id")
                if not isinstance(tool_call_id, str) or not tool_call_id:
                    raise ValueError("Anthropic tool result is missing tool_call_id.")
                result = message.get("content")
                if not isinstance(result, str):
                    result = json.dumps(result, ensure_ascii=False)
                pending_tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tool_call_id,
                    "content": result,
                })
                continue

            flush_tool_results()
            if role == "user":
                blocks = content_blocks(message.get("content"), allow_images=True)
                if not blocks:
                    raise ValueError("Anthropic user messages cannot have empty content.")
                converted.append({"role": "user", "content": blocks})
                continue

            if role == "assistant":
                blocks = content_blocks(message.get("content"), allow_images=False)
                tool_calls = message.get("tool_calls") or []
                saved_anthropic_content = next(
                    (
                        call.get("anthropic_content")
                        for call in tool_calls
                        if isinstance(call, dict)
                        and isinstance(call.get("anthropic_content"), list)
                    ),
                    None,
                )
                if saved_anthropic_content is not None:
                    if not all(isinstance(block, dict) for block in saved_anthropic_content):
                        raise ValueError("Saved Anthropic response content is invalid.")
                    blocks = list(saved_anthropic_content)
                for tool_call in (() if saved_anthropic_content is not None else tool_calls):
                    if not isinstance(tool_call, dict):
                        raise ValueError("Invalid Anthropic assistant tool call.")
                    function = tool_call.get("function")
                    if isinstance(function, dict):
                        name = function.get("name")
                        arguments = function.get("arguments", {})
                    else:
                        name = tool_call.get("name")
                        arguments = tool_call.get("args", {})
                    if isinstance(arguments, str):
                        try:
                            arguments = json.loads(arguments)
                        except json.JSONDecodeError as exc:
                            raise ValueError(
                                "Anthropic tool call arguments are invalid JSON."
                            ) from exc
                    if not isinstance(arguments, dict):
                        raise ValueError("Anthropic tool call input must be an object.")
                    name = str(name or "")
                    if not name:
                        raise ValueError("Anthropic tool call is missing its name.")
                    blocks.append({
                        "type": "tool_use",
                        "id": tool_call.get("id") or f"call_{uuid.uuid4().hex}",
                        "name": name,
                        "input": arguments,
                    })
                if blocks:
                    converted.append({"role": "assistant", "content": blocks})
                continue

            raise ValueError(f"Unsupported Anthropic message role: {role!r}")

        flush_tool_results()
        system = "\n\n".join(system_parts) or None
        return system, converted

    def _to_anthropic_tools(
        self, tools: list[dict[str, Any]] | None
    ) -> list[dict[str, Any]]:
        """Convert OpenAI-style function declarations to Anthropic tools."""
        converted: list[dict[str, Any]] = []
        for tool in tools or []:
            if not isinstance(tool, dict):
                raise ValueError("Invalid Anthropic tool declaration.")
            function = tool.get("function", tool)
            if not isinstance(function, dict) or not function.get("name"):
                raise ValueError("Anthropic tool declaration is missing its name.")
            schema = function.get("parameters") or {
                "type": "object",
                "properties": {},
            }
            if not isinstance(schema, dict):
                raise ValueError("Anthropic tool input schema must be an object.")
            converted.append({
                "name": str(function["name"]),
                "description": str(function.get("description") or ""),
                "input_schema": schema,
            })
        return converted

    def _build_anthropic_request(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        system: str | None,
        tools: list[dict[str, Any]] | None,
        temperature: float | None,
        top_p: float | None,
        max_tokens: int | None,
        json_mode: bool,
        extra_kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        """Build the shared Messages API request arguments."""
        request: dict[str, Any] = {
            **extra_kwargs,
            "model": model,
            "max_tokens": max_tokens if max_tokens is not None else 4096,
            "messages": messages,
        }
        if system:
            request["system"] = system
        if temperature is not None:
            request["temperature"] = temperature
        if top_p is not None:
            request["top_p"] = top_p
        if tools:
            request["tools"] = self._to_anthropic_tools(tools)
        if json_mode and "output_config" not in request:
            request["output_config"] = {
                "format": {
                    "type": "json_schema",
                    "schema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": True,
                    },
                },
            }
        return request

    def _anthropic_tool_calls(self, response: Any) -> list[dict[str, Any]]:
        """Extract Anthropic tool-use blocks in the agent's normalized shape."""
        response_blocks = getattr(response, "content", None) or []
        has_thinking = any(
            getattr(block, "type", None) in ("thinking", "redacted_thinking")
            for block in response_blocks
        )
        preserved_content: list[dict[str, Any]] | None = None
        if has_thinking:
            preserved_content = []
            for block in response_blocks:
                model_dump = getattr(block, "model_dump", None)
                if not callable(model_dump):
                    raise ValueError(
                        "Cannot preserve Anthropic thinking block from response."
                    )
                dumped = model_dump(mode="json", by_alias=True, exclude_none=True)
                if not isinstance(dumped, dict):
                    raise ValueError("Anthropic response content block is invalid.")
                preserved_content.append(dumped)

        calls: list[dict[str, Any]] = []
        for block in response_blocks:
            if getattr(block, "type", None) != "tool_use":
                continue
            tool_input = getattr(block, "input", None)
            if not isinstance(tool_input, dict):
                raise ValueError("Anthropic returned a tool input that is not an object.")
            tool_id = str(getattr(block, "id", "") or "")
            tool_name = str(getattr(block, "name", "") or "")
            if not tool_id or not tool_name:
                raise ValueError("Anthropic returned a tool call without an id or name.")
            call = {
                "id": tool_id,
                "name": tool_name,
                "args": tool_input,
            }
            if preserved_content is not None and not calls:
                call["anthropic_content"] = preserved_content
            calls.append(call)
        return calls

    def _anthropic_usage(self, usage: Any) -> dict[str, int] | None:
        """Normalize Anthropic token usage."""
        if usage is None:
            return None
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        return {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        }
