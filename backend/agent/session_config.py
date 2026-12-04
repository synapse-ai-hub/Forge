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


class SessionChatConfig(BaseModel):
    """Complete chat configuration persisted under a session."""

    version: Literal[1] = 1
    target: SessionTarget = Field(default_factory=SessionTarget)
    model: SessionModel = Field(default_factory=SessionModel)
    resources: SessionResources = Field(default_factory=SessionResources)


def default_chat_config() -> dict[str, Any]:
    """Return a fresh default configuration for a new chat session.

    Returns:
        A JSON-compatible configuration with the default Google model,
        Router target, and no selected resources.
    """
    return SessionChatConfig().model_dump(mode="json")
