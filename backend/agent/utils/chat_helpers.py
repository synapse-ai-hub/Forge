"""Chat route helpers shared by routers and background tasks."""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime
from typing import Any

_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(os.path.dirname(_current_dir)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.permissions import (
    get_agent_parameters,
    get_skill_permissions,
    get_tool_permissions,
)
from backend.agent.session_config import SessionChatConfig, default_chat_config
from backend.agent.utils.db import db_transaction
from backend.agent.utils.error_logger import log_error
from backend.agent.utils.queries import load_query

logger = logging.getLogger(__name__)


def read_chat_config(session_id: str, raw_config: str | None) -> SessionChatConfig:
    """Resolve the persisted or submitted chat configuration for a session.

    Args:
        session_id: The session identifier.
        raw_config: JSON configuration submitted for this chat turn, if any.

    Returns:
        A validated session configuration.

    Raises:
        ValueError: If stored or submitted configuration is invalid.
    """
    from backend.instances import session_manager

    metadata = session_manager.get_session_metadata(session_id)
    if raw_config:
        return SessionChatConfig.model_validate_json(raw_config)
    persisted = metadata.get("chat_config")
    if persisted is not None:
        return SessionChatConfig.model_validate(persisted)
    return SessionChatConfig.model_validate(default_chat_config())


def agent_config_data(result: dict[str, Any], label: str) -> dict[str, Any]:
    """Decode a permission resolver contract data as a dictionary.

    Args:
        result: Contract response from an agent permission resolver.
        label: Human-readable name of the resolved configuration.

    Returns:
        The decoded configuration dictionary.

    Raises:
        ValueError: If resolution failed or returned invalid JSON data.
    """
    if result.get("status") != "success":
        raise ValueError(str(result.get("message") or f"Could not resolve {label}."))
    value = result.get("data", "{}")
    try:
        decoded = json.loads(value) if isinstance(value, str) else value
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f"Invalid {label} configuration.") from exc
    if not isinstance(decoded, dict):
        raise ValueError(f"Invalid {label} configuration.")
    return decoded


def resolve_direct_agent_config(
    agent_name: str,
    resources: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Resolve YAML permissions or the session explicit direct-agent allowlist.

    Args:
        agent_name: Name of the selected agent.
        resources: Session resource selections.

    Returns:
        A tuple of tool permissions, skill permissions, and model parameters.

    Raises:
        ValueError: If the agent YAML configuration cannot be resolved.
    """
    parameters = agent_config_data(get_agent_parameters(agent_name), "agent parameters")
    selected = any(resources.get(key) for key in ("agentes", "tools", "skills", "rag"))
    if not selected:
        tool_permissions = agent_config_data(
            get_tool_permissions(agent_name), "agent tool permissions"
        )
        skill_permissions = agent_config_data(
            get_skill_permissions(agent_name), "agent skill permissions"
        )
        return tool_permissions, skill_permissions, parameters

    tool_permissions: dict[str, Any] = {
        name: "allow"
        for name in resources.get("tools", [])
        if isinstance(name, str) and name not in ("task", "rag")
    }
    agentes_list = [
        name for name in resources.get("agentes", [])
        if isinstance(name, str) and name != agent_name
    ]
    if agentes_list:
        tool_permissions["task"] = {
            name: "allow" for name in agentes_list
        }
    if resources.get("rag"):
        tool_permissions["rag"] = {
            name: "allow" for name in resources["rag"] if isinstance(name, str)
        }
    if resources.get("skills"):
        tool_permissions["skill"] = "allow"
    skill_permissions = {
        name: "allow" for name in resources.get("skills", []) if isinstance(name, str)
    }
    return tool_permissions, skill_permissions, parameters


def save_attachments(
    session_id: str,
    turn_number: int,
    files_data: list[tuple[str, bytes, str, str | None, str | None]],
) -> None:
    """Save file attachments to the database.

    Always persists both the binary content and a transcription. For
    text-like files (PDF, TXT, MD, DOCX) the transcription is the
    extracted text. For media it is the OCR, description or audio
    transcript, falling back to the extracted placeholder.

    Args:
        session_id: The session identifier.
        turn_number: The turn number for this conversation turn.
        files_data: List of (filename, binary_content, extracted_text,
            transcription, MIME type) tuples.

    Raises:
        Exception: If the attachment data cannot be saved.
    """
    if not files_data:
        return
    try:
        with db_transaction() as conn:
            now = datetime.now().isoformat()
            for (
                filename,
                binary_content,
                extracted_text,
                transcription,
                mime_type,
            ) in files_data:
                effective_transcription = transcription or extracted_text or None
                conn.execute(
                    load_query("attachments/insert_with_transcription.sql"),
                    (
                        session_id,
                        turn_number,
                        filename,
                        len(binary_content),
                        binary_content,
                        effective_transcription,
                        mime_type,
                        now,
                    ),
                )
    except Exception as exc:
        log_error(str(exc), source="backend/agent/utils/chat_helpers.py:save_attachments")
        logger.exception("Failed to save attachments.")
        raise


def get_last_assistant_text(session_id: str, turn_number: int) -> str:
    """Return the content of the last assistant message of the given turn.

    Reads from the DB (single source of truth) so the Telegram reply matches
    exactly what was persisted, avoiding intermediate tool-calling content
    that the raw SSE chunk events would include.

    Args:
        session_id: The session identifier.
        turn_number: The turn number to look for.

    Returns:
        The last assistant message content of that turn, or "" if none.
    """
    try:
        from backend.instances import session_manager

        msg = session_manager.get_last_assistant_message(session_id, turn_number)
        if msg:
            return (msg.get("content") or "").strip()
    except Exception as exc:
        log_error(str(exc), source="backend/agent/utils/chat_helpers.py:get_last_assistant_text")
        logger.warning("Failed to load last assistant message: %s", exc)

    return ""
