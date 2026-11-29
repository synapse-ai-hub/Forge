"""Tests for the native Anthropic adapter."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import anthropic

from backend.agent.llm.anthropic import AnthropicMixin
from backend.agent.llm.completion import CompletionMixin
from backend.agent.llm.streaming import StreamingMixin
from backend.agent.llm.tool_calls import ToolCallsMixin


class AnthropicTestAgent(
    ToolCallsMixin,
    AnthropicMixin,
    CompletionMixin,
    StreamingMixin,
):
    """Provide the shared mixins with a stub Anthropic client."""

    provider = "anthropic"
    anthropic_client: Any = None

    def clean(self, text: str) -> str:
        """Return cleaned output for the completion mixin."""
        return text.strip()

    def _record_spend(self, *_args: Any) -> None:
        """Ignore spend recording in adapter tests."""
        _ = _args
        pass


def test_anthropic_message_conversion_handles_images_and_tool_round_trip() -> None:
    """Convert images and tool results to the Anthropic Messages format."""
    agent = AnthropicTestAgent()
    messages = [
        {"role": "system", "content": "Be concise."},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Inspect this."},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,aW1hZ2U="},
                },
            ],
        },
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "toolu_123", "name": "inspect", "args": {"depth": 2}}
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "toolu_123",
            "content": "inspection complete",
        },
    ]

    system, converted = agent._to_anthropic_messages(messages)

    assert system == "Be concise."
    assert converted == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Inspect this."},
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": "aW1hZ2U=",
                    },
                },
            ],
        },
        {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_123",
                    "name": "inspect",
                    "input": {"depth": 2},
                }
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_123",
                    "content": "inspection complete",
                }
            ],
        },
    ]


def test_anthropic_tool_round_trip_preserves_signed_thinking_blocks() -> None:
    """Keep signed thinking blocks intact when replaying an assistant tool call."""
    agent = AnthropicTestAgent()
    raw_content = [
        {"type": "thinking", "thinking": "Need to inspect.", "signature": "signed"},
        {"type": "text", "text": "I will check."},
        {
            "type": "tool_use",
            "id": "toolu_123",
            "name": "inspect",
            "input": {"depth": 2},
        },
    ]

    class ResponseBlock:
        """Represent one SDK response block in the test fixture."""

        def __init__(self, value: dict[str, Any]) -> None:
            """Initialize a block exposing the fields used by the adapter."""
            self.value = value
            self.type = value["type"]
            self.id = value.get("id")
            self.name = value.get("name")
            self.input = value.get("input")

        def model_dump(
            self, *, mode: str, by_alias: bool, exclude_none: bool
        ) -> dict[str, Any]:
            """Return the block in the JSON-compatible SDK representation."""
            assert mode == "json"
            assert by_alias
            assert exclude_none
            return self.value

    response = SimpleNamespace(
        content=[ResponseBlock(block) for block in raw_content]
    )
    tool_calls = agent._normalize_tool_calls(agent._anthropic_tool_calls(response))

    _, converted = agent._to_anthropic_messages(
        [
            {
                "role": "assistant",
                "content": "I will check.",
                "tool_calls": tool_calls,
            }
        ]
    )

    assert converted == [{"role": "assistant", "content": raw_content}]


def test_anthropic_completion_uses_sdk_and_normalizes_contract(
    monkeypatch: Any,
) -> None:
    """Call the Messages API and normalize its response to the app contract."""
    from backend.agent.llm import completion as completion_module

    captured: dict[str, Any] = {}

    async def create(**kwargs: Any) -> Any:
        """Capture the Anthropic request and return a representative response."""
        captured.update(kwargs)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="answer"),
                SimpleNamespace(
                    type="tool_use",
                    id="toolu_response",
                    name="lookup",
                    input={"query": "weather"},
                ),
            ],
            usage=SimpleNamespace(input_tokens=8, output_tokens=4),
        )

    agent = AnthropicTestAgent()
    agent.anthropic_client = SimpleNamespace(
        messages=SimpleNamespace(create=create)
    )
    monkeypatch.setattr(
        completion_module,
        "_resolve_api_type",
        lambda provider: (provider, provider),
    )

    result = asyncio.run(agent.llm_process(
        model="claude-test",
        provider="anthropic",
        messages=[
            {"role": "system", "content": "Use tools when needed."},
            {"role": "user", "content": "Check the weather."},
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "lookup",
                    "description": "Look up weather.",
                    "parameters": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                    },
                },
            }
        ],
        max_tokens=128,
        cleaned_output=False,
        json_format=True,
    ))

    assert result["status"] == "success"
    assert result["data"] == "answer"
    assert result["tool_calls"] == [
        {
            "id": "toolu_response",
            "name": "lookup",
            "args": {"query": "weather"},
        }
    ]
    assert result["usage"]["prompt_tokens"] == 8
    assert captured["system"] == "Use tools when needed."
    assert captured["max_tokens"] == 128
    assert captured["tools"][0]["input_schema"]["type"] == "object"
    assert captured["output_config"]["format"]["type"] == "json_schema"


def test_anthropic_stream_emits_text_reasoning_usage_and_tool_calls(
    monkeypatch: Any,
) -> None:
    """Emit normalized text, reasoning, usage, and tool-call stream events."""
    from backend.agent.llm import streaming as streaming_module

    captured: dict[str, Any] = {}
    final_message = SimpleNamespace(
        content=[
            SimpleNamespace(
                type="tool_use",
                id="toolu_streamed",
                name="lookup",
                input={"query": "weather"},
            )
        ],
        usage=SimpleNamespace(input_tokens=9, output_tokens=5),
    )
    stream_events = [
        SimpleNamespace(
            type="message_start",
            message=SimpleNamespace(
                usage=SimpleNamespace(input_tokens=9, output_tokens=0)
            ),
        ),
        SimpleNamespace(
            type="content_block_delta",
            delta=SimpleNamespace(type="thinking_delta", thinking="reasoning"),
        ),
        SimpleNamespace(
            type="content_block_delta",
            delta=SimpleNamespace(type="text_delta", text="answer"),
        ),
        SimpleNamespace(
            type="message_delta",
            usage=SimpleNamespace(output_tokens=5),
        ),
    ]

    class FakeStream:
        """Provide the asynchronous context manager used by the SDK stream."""

        async def __aenter__(self) -> FakeStream:
            """Return this stream when entering the context."""
            return self

        async def __aexit__(self, *_args: Any) -> None:
            """Close the fake stream context."""
            _ = _args
            return None

        def __aiter__(self) -> Any:
            """Yield the configured SDK events asynchronously."""
            async def events() -> Any:
                """Yield each event captured for this stream."""
                for event in stream_events:
                    yield event

            return events()

        async def get_final_message(self) -> Any:
            """Return the final SDK message after streaming completes."""
            return final_message

    def stream(**kwargs: Any) -> FakeStream:
        """Capture stream request arguments and return the fake stream."""
        captured.update(kwargs)
        return FakeStream()

    agent = AnthropicTestAgent()
    agent.anthropic_client = SimpleNamespace(
        messages=SimpleNamespace(stream=stream)
    )
    monkeypatch.setattr(
        streaming_module,
        "_resolve_api_type",
        lambda provider: (provider, provider),
    )

    async def collect() -> list[dict[str, Any]]:
        """Collect all normalized events emitted by the streaming mixin."""
        return [
            event
            async for event in agent.llm_streaming(
                model="claude-test",
                provider="anthropic",
                messages=[{"role": "user", "content": "Check the weather."}],
                max_tokens=128,
            )
        ]

    events = asyncio.run(collect())

    assert [event["type"] for event in events] == [
        "reasoning",
        "chunk",
        "usage",
        "tool_calls_detected",
    ]
    assert events[0]["content"] == "reasoning"
    assert events[1]["content"] == "answer"
    assert events[2]["content"]["prompt_tokens"] == 9
    assert events[2]["content"]["completion_tokens"] == 5
    assert events[3]["content"][0]["id"] == "toolu_streamed"
    assert captured["messages"][0]["role"] == "user"


def test_anthropic_key_validation_uses_models_api(monkeypatch: Any) -> None:
    """Validate an Anthropic key by listing one model through its SDK."""
    from backend.agent.utils import provider_keys

    calls: list[dict[str, Any]] = []

    class FakeModels:
        """Stub the Anthropic models endpoint."""

        def list(self, *, limit: int) -> list[str]:
            """Record the list limit and return one available model."""
            calls.append({"limit": limit})
            return ["claude-test"]

    class FakeClient:
        """Stub the synchronous Anthropic client."""

        models = FakeModels()

        def __init__(self, *, api_key: str) -> None:
            """Record the key supplied to the client."""
            calls.append({"api_key": api_key})

    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)

    result = provider_keys.validate_key("anthropic", "test-key")

    assert result["status"] == "success"
    assert calls == [{"api_key": "test-key"}, {"limit": 1}]


def test_agent_rebuilds_anthropic_client_after_key_save(monkeypatch: Any) -> None:
    """Recreate the Anthropic client using the saved provider key."""
    from backend.agent import agent as agent_module

    calls: list[dict[str, Any]] = []

    class FakeAsyncAnthropic:
        """Stub the asynchronous Anthropic client constructor."""

        def __init__(self, *, api_key: str) -> None:
            """Record the key supplied during client reconstruction."""
            calls.append({"api_key": api_key})

    agent = agent_module.Agent.__new__(agent_module.Agent)
    monkeypatch.setattr(
        agent_module.provider_keys,
        "resolve_api_key",
        lambda provider: "saved-key" if provider == "anthropic" else None,
    )
    monkeypatch.setattr(agent_module, "AsyncAnthropic", FakeAsyncAnthropic)

    result = agent.rebuild_provider_client("anthropic")

    assert result["status"] == "success"
    assert calls == [{"api_key": "saved-key"}]
