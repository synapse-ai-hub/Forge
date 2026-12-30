"""Helper functions for the agent loop.

Extracted from ``loop.py`` so the loop module stays focused on the
iteration logic. Each helper is a plain module-level function that
receives its dependencies as arguments (no hidden shared state).
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
import sqlite3
import sys
import time
from datetime import datetime
from typing import Any, Iterable

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.agent.agent import Agent
    from backend.agent.session import SessionManager

# ---------------------------------------------------------------------------
# Ensure the project root is in sys.path so absolute imports (backend.*)
# resolve correctly regardless of how the file is invoked.
# loop_helpers.py is at backend/agent/utils/ -> need 3 dirname() calls to reach root.
# ---------------------------------------------------------------------------
_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(os.path.dirname(_current_dir)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.permissions import (
    get_agent_prompt,
    get_tool_permissions,
    is_tool_allowed,
    list_agents,
)
from backend.agent.utils.error_logger import log_error
from backend.agent.utils.db import db_transaction, get_connection
from backend.agent.utils.mcp_helper import is_internal_mcp_tool
from backend.agent.utils.queries import load_query
from backend.agent.utils.skill_loader import format_skills_section
from backend.agent.utils.template_loader import format_templates_section
from backend.agent.utils.contract import make_error_response, make_success_response, zero_usage
from backend.instances import agent
from backend.agent.utils.config_dir import get_agents_dir, get_config_dir

logger = logging.getLogger(__name__)

_tool_call_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "synapse_tool_call_ctx", default=None
)
"""Per-tool-call snapshot for parallel execution.

Each asyncio task running a tool call sets its own snapshot (parent
session id, depth, tool permissions, resolved sub-agent config and
dedicated sub-agent event queue) before invoking ``execute_tool``.
``execute_tool`` and the ``task`` tool prefer the snapshot over the
shared ``Tools`` attributes, so parallel calls (tools and sub-agents
alike) can never overwrite each other's context. Callers outside the
agent loop simply leave it unset and the legacy shared attributes
are used, exactly as before.
"""

def _mandatory_block(tools: Iterable[str]) -> str:
    """Load the MANDATORY rules block from ``prompts/mandatory.jinja``.

    Args:
        tools: Names of the tools enabled for the agent.

    Returns:
        The block content, or ``""`` if the prompt file is missing.
    """
    try:
        return agent.prompt("mandatory", tools=tools)
    except FileNotFoundError:
        logger.warning("Prompt mandatory.jinja no encontrado; no se inyecta MANDATORY.")
        return ""


def _security_block(tools: Iterable[str], decision: bool = False) -> str:
    """Load the security rules from ``prompts/seguridad.jinja``.

    Args:
        tools: Names of the tools enabled for the agent.
        decision: True when the decision model is enabled; the rules go to
            it (see ``is_message_blocked``) instead of the prompt, so the
            block is left out.

    Returns:
        The rendered rules, or ``""`` if the prompt file is missing.
    """
    if decision:
        return ""
    try:
        return agent.prompt("seguridad", tools=tools, decision=False).strip()
    except FileNotFoundError:
        logger.warning("Prompt seguridad.jinja no encontrado; no se inyecta Seguridad.")
        return ""


def _all_tool_names() -> list[str]:
    """List every tool of the registry (what an unrestricted agent gets).

    Internal tools (context7docs_*) are excluded: they are only granted
    explicitly to the tool-creator turn, never via wildcard.

    Returns:
        The tool names.
    """
    return [
        t["function"]["name"]
        for t in agent.tools.tools_registry({"*": "allow"})
        if not is_internal_mcp_tool(t["function"]["name"])
    ]


def _agent_tool_names(agent_name: str) -> list[str]:
    """List the tools a sub-agent gets (same filter as the agent loop).

    Args:
        agent_name: Name of the sub-agent.

    Returns:
        The tool names.
    """
    try:
        result = get_tool_permissions(agent_name)
        perms = json.loads(result["data"]) if result.get("status") == "success" else {}
        return [t["function"]["name"] for t in agent.tools.tools_registry(perms)]
    except Exception as exc:
        log_error(str(exc), source="loop_helpers.py:_agent_tool_names")
        return []


def load_context_text() -> str:
    """Load all context files from SQLite and return their content joined.

    Reads every row from the ``context_files`` table and joins the file name
    and extracted text with a visible separator.  Returns an empty string if
    no context files exist or the table cannot be read.

    Returns:
        A formatted string ready to be appended to the system prompt.
    """
    try:
        with get_connection() as conn:
            rows = conn.execute(
                load_query("context_files/list_all.sql"),
            ).fetchall()
        if not rows:
            return ""
        parts: list[str] = []
        for row in rows:
            parts.append(f"--- {row['filename']} ---\n{row['content']}")
        return "==================================\n".join(parts)
    except Exception as exc:
        logger.warning("No se pudieron cargar archivos de contexto: %s", exc)
        return ""


def router_agents(tools: Iterable[str], task_perms: dict | None = None) -> list[dict[str, str]]:
    """List the agents the router can delegate to.

    Args:
        tools: Names of the tools enabled for the router; without ``task`` there are no agents.
        task_perms: Nested ``task`` permission; when given, only the agents it allows are listed.

    Returns:
        One dict per agent with ``name`` and ``description`` (the ``agentes`` of ``system_prompt.jinja``).
    """
    if "task" not in tools:
        return []
    agents_result = list_agents()
    agents = (
        json.loads(agents_result["data"])
        if agents_result.get("status") == "success"
        else []
    )
    if isinstance(task_perms, dict) and task_perms:
        from backend.agent.permissions import wildcard_match

        agents = [
            a for a in agents
            if any(
                action == "allow" and wildcard_match(key, a["name"])
                for key, action in task_perms.items()
            )
        ]
    return agents


def _read_agent_md() -> str:
    """Read the shared ``AGENT.md`` behavior file.

    Returns:
        The file content, or ``""`` when it does not exist or cannot be read.
    """
    agent_md_path = get_agents_dir() / "AGENT.md"
    if not agent_md_path.is_file():
        return ""
    try:
        with open(agent_md_path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("Error al leer AGENT.md: %s; no se inyecta Behavior.", exc)
        log_error(str(exc), source="loop_helpers.py:_read_agent_md")
        return ""


def get_temp_dir() -> str:
    """Create the shared temporary directory and return its path.

    Returns:
        The absolute path of the ``temp`` directory inside the config dir.
    """
    temp_dir = get_config_dir() / "temp"
    try:
        temp_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("No se pudo crear el directorio temporal %s: %s", temp_dir, exc)
        log_error(str(exc), source="loop_helpers.py:get_temp_dir")
    return str(temp_dir)


def build_subagent_sections(
    tool_permissions: dict | None = None,
    skill_permissions: dict | None = None,
    template_permissions: dict | None = None,
) -> tuple[str, str, str]:
    """Resolve the skills, templates and delegable-agents sections for a sub-agent.

    Shared by ``agent_loop.run()`` and the ``task`` tool so a delegated
    sub-agent always receives the same sections no matter the entry point.

    Args:
        tool_permissions: Effective tool permissions of the sub-agent.
        skill_permissions: Skill permissions of the sub-agent.
        template_permissions: Template permissions of the sub-agent.

    Returns:
        Tuple ``(skills_section, agents_section, templates_section)``; each is ``""`` when empty.
    """
    skills_section = format_skills_section(
        skill_permissions=skill_permissions,
        tool_permissions=tool_permissions,
    )
    templates_section = format_templates_section(template_permissions=template_permissions)
    # Only the agents its ``task`` permission allows (none without it).
    task_perms = (tool_permissions or {}).get("task", {})
    agents_section = agent.prompt(
        "agentes_disponibles",
        agentes=router_agents(("task",) if task_perms else (), task_perms),
    )
    return skills_section, agents_section, templates_section


def build_system_prompt(
    agent_name: str | None = None,
    tools: Iterable[str] | None = None,
    task_perms: dict | None = None,
    skills_section: str = "",
    agents_section: str = "",
    templates_section: str = "",
    temp_dir: str = "",
    user_memory: str = "",
    context: str = "",
    mandatory_references: str = "",
) -> str:
    """Build the system prompt for an agent.

    The assembly lives in Jinja: ``system_prompt.jinja`` for the router
    (its own body plus every optional section) and ``subagent_prompt.jinja``
    for sub-agents (their markdown as ``base`` plus the same sections).
    This function only resolves each piece of content and passes it as a
    template variable; no string surgery here.

    - If *agent_name* is ``None`` (router): ``system_prompt.jinja`` is always the
      base prompt. If ``AGENT.md`` exists in the agents config directory, it is
      injected as a ``## Behavior`` section before ``## MANDATORY:``.
      In both cases, append the current date and the list of available
      agents (from the agents folder). No placeholders, no ``.format()``.
    - If *agent_name* is provided (sub-agent): resolve the system prompt
      from the agent's markdown via ``get_agent_prompt``.

    Args:
        agent_name: Optional sub-agent name. ``None`` means the router.
        tools: Names of the tools enabled for the agent. The prompt only
            includes the sections of the tools it can use. ``None`` means
            all tools for the router and the agent's own tools for a
            sub-agent.
        task_perms: Router only. Nested ``task`` permission; when given,
            the ``## Agentes`` section lists only the agents it allows.
            The section is left out when the router has no ``task`` tool.
        skills_section: Pre-rendered skills catalog (``## Skills``
            body without the header). Empty means the section is left out.
        agents_section: Sub-agents only. Pre-rendered agents block
            (``agentes_disponibles.jinja`` output, header included). Empty
            means the section is left out.
        temp_dir: Temporary directory path. Empty means the section is left out.
        user_memory: User preferences text. Empty means the section is left out.
        context: Context-files text (``contexto.jinja``). Router and
            sub-agents alike (pass ``""`` when empty). Empty means the
            section is left out.
        mandatory_references: Pre-rendered list of every citation source
            already retrieved this turn (``citas_obligatorias.jinja``
            body). Non-empty makes citations mandatory in the prompt.
            Empty (the default) leaves the section out.

    Returns:
        The system prompt string.
    """

    # Date
    fecha = datetime.now().strftime("%d/%m/%Y %H:%M")

    # Email accounts (alias + email, no secrets): injected after the user
    # preferences section. Empty means the section is left out.
    try:
        from backend.agent.utils.email_accounts import load_email_accounts_text

        email_accounts = load_email_accounts_text()
    except Exception:
        email_accounts = ""


    if agent_name is not None:
        result = get_agent_prompt(agent_name)
        if result.get("status") == "success":
            base = result.get("data", "") or ""
            if tools is None:
                tools = _agent_tool_names(agent_name)
            return agent.prompt(
                "subagent_prompt",
                base=base,
                # AGENT.md (comportamiento general) se inyecta antes de MANDATORY.
                behavior=_read_agent_md(),
                # Instrucciones y documentos globales: router y subagentes.
                context=context or "",
                mandatory=_mandatory_block(tools),
                seguridad=_security_block(tools),
                fecha=fecha,
                skills_section=skills_section,
                agents_section=agents_section,
                templates_section=templates_section,
                temp_dir=temp_dir,
                user_memory=user_memory,
                tools=tools,
                email_accounts=email_accounts,
                citas_obligatorias=mandatory_references,
            )
        logger.warning(
            "Agent '%s' no encontrado; usando system prompt del router.", agent_name
        )

    # Router: system_prompt.jinja es SIEMPRE la base; AGENT.md se inyecta como ## Behavior.
    if tools is None:
        tools = _all_tool_names()

    # Fase 6: el router decide cuándo paralelizar. Llamadas independientes
    # en el mismo bloque corren en paralelo con gather y barrera.
    try:
        paralelizacion = agent.prompt("paralelizacion") if tools else ""
    except FileNotFoundError:
        logger.warning("Prompt paralelizacion.md no encontrado; no se inyecta Paralelización.")
        paralelizacion = ""

    return agent.prompt(
        "system_prompt",
        tools=tools,
        # The agents section is part of the template (system_prompt.jinja).
        agentes=router_agents(tools, task_perms),
        paralelizacion=paralelizacion,
        # AGENT.md (comportamiento general) se inyecta antes de MANDATORY.
        behavior=_read_agent_md(),
        # Instrucciones y documentos globales (context files).
        context=context or "",
        mandatory=_mandatory_block(tools),
        # Reglas de seguridad al final (después de lo que viene del usuario/admin).
        # Con el modelo de decisión habilitado las reglas van a él, no al prompt.
        seguridad=_security_block(tools, decision=agent.decision_ready),
        fecha=fecha,
        skills_section=skills_section,
        templates_section=templates_section,
        temp_dir=temp_dir,
        user_memory=user_memory,
        email_accounts=email_accounts,
        citas_obligatorias=mandatory_references,
    )


def build_user_message(
    user_message: str,
    file_contents: list[tuple[str, str]] | None = None,
    frontier: str = "",
) -> str:
    """Render the current user content via ``user_prompt.jinja``.

    Variable per-turn data (attachments, pending frontier) travels in
    the user message, never in the system prompt. The system prompt
    keeps only stable instructions (context files, behavior, memory).
    History keeps traveling as the messages array with its roles
    (see ``build_initial_messages``).

    Args:
        user_message: Raw current message (router text or delegation prompt).
        file_contents: Optional list of ``(filename, text)`` attachments,
            rendered as the ``<inicio_adjuntos>`` block.
        frontier: Pending-work resume text (``build_resume_message`` output).
            Empty means the section is left out.

    Returns:
        The rendered user content. Never raises: on any failure it falls
        back to the plain message plus attachments.
    """
    attachments_section = ""
    if file_contents:
        try:
            parts = [f"**Archivo: {fn}**\n{text}" for fn, text in file_contents]
            attachments_section = "\n".join(parts)
        except Exception as exc:
            logger.warning("Error building attachments section: %s", exc)
            log_error(str(exc), source="loop_helpers.py:build_user_message")
    try:
        return agent.prompt(
            "user_prompt",
            user_message=user_message,
            attachments_section=attachments_section,
            frontier=frontier or "",
        )
    except Exception as exc:
        logger.warning(
            "Prompt user_prompt.jinja no encontrado o roto; usando mensaje plano."
        )
        log_error(str(exc), source="loop_helpers.py:build_user_message")
        if attachments_section:
            return f"{user_message}\n\n<inicio_adjuntos>\n{attachments_section}\n<fin_adjuntos>"
        return user_message


_MEDIA_DATA_URL_RE = re.compile(
    r'data:(?P<mime>audio/[^;"\s]+|image/[^;"\s]+|video/[^;"\s]+);base64,[A-Za-z0-9+/=]+'
)
"""Matches inline base64 media payloads (audio/image/video data URLs)."""


def sanitize_media_content(content: Any) -> Any:
    """Replace inline base64 media with short placeholders.

    Assistant turns persist generated media as ``data:<mime>;base64,...``
    URLs. Sending those payloads back to the LLM on every turn inflates
    the context (multi-MB histories) and breaks providers with input
    size limits. This is the fallback for media that is not restored as a
    supported native input part by :func:`build_initial_messages`.

    Args:
        content: Message content that may embed base64 data URLs.
            Non-string input is returned unchanged.

    Returns:
        The content with each audio/image/video data URL replaced by
        ``[audio generado]``, ``[imagen generada]`` or ``[video generado]``.
        Non-string input is returned unchanged.
    """
    if not isinstance(content, str) or "data:" not in content:
        return content

    def _placeholder(match: re.Match[str]) -> str:
        mime = (match.group("mime") or "").lower()
        if mime.startswith("audio/"):
            return "[audio generado]"
        if mime.startswith("image/"):
            return "[imagen generada]"
        if mime.startswith("video/"):
            return "[video generado]"
        return "[media generada]"

    try:
        return _MEDIA_DATA_URL_RE.sub(_placeholder, content)
    except Exception:
        return content


def build_initial_messages(
    session_manager: SessionManager,
    session_id: str,
    system_prompt: str,
    user_message: str,
    max_turns: int = -1,
    provider: str | None = None,
    model: str | None = None,
) -> list[dict[str, Any]]:
    """Build the initial messages array.

    Structure::

        [{"role": "system", "content": ...},
         ...session history (filtered by max_turns)...,
         {"role": "user", "content": current_message}]

    Args:
        session_manager: The ``SessionManager`` instance.
        session_id: Session ID to load history.
        system_prompt: Built system prompt.
        user_message: Current user message.
        max_turns: Number of recent turns to load (``-1`` = all).
        provider: Provider for the current model.
        model: Current model identifier.

    Returns:
        Messages array ready for the API.

    Raises:
        ValueError: If an unsupported historical audio attachment has no
            transcription available for the current model.
    """
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
    ]


    # Session summary: when one exists, it replaces the loaded history up
    # to its turn and is always included. With max_turns configured, the
    # window keeps the summary plus the last (max_turns - 1) turns after it.
    summary_row = None
    try:
        from backend.agent.utils.summary_service import get_latest_summary

        summary_row = get_latest_summary(session_id)
    except Exception as e:
        logger.warning("Failed to load session summary, continuing without it: %s", e)
        summary_row = None

    summary_content = (
        str(summary_row.get("content") or "").strip() if summary_row else ""
    )
    if summary_row and summary_content:
        summary_turn = int(summary_row.get("turn_number") or 0)
        history = session_manager.load_messages(session_id, max_turns=-1)
        history = [
            m for m in history
            if int(m.get("turn_number") or 0) > summary_turn
        ]
        if max_turns and max_turns > 0:
            turns_sorted = sorted({int(m.get("turn_number") or 0) for m in history})
            keep_turns = (
                set(turns_sorted[-(max_turns - 1):]) if max_turns > 1 else set()
            )
            history = [
                m for m in history
                if int(m.get("turn_number") or 0) in keep_turns
            ]
        messages.append({
            "role": "system",
            "content": f"Resumen de la conversación anterior:\n{summary_content}",
        })
    else:
        # No summary (or an empty one): degrade to the full history.
        history = session_manager.load_messages(session_id, max_turns=max_turns)
    history_turn_numbers = {
        int(msg["turn_number"])
        for msg in history
        if msg.get("role") == "user" and msg.get("turn_number") is not None
    }
    load_audio_fn = getattr(session_manager, "load_audio_attachments", None)
    audio_attachments = (
        load_audio_fn(session_id, history_turn_numbers)
        if callable(load_audio_fn)
        else {}
    )
    load_image_fn = getattr(session_manager, "load_image_attachments", None)
    image_attachments = (
        load_image_fn(session_id, history_turn_numbers)
        if callable(load_image_fn)
        else {}
    )
    load_text_fn = getattr(session_manager, "load_text_attachments", None)
    if callable(load_text_fn):
        text_attachments = load_text_fn(session_id, history_turn_numbers)
    else:
        text_attachments = {}
    load_video_fn = getattr(session_manager, "load_video_attachments", None)
    video_attachments = (
        load_video_fn(session_id, history_turn_numbers)
        if callable(load_video_fn)
        else {}
    )
    from backend.agent.utils.media_inputs import (
        build_multimodal_user_content,
        decode_audio_data_url,
        is_pdf_upload,
        model_supports_audio_input,
        model_supports_image_input,
        model_supports_pdf_input,
        model_supports_video_input,
    )
    from backend.instances import agent as _agent_for_history

    for msg in history:
        role = msg.get("role", "")
        if role == "system":
            continue  # Use our system prompt, not the saved one
        if role == "title":
            continue  # Title-tracking row: never sent to the LLM
        if role == "decisor":
            continue  # Decision-tracking row: never sent to the LLM
        if role == "summary":
            continue  # Summary trace row: the summary content already went in as context

        entry: dict[str, Any] = {"role": role}

        content = msg.get("content")
        if role == "user":
            turn_number = msg.get("turn_number")
            content_text = content if isinstance(content, str) else ""
            turn_audio = (
                audio_attachments.get(int(turn_number), [])
                if turn_number is not None
                else []
            )
            turn_images = (
                image_attachments.get(int(turn_number), [])
                if turn_number is not None
                else []
            )
            turn_texts = (
                text_attachments.get(int(turn_number), [])
                if turn_number is not None
                else []
            )
            turn_videos = (
                video_attachments.get(int(turn_number), [])
                if turn_number is not None
                else []
            )
            raw_parts: list[str] = []
            native_audio: list[tuple[str, str, bytes]] = []
            for filename, audio_data, transcript, mime_type in turn_audio:
                if not audio_data:
                    raise ValueError(f"Stored audio attachment '{filename}' has no audio data.")

                supports_audio_format = model_supports_audio_input(
                    provider,
                    model,
                    mime_type,
                )
                if supports_audio_format and not model_supports_audio_input(
                    provider,
                    model,
                    mime_type,
                    len(audio_data),
                ):
                    raise ValueError(
                        f"Stored audio attachment '{filename}' exceeds the "
                        "selected provider's inline audio limit."
                    )
                if supports_audio_format:
                    native_audio.append((filename, mime_type, audio_data))
                    raw_parts.append(
                        f"**Archivo: {filename}**\n"
                        "[Audio adjunto; contenido de audio disponible para el modelo.]"
                    )
                elif transcript:
                    raw_parts.append(f"**Archivo: {filename}**\n{transcript}")
                else:
                    raise ValueError(
                        f"Stored audio attachment '{filename}' cannot be sent to "
                        "the selected model and has no saved transcription."
                    )

            native_images: list[tuple[str, str, bytes]] = []
            for filename, image_data, description, mime_type in turn_images:
                if not image_data:
                    raise ValueError(f"Stored image attachment '{filename}' has no image data.")
                supports_img = model_supports_image_input(provider, model)
                if supports_img:
                    native_images.append((filename, mime_type or "image/png", image_data))
                    raw_parts.append(
                        f"**Archivo: {filename}**\n"
                        "[Imagen adjunta; contenido visual disponible para el modelo.]"
                    )
                elif description:
                    raw_parts.append(f"**Archivo: {filename}**\n{description}")
                else:
                    raw_parts.append(f"**Archivo: {filename}**\n[Imagen adjunta: {filename}]")

            for filename, _binary, transcription, mime_type in turn_texts:
                text = (transcription or "").strip()
                if not text:
                    continue
                if is_pdf_upload(filename, mime_type):
                    if model_supports_pdf_input(provider, model):
                        raw_parts.append(f"**Archivo PDF: {filename}**\n{text}")
                    else:
                        raw_parts.append(f"**Archivo: {filename}**\n{text}")
                else:
                    raw_parts.append(f"**Archivo: {filename}**\n{text}")

            native_videos: list[tuple[str, str, bytes]] = []
            for filename, video_data, transcription, mime_type in turn_videos:
                if not video_data:
                    raise ValueError(f"Stored video attachment '{filename}' has no video data.")
                supports_vid = model_supports_video_input(provider, model)
                if supports_vid:
                    native_videos.append((filename, mime_type or "video/mp4", video_data))
                    raw_parts.append(
                        f"**Archivo: {filename}**\n"
                        "[Video adjunto; contenido audiovisual disponible para el modelo.]"
                    )
                elif transcription:
                    raw_parts.append(f"**Archivo: {filename}**\n{transcription}")
                else:
                    raw_parts.append(
                        f"**Archivo: {filename}**\n"
                        "[Video adjunto; contenido audiovisual disponible para el modelo.]"
                    )

            attachments_section = "\n".join(raw_parts)
            try:
                content = _agent_for_history.prompt(
                    "user_prompt",
                    user_message=content_text,
                    attachments_section=attachments_section,
                    frontier="",
                )
            except Exception:
                if attachments_section:
                    content = (
                        f"{content_text}\n\n<inicio_adjuntos>\n"
                        f"{attachments_section}\n<fin_adjuntos>"
                    ).strip()
                else:
                    content = content_text.strip()
            if native_audio or native_images or native_videos:
                content = build_multimodal_user_content(
                    str(content or ""),
                    images=native_images,
                    videos=native_videos,
                    audios=native_audio,
                )
        elif role == "assistant" and isinstance(content, str):
            provider_id = (provider or "").strip().lower()
            if provider_id == "google":
                from backend.agent.utils.media_content import extract_media_blocks

                assistant_blocks = extract_media_blocks(content)
                audio_parts: list[dict[str, Any]] = []
                text_parts = [
                    str(block.get("content") or "")
                    for block in assistant_blocks
                    if block.get("type") == "text"
                ]
                for media_block in assistant_blocks:
                    if media_block.get("type") != "audio":
                        continue
                    encoded = media_block.get("b64")
                    mime_type = str(media_block.get("mime") or "")
                    if not isinstance(encoded, str) or not encoded:
                        continue
                    try:
                        mime_type, audio_data = decode_audio_data_url(
                            f"data:{mime_type};base64,{encoded}"
                        )
                    except ValueError as exc:
                        log_error(
                            str(exc),
                            source="loop_helpers.py:build_initial_messages(assistant_audio)",
                        )
                        continue
                    if model_supports_audio_input(
                        provider,
                        model,
                        mime_type,
                        len(audio_data),
                    ):
                        audio_parts.append({
                            "type": "audio_url",
                            "audio_url": {
                                "url": (
                                    f"data:{mime_type};base64,{encoded}"
                                )
                            },
                        })
                if audio_parts:
                    assistant_text = "\n\n".join(
                        part for part in text_parts if part.strip()
                    ).strip()
                    content = (
                        [{"type": "text", "text": assistant_text}]
                        if assistant_text
                        else []
                    ) + audio_parts
        if content is not None:
            # Remove media accidentally persisted as text; supported audio
            # attachments are restored as provider-specific content parts.
            entry["content"] = (
                sanitize_media_content(content)
                if isinstance(content, str)
                else content
            )

        tool_calls = msg.get("tool_calls")
        if tool_calls:
            entry["tool_calls"] = tool_calls

        if role == "tool":
            tool_call_id = msg.get("tool_call_id")
            if tool_call_id:
                entry["tool_call_id"] = tool_call_id
            tool_name = msg.get("tool_name")
            if tool_name:
                entry["tool_name"] = tool_name

        messages.append(entry)

    messages.append({"role": "user", "content": user_message})

    return messages


async def execute_tool(agent: Agent, tc: dict[str, Any]) -> Any:
    """Execute a tool call by name, enforcing runtime permissions.

    Defense in depth: ``filter_tools`` decides which tools are *shown* to
    the LLM, but every *execution* is re-validated here against the
    effective permissions of the running agent (deny by default). A denied
    attempt returns a permission error as a contract response — the loop
    keeps running and the LLM can react to the error.

    Delegates to ``agent.tools._execute_tool`` which handles both native
    and external tools and returns the unified contract
    ``{status, message, data, usage}``.

    The full contract is returned so the frontend can read the authoritative
    ``status`` (``"success"`` / ``"error"``) and mark the tool accordingly.
    The LLM-facing payload (``data`` on success, ``{"error": message}`` on
    error) is extracted by the caller (loop.py) when building the tool
    message, so the model's view is unchanged.

    Args:
        agent: The ``Agent`` instance (provides ``tools``).
        tc: Normalized tool call with ``name`` and ``args``.

    Returns:
        The unified contract dict ``{status, message, data, usage}``.
    """
    tool_name = tc["name"]
    tool_args = tc.get("args", {})

    # --- Runtime permission check (deny by default) ---
    # A parallel-loop snapshot (ContextVar) takes precedence over the shared
    # Tools attribute, so concurrent calls cannot overwrite each other.
    snapshot = _tool_call_ctx.get()
    if snapshot is not None and "tool_permissions" in snapshot:
        effective_perms = snapshot["tool_permissions"]
    else:
        effective_perms = getattr(agent.tools, "_current_tool_permissions", None)
    if not is_tool_allowed(effective_perms, tool_name, tool_args):
        logger.warning(
            "Permission denied: tool '%s' is not explicitly allowed for the "
            "running agent.",
            tool_name,
        )
        log_error(
            f"Permission denied for tool '{tool_name}'.",
            source="loop_helpers.py:execute_tool(permission)",
        )
        return make_error_response(
            message=f"Permission denied for tool '{tool_name}'.",
            usage=zero_usage(),
        )

    try:
        result = await agent.tools._execute_tool(tool_name, **tool_args)
    except Exception as e:
        logger.exception("Tool '%s' failed", tool_name)
        log_error(str(e), source="loop_helpers.py:execute_tool")
        return make_error_response(
            message=f"Tool '{tool_name}' failed: {e}",
            usage=zero_usage(),
        )

    if isinstance(result, dict) and result.get("status") in ("success", "error"):
        if result.get("status") == "error":
            logger.error("Tool '%s' error: %s", tool_name, result.get("message", "Tool failed"))
        return result

    # Fallback: wrap a non-contract result as success with the raw value as data.
    return make_success_response(
        message=f"Tool '{tool_name}' executed.",
        data=result,
        usage=zero_usage(),
    )


_RATE_LIMIT_PATTERNS = (
    "rate limit",
    "too many requests",
    "request too large",
    "tokens per min",
    "tpm",
)
"""Case-insensitive substrings that identify a rate-limit / quota error."""

_RATE_LIMIT_CODES = ("429", "413")
"""HTTP status codes (word-boundary matched) that identify a rate-limit error."""

_TRANSIENT_PATTERNS = (
    "connection",
    "timed out",
    "timeout",
    "overloaded",
    "temporarily unavailable",
)
"""Case-insensitive substrings that identify a transient (retryable) error."""

_TRANSIENT_CODES = ("500", "502", "503", "504")
"""HTTP status codes (word-boundary matched) that identify a transient error."""


def classify_llm_error(exc: Exception) -> str:
    """Classify an LLM streaming exception into a retry category.

    Providers wrap HTTP errors differently (OpenRouter/Ollama), so the
    classification is tolerant: it inspects ``str(exc)`` looking for known
    rate-limit and transient-failure markers. Numeric status codes are
    matched with word boundaries so they never match inside other numbers.

    Args:
        exc: The exception raised while consuming the LLM stream.

    Returns:
        One of ``"rate_limit"`` (429/413, quota or tokens-per-minute errors),
        ``"transient"`` (timeouts, connection errors, 5xx, overloaded) or
        ``"fatal"`` (anything else: auth, bad request, etc.).
    """
    message = str(exc).lower()

    if any(pattern in message for pattern in _RATE_LIMIT_PATTERNS):
        return "rate_limit"
    if any(re.search(rf"\b{code}\b", message) for code in _RATE_LIMIT_CODES):
        return "rate_limit"

    if any(pattern in message for pattern in _TRANSIENT_PATTERNS):
        return "transient"
    if any(re.search(rf"\b{code}\b", message) for code in _TRANSIENT_CODES):
        return "transient"

    return "fatal"


def _delete_turn_rows(
    session_manager: SessionManager,
    session_id: str,
    turn_number: int,
    tables: tuple[str, ...],
) -> None:
    """Delete one turn's rows from the given tables (best effort).

    Args:
        session_manager: Session manager owning the session DB.
        session_id: Session the turn belongs to.
        turn_number: Turn whose rows are removed.
        tables: Tables to delete from (each must have session/turn columns).
    """
    conn = None
    try:
        conn = session_manager._get_connection()
        with session_manager._lock:
            for table in tables:
                conn.execute(
                    f"DELETE FROM {table} WHERE session_id = ? AND turn_number = ?",
                    (session_id, turn_number),
                )
            conn.commit()
    except Exception as exc:
        logger.warning(
            "No se pudieron borrar filas del turno %s en %s: %s",
            turn_number, tables, exc,
        )
        log_error(str(exc), source="loop_helpers.py:_delete_turn_rows")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def rollback_cancelled_turn(
    session_manager: SessionManager,
    session_id: str,
    turn_number: int,
) -> None:
    """Delete every persisted row of a user-cancelled turn.

    A cancelled turn must leave no trace: the user message, the partial
    assistant/tool rows, attachments, frontier rows and Chroma documents
    of the turn are removed (via ``SessionManager.delete_turn``) so a
    reload never shows it. The cancelled turn is the last one, so the
    renumbering inside ``delete_turn`` is a no-op. Spend rows are
    aggregated billing records and stay untouched.

    ``delete_turn`` requires the user row; a cancel during pre-flight
    (before it was saved) still leaves attachments/decisor/frontier
    rows behind, so those are removed directly on that path. Summary
    rows stored under the cancelled turn number are removed too (a
    pre-flight summary saved under the previous turn contains no
    cancelled content and stays), and a title generated from a
    cancelled first message is cleared.

    Args:
        session_manager: Session manager owning the session DB.
        session_id: Session the cancelled turn belongs to.
        turn_number: Turn to remove.
    """
    try:
        result = session_manager.delete_turn(session_id, turn_number)
        if isinstance(result, dict) and result.get("status") == "error":
            logger.warning(
                "delete_turn no borró el turno %s (%s); limpieza directa.",
                turn_number, result.get("message"),
            )
            _delete_turn_rows(
                session_manager, session_id, turn_number,
                (
                    "messages", "message_feedback", "attachments",
                    "error_log", "turn_latency", "step_frontier",
                ),
            )
        _delete_turn_rows(
            session_manager, session_id, turn_number, ("session_summaries",)
        )
        if turn_number == 1:
            conn = None
            try:
                conn = session_manager._get_connection()
                with session_manager._lock:
                    conn.execute(
                        "UPDATE sessions SET title = NULL WHERE session_id = ?",
                        (session_id,),
                    )
                    conn.commit()
            except Exception as exc:
                logger.warning("No se pudo revertir el título de la sesión: %s", exc)
                log_error(str(exc), source="loop_helpers.py:rollback_cancelled_turn(title)")
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
    except Exception as exc:
        logger.warning("No se pudo revertir el turno cancelado: %s", exc)
        log_error(str(exc), source="loop_helpers.py:rollback_cancelled_turn")


def rollback_failed_turn(
    session_manager: SessionManager,
    session_id: str,
    turn_number: int,
) -> None:
    """Surgically clean a failed turn: keep completed steps, drop the rest.

    A step is complete when its assistant row's ``tool_calls`` are all
    answered by persisted ``tool`` rows of the same step. Completed
    steps stay — their external side effects already happened, and the
    transcript is the only record of them for later turns. Only
    incomplete steps are deleted (assistant row, its tool rows and its
    frontier rows): a dangling tool call in the history would poison
    the next turn's request. Title-tracking rows are not steps and are
    removed as before. The partial text of the failed attempt was
    never persisted, and spend/error_log rows stay untouched, so the
    only new row afterwards is the user-friendly assistant message
    saved by the caller, closing the turn after the kept steps.

    Args:
        session_manager: Session manager owning the session DB.
        session_id: Session the failed turn belongs to.
        turn_number: Turn to clean.
    """
    conn = None
    try:
        conn = session_manager._get_connection()
        with session_manager._lock:
            # Title-tracking rows carry no step semantics; drop them.
            conn.execute(
                "DELETE FROM messages WHERE session_id = ? AND turn_number = ? AND role = 'title'",
                (session_id, turn_number),
            )
            call_rows = conn.execute(
                "SELECT step, tool_calls FROM messages "
                "WHERE session_id = ? AND turn_number = ? "
                "AND role = 'assistant' AND tool_calls IS NOT NULL "
                "AND tool_calls NOT IN ('', '[]')",
                (session_id, turn_number),
            ).fetchall()
            incomplete_steps: list[Any] = []
            for row in call_rows:
                step = row[0]
                raw_calls = row[1]
                try:
                    calls = (
                        json.loads(raw_calls)
                        if isinstance(raw_calls, str)
                        else raw_calls
                    )
                except (json.JSONDecodeError, TypeError):
                    calls = None
                if not isinstance(calls, list) or not calls:
                    continue
                call_ids = {
                    str(c.get("id") or c.get("tool_call_id"))
                    for c in calls
                    if isinstance(c, dict) and (c.get("id") or c.get("tool_call_id"))
                }
                tool_rows = conn.execute(
                    "SELECT tool_call_id FROM messages "
                    "WHERE session_id = ? AND turn_number = ? AND step = ? "
                    "AND role = 'tool'",
                    (session_id, turn_number, step),
                ).fetchall()
                answered_ids = {
                    str(r[0]) for r in tool_rows if r[0]
                }
                if len(tool_rows) < len(calls) or not call_ids.issubset(answered_ids):
                    incomplete_steps.append(step)
            for step in incomplete_steps:
                conn.execute(
                    "DELETE FROM messages WHERE session_id = ? "
                    "AND turn_number = ? AND step = ? AND role <> 'user'",
                    (session_id, turn_number, step),
                )
                conn.execute(
                    "DELETE FROM step_frontier WHERE session_id = ? "
                    "AND turn_number = ? AND step = ?",
                    (session_id, turn_number, step),
                )
            conn.commit()
    except Exception as exc:
        logger.warning("No se pudo limpiar el turno fallido %s: %s", turn_number, exc)
        log_error(str(exc), source="loop_helpers.py:rollback_failed_turn")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    _delete_turn_rows(
        session_manager, session_id, turn_number,
        ("message_feedback",),
    )


CANCELLED_SUFFIX = "\n\nRespuesta cancelada por el usuario."

# Active streams by session id: (cancel event, keep event). The cancel
# endpoint sets the cancel event; when the user chose "Solo cancelar" it
# also sets the keep event so the loop saves the partial response (plus
# CANCELLED_SUFFIX) instead of rolling the turn back.
_stream_cancel_registry: dict[str, tuple[asyncio.Event, asyncio.Event]] = {}


def register_stream_cancel(session_id: str) -> tuple[asyncio.Event, asyncio.Event]:
    """Create and register the cancel/keep events for an active stream.

    Args:
        session_id: Session (or creator conversation) owning the stream.

    Returns:
        The ``(cancel_event, keep_event)`` pair for the stream.
    """
    cancel_event = asyncio.Event()
    keep_event = asyncio.Event()
    _stream_cancel_registry[session_id] = (cancel_event, keep_event)
    return cancel_event, keep_event


def unregister_stream_cancel(session_id: str) -> None:
    """Drop the cancel/keep events of a finished stream.

    Args:
        session_id: Session (or creator conversation) owning the stream.
    """
    _stream_cancel_registry.pop(session_id, None)


def request_stream_cancel(session_id: str, keep: bool) -> bool:
    """Signal cancellation of the active stream of a session.

    Args:
        session_id: Session (or creator conversation) owning the stream.
        keep: When true, the partial response is kept (saved with
            ``CANCELLED_SUFFIX``) instead of rolling the turn back.

    Returns:
        True when an active stream was found and signalled.
    """
    pair = _stream_cancel_registry.get(session_id)
    if pair is None:
        return False
    cancel_event, keep_event = pair
    if keep:
        keep_event.set()
    cancel_event.set()
    return True


def finalize_cancelled_turn(
    session_manager: SessionManager,
    session_id: str,
    turn_number: int,
    keep: bool,
    content: str = "",
    reasoning: str | None = None,
    model: str | None = None,
    provider: str | None = None,
    step: int = 0,
    usage: dict[str, Any] | None = None,
) -> bool:
    """Resolve a user-cancelled turn: roll it back or keep the partial.

    With ``keep`` false the turn is deleted (see
    ``rollback_cancelled_turn``). With ``keep`` true the partial streamed
    content is saved as the assistant message with ``CANCELLED_SUFFIX``
    appended, exactly as shown in the UI; an empty partial saves only the
    suffix text.

    Args:
        session_manager: Session manager owning the session DB.
        session_id: Session the cancelled turn belongs to.
        turn_number: Turn to resolve.
        keep: Whether to keep the partial response instead of deleting.
        content: Partial streamed assistant content.
        reasoning: Partial reasoning text, if any.
        model: Model that produced the partial content.
        provider: Provider that produced the partial content.
        step: Step of the partial content within the turn.
        usage: Token usage of the partial attempt.

    Returns:
        True when the turn was kept, False when it was rolled back.
    """
    if not keep:
        rollback_cancelled_turn(session_manager, session_id, turn_number)
        return False
    try:
        text = (
            content + CANCELLED_SUFFIX
            if content
            else "Respuesta cancelada por el usuario."
        )
        session_manager.save_message(
            session_id, "assistant", content=text,
            reasoning=reasoning,
            model=model,
            provider=provider,
            turn_number=turn_number, step=step,
            status="aborted", message="",
            usage=usage or {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "total_time": 0,
                "time_to_first_token": None,
            },
        )
    except Exception as exc:
        logger.warning("No se pudo guardar la respuesta cancelada: %s", exc)
        log_error(str(exc), source="loop_helpers.py:finalize_cancelled_turn")
    return True
