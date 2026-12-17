"""Endpoint to create or modify specialized agents.

Runs the agent loop with the agent creator system prompt. Every turn of the
same ``creator_id`` continues the conversation (history persists in the
``creators`` table): the first turn carries the setup form, follow-ups carry
only the user message. When the turn writes the agent file, a terminal
``agent_result_final`` event is appended; a turn that only asks questions
emits none.
"""

from __future__ import annotations

import logging
import re
import uuid

from typing import Optional

from fastapi import File, Form, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

from backend.agent.creator_session import CreatorSessionManager
from backend.agent.utils.create_helpers import build_resource_context, resolve_create_model_provider
from backend.agent.utils.creators import is_valid_id
from backend.instances import agent
from backend.routes.create.common import (
    _AGENTS_DIR,
    VerifyCreatorRequest,
    error_response,
    parse_creator_dict,
    parse_creator_list,
    process_creator_attachments,
    prompt_error_stream,
    router,
    stream_creator_turn,
    verify_creator_conversation,
)

logger = logging.getLogger(__name__)

creator_sessions = CreatorSessionManager(kind="agent")
"""Persistence of the agent creator conversations."""


@router.post("/agent", response_model=None)
async def post_create_agent_stream(
    descripcion: str = Form(...),
    name: str | None = Form(None),
    color: str | None = Form(None),
    creator_id: str | None = Form(None),
    agentes: str | None = Form(None),
    tools: str | None = Form(None),
    skills: str | None = Form(None),
    rag: str | None = Form(None),
    templates: str | None = Form(None),
    tool_args: str | None = Form(None),
    model: str | None = Form(None),
    provider: str | None = Form(None),
    files: Optional[list[UploadFile]] = File(None),
) -> StreamingResponse | JSONResponse:
    """Stream one turn of the agent creator.

    Accepts setup fields as ``FormData`` with optional file attachments on
    every turn. Text attachments are extracted into ``file_contents``;
    supported images and videos are passed to the model as multimodal input.

    Args:
        descripcion: What the agent does (or follow-up message).
        name: Agent name suggested by the user.
        color: Optional hexadecimal display color for the agent.
        creator_id: Creator conversation id.
        agentes: JSON string with sub-agents list.
        tools: JSON string with tools list.
        skills: JSON string with skills list.
        rag: JSON string with RAG collections list.
        tool_args: JSON string with tool args dict.
        model: Optional model override.
        provider: Optional provider override.
        files: Optional attachments for any turn.

    Returns:
        A ``StreamingResponse`` with the loop SSE events plus, when the
        turn touched the agent file, a terminal ``agent_result_final`` event.

    Raises:
        RuntimeError: If an attachment cannot be read.
    """
    descripcion = (descripcion or "").strip()
    if not descripcion:
        return error_response("La descripción es obligatoria.")
    color_value = (color or "").strip() or None
    if color_value and re.fullmatch(r"#[0-9A-Fa-f]{6}", color_value) is None:
        return error_response("El color debe ser hexadecimal, por ejemplo #2F80ED.")
    cid = creator_id if creator_id and is_valid_id(creator_id) else str(uuid.uuid4())
    nombre = (name or "").strip() or None
    agentes_list = parse_creator_list(agentes)
    tools_list = parse_creator_list(tools)
    skills_list = parse_creator_list(skills)
    rag_list = parse_creator_list(rag)
    templates_list = parse_creator_list(templates)
    tool_args_dict = parse_creator_dict(tool_args)

    parameters: dict | None = None
    resolved_model: str | None = None
    resolved_provider: str | None = None
    if model or provider:
        resolved_model, resolved_provider = resolve_create_model_provider(model, provider)
        parameters = {"model": resolved_model, "provider": resolved_provider}

    try:
        file_contents, raw_files, image_contents, video_contents, audio_contents = await process_creator_attachments(
            files,
            cid,
            creator_sessions,
            model=resolved_model,
            provider=resolved_provider,
        )
    except ValueError as exc:
        return error_response(str(exc))

    first_turn = not creator_sessions.has_rows(cid)
    if first_turn:
        user_setup: dict | None = {
            "name": nombre,
            "descripcion": descripcion,
            "color": color_value,
            "agentes": agentes_list,
            "tools": tools_list,
            "skills": skills_list,
            "rag": rag_list,
            "templates": templates_list,
            "tool_args": tool_args_dict,
            "files": [{"name": n, "size": len(b)} for n, b, _ in raw_files],
        }
    else:
        user_setup = None

    try:
        recursos = await build_resource_context(
            agentes=agentes_list, tools=tools_list, tool_args=tool_args_dict,
            skills=skills_list, rag=rag_list, templates=templates_list, with_skills=True, with_mcp=True,
        )
        system_prompt = agent.prompt("create_agent", carpeta=_AGENTS_DIR.as_posix(), **recursos)
        user_message = (
            agent.prompt(
                "create_agent_user",
                name=nombre,
                descripcion=descripcion,
                color=color_value,
                agentes=agentes_list,
                tools=tools_list,
                tool_args=tool_args_dict,
                skills=skills_list,
                rag=rag_list,
                templates=templates_list,
                archivos=[n for n, _ in file_contents],
            )
            if first_turn
            else descripcion
        )
    except Exception:
        logger.exception("No se pudieron cargar los prompts del creador de agentes.")
        return prompt_error_stream()

    return StreamingResponse(
        stream_creator_turn(
            kind="agent",
            creator_id=cid,
            user_message=user_message,
            system_prompt=system_prompt,
            session_manager=creator_sessions,
            user_setup=user_setup,
            parameters=parameters,
            file_contents=file_contents or None,
            image_contents=image_contents or None,
            video_contents=video_contents or None,
            audio_contents=audio_contents or None,
        ),
        media_type="text/event-stream",
    )


@router.post("/agent/verify")
async def post_verify_agent(req: VerifyCreatorRequest):
    """Verify the agent creator conversation on demand.

    Args:
        req: The verification request (creator conversation id).

    Returns:
        ``{"done", "reason"}``: whether the work fulfils the request.
    """
    return await verify_creator_conversation("agent", creator_sessions, req.creator_id)
