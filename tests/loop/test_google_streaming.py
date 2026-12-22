"""Tests for the Google streaming adapter thought parts."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from backend.agent.llm import streaming as streaming_module
from backend.agent.llm.completion import CompletionMixin
from backend.agent.llm.gemini import GeminiMixin
from backend.agent.llm.streaming import StreamingMixin
from backend.agent.llm.tool_calls import ToolCallsMixin


class GoogleTestAgent(ToolCallsMixin, GeminiMixin, CompletionMixin, StreamingMixin):
    """Provide the shared mixins with a stub Google client."""

    provider = "google"
    google_client: Any = None

    def clean(self, text: str) -> str:
        """Return cleaned output for the completion mixin.

        Args:
            text: Raw model output.

        Returns:
            The stripped text.
        """
        return text.strip()

    def _record_spend(self, *_args: Any) -> None:
        """Ignore spend recording in adapter tests.

        Args:
            *_args: Spend arguments accepted and discarded.
        """
        _ = _args
        pass


def test_google_thought_parts_emit_reasoning_events(monkeypatch: Any) -> None:
    """Google thought parts become reasoning events, not content chunks.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    captured: dict[str, Any] = {}

    def fake_part(text: str, thought: bool | None = None) -> SimpleNamespace:
        """Build a fake Gemini part.

        Args:
            text: Part text.
            thought: Thought flag; omitted from the namespace when None.

        Returns:
            The fake part.
        """
        part: dict[str, Any] = {
            "text": text,
            "function_call": None,
            "inline_data": None,
        }
        if thought is not None:
            part["thought"] = thought
        return SimpleNamespace(**part)

    usage = SimpleNamespace(
        prompt_token_count=10,
        candidates_token_count=5,
        thoughts_token_count=7,
        total_token_count=22,
    )
    chunks = [
        SimpleNamespace(
            usage_metadata=usage,
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[fake_part("thinking text", thought=True)]
                    ),
                    finish_reason=None,
                )
            ],
        ),
        SimpleNamespace(
            usage_metadata=usage,
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(parts=[fake_part("answer")]),
                    finish_reason="STOP",
                )
            ],
        ),
    ]

    async def generate_content_stream(**kwargs: Any) -> Any:
        """Capture the request config and yield the fake chunks.

        Args:
            **kwargs: Request arguments captured for assertions.

        Returns:
            An async iterator over the fake chunks.
        """
        captured.update(kwargs)

        async def stream() -> Any:
            """Yield each fake chunk asynchronously."""
            for chunk in chunks:
                yield chunk

        return stream()

    agent = GoogleTestAgent()
    agent.google_client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content_stream=generate_content_stream)
        )
    )
    monkeypatch.setattr(
        streaming_module,
        "_resolve_api_type",
        lambda provider: ("google", provider),
    )
    monkeypatch.setattr(
        streaming_module,
        "translate_reasoning",
        lambda **_kwargs: {"thinking_config": {"include_thoughts": True}},
    )

    async def collect() -> list[dict[str, Any]]:
        """Collect all normalized events emitted by the streaming mixin.

        Returns:
            The emitted events in order.
        """
        return [
            event
            async for event in agent.llm_streaming(
                model="gemma-4-31b-it",
                provider="google",
                messages=[{"role": "user", "content": "Check the weather."}],
                max_tokens=128,
            )
        ]

    events = asyncio.run(collect())

    assert [event["type"] for event in events] == ["reasoning", "chunk", "usage"]
    assert events[0]["content"] == "thinking text"
    assert events[1]["content"] == "answer"
    assert events[2]["content"]["prompt_tokens"] == 10
    # Thinking tokens are billed as output: 5 candidates + 7 thoughts.
    assert events[2]["content"]["completion_tokens"] == 12
    assert events[2]["content"]["time_to_first_token"] is not None
    assert captured["config"].thinking_config.include_thoughts is True
