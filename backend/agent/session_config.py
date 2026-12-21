"""Typed chat configuration stored in session metadata."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from backend.agent.permissions import ALWAYS_AVAILABLE_TOOLS


class SessionResources(BaseModel):
    """Resource allowlists selected for one chat session."""

    agentes: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    rag: list[str] = Field(default_factory=list)
    mcp: list[str] = Field(default_factory=list)
    templates: list[str] = Field(default_factory=list)

    @field_validator("tools")
    @classmethod
    def exclude_always_available_tools(cls, tools: list[str]) -> list[str]:
        """Remove system memory tools from selectable session resources.

        Args:
            tools: Tool names submitted as session resources.

        Returns:
            Tool names that can be explicitly selected in the session.
        """
        return [tool for tool in tools if tool not in ALWAYS_AVAILABLE_TOOLS]


class SessionTarget(BaseModel):
    """Target agent for chat turns in one session."""

    type: Literal["router", "agent"] = "router"
    name: str | None = None


class SessionModelParameters(BaseModel):
    """Advanced model settings selected for one chat session."""

    temperature: float | None = None
    top_p: float | None = None
    reasoning: str | None = None
    budget_tokens: int | None = None
    max_tokens: int | None = None
    response_format: str | None = None
    output: str | None = None
    voice: str | None = None
    voice_speed: float | None = None
    voice_instructions: str | None = None
    voice_format: str | None = None


class SessionModel(BaseModel):
    """Provider, model, and advanced settings selected for one session."""

    provider: str = "google"
    model: str = "gemini-3.5-flash-lite"
    parameters: SessionModelParameters = Field(default_factory=SessionModelParameters)


class SessionContextWindow(BaseModel):
    """Conversation history limit and summary settings for one session."""

    max_turns: int = -1
    summary_mode: Literal["auto", "manual"] = "manual"
    summary_percent: int = 70

    @field_validator("max_turns")
    @classmethod
    def validate_max_turns(cls, max_turns: int) -> int:
        """Validate the number of conversation turns to include.

        Args:
            max_turns: Turn limit, where ``-1`` includes all history.

        Returns:
            The validated turn limit.

        Raises:
            ValueError: If the value is zero or less than ``-1``.
        """
        if max_turns == 0 or max_turns < -1:
            raise ValueError("max_turns must be -1 (all turns) or a positive integer.")
        return max_turns

    @field_validator("summary_mode", mode="before")
    @classmethod
    def validate_summary_mode(cls, summary_mode: Any) -> str:
        """Fall back to manual for any unknown summary mode.

        Args:
            summary_mode: Raw mode value from persisted config.

        Returns:
            ``"auto"`` or ``"manual"`` (default for anything else).
        """
        return summary_mode if summary_mode in ("auto", "manual") else "manual"

    @field_validator("summary_percent", mode="before")
    @classmethod
    def validate_summary_percent(cls, summary_percent: Any) -> Any:
        """Clamp the automatic summary threshold to the 30-70 range.

        Args:
            summary_percent: Raw percent value from persisted config.

        Returns:
            The percent clamped to 30-70, or 70 for boolean input.
            Non-integer raw values pass through to the core validation.
        """
        if isinstance(summary_percent, bool):
            return 70
        if isinstance(summary_percent, int):
            return max(30, min(70, summary_percent))
        return summary_percent


class SessionChatConfig(BaseModel):
    """Complete chat configuration persisted under a session."""

    version: Literal[1] = 1
    target: SessionTarget = Field(default_factory=SessionTarget)
    model: SessionModel = Field(default_factory=SessionModel)
    resources: SessionResources = Field(default_factory=SessionResources)
    agent_resources: dict[str, SessionResources] = Field(default_factory=dict)
    context_window: SessionContextWindow = Field(default_factory=SessionContextWindow)
    max_iterations: int = 30

    @field_validator("max_iterations", mode="before")
    @classmethod
    def clamp_max_iterations(cls, value: Any) -> Any:
        """Clamp out-of-range iteration limits from persisted configs.

        Sessions stored under a previous higher cap must still load: values
        above 100 clamp to 100 and values below 1 fall back to the default
        30. Non-integer raw values pass through to the core validation.

        Args:
            value: Raw max_iterations value from persisted config or payload.

        Returns:
            The clamped value, or the raw value unchanged.
        """
        if isinstance(value, bool):
            raise ValueError("max_iterations must be an integer between 1 and 100.")
        if isinstance(value, int):
            if value > 100:
                return 100
            if value < 1:
                return 30
        return value

    @field_validator("max_iterations")
    @classmethod
    def validate_max_iterations(cls, value: int) -> int:
        """Validate the session loop iteration limit.

        Args:
            value: Maximum loop iterations for the whole session.

        Returns:
            The validated limit.

        Raises:
            ValueError: If the value is not between 1 and 100.
        """
        if not 1 <= value <= 100:
            raise ValueError("max_iterations must be between 1 and 100.")
        return value


def default_chat_config() -> dict[str, Any]:
    """Return a fresh default configuration for a new chat session.

    Returns:
        A JSON-compatible configuration with the default Google model,
        Router target, no selected resources, and all conversation history.
    """
    return SessionChatConfig().model_dump(mode="json")
