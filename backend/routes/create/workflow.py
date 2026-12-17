"""Endpoint to create or modify workflows.

Runs the agent loop with the workflow creator system prompt. Every turn of
the same ``creator_id`` continues the conversation (history persists in the
``creators`` table): the first turn carries the setup form, follow-ups carry
only the user message. When the turn writes the workflow file, a terminal
``workflow_result_final`` event is appended; a turn that only asks questions
emits none.

Scheduled tasks reuse this endpoint through ``create_scheduled_task``: the
prompt carries the ``schedule`` block and the creator finishes without asking
for approval.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

from typing import Optional

from fastapi import File, Form, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from backend.agent.creator_session import CreatorSessionManager
from backend.agent.utils.config_dir import (
    get_agents_dir,
    get_tools_dir,
    get_workflow_prompts_dir,
    get_workflows_dir,
    get_workspace_dir,
)
from backend.agent.utils.create_helpers import build_resource_context, resolve_create_model_provider
from backend.agent.utils.creators import is_valid_id
from backend.agent.utils.workflow_validator import normalize_schedule
from backend.agent.utils.workflow_routes import list_route_functions
from backend.agent.utils.workflows_helpers import _workflow_file_path
from backend.instances import agent
from backend.routes.create.common import (
    _WORKFLOWS_DIR,
    VerifyCreatorRequest,
    error_response,
    process_creator_attachments,
    prompt_error_stream,
    router,
    stream_creator_turn,
    verify_creator_conversation,
)

logger = logging.getLogger(__name__)

creator_sessions = CreatorSessionManager(kind="workflow")
"""Persistence of the workflow creator conversations."""


class CreateWorkflowRequest(BaseModel):
    """Request to create or modify a workflow."""

    descripcion: str
    name: str | None = None
    creator_id: str | None = None
    agentes: list[str] | None = None
    tools: list[str] | None = None
    rag: list[str] | None = None
    tool_args: dict[str, dict[str, Any]] | None = None
    schedule: dict[str, Any] | None = None
    model: str | None = None
    provider: str | None = None


def _validar_nombre_workflow(name: str | None) -> str | None:
    """Validate a workflow name against the validator regex.

    Args:
        name: Raw workflow name from user or LLM.

    Returns:
        The stripped name if valid, else ``None``.
    """
    try:
        if not isinstance(name, str):
            return None
        clean = name.strip()
        if not re.match(r"^[a-z0-9][a-z0-9_-]*$", clean or ""):
            return None
        if ".." in clean or "/" in clean or "\\" in clean:
            return None
        return clean
    except Exception:
        return None


@router.post("/workflow", response_model=None)
async def post_create_workflow_stream(
    descripcion: str = Form(...),
    name: str | None = Form(None),
    creator_id: str | None = Form(None),
    agentes: str | None = Form(None),
    tools: str | None = Form(None),
    rag: str | None = Form(None),
    tool_args: str | None = Form(None),
    schedule: str | None = Form(None),
    model: str | None = Form(None),
    provider: str | None = Form(None),
    files: Optional[list[UploadFile]] = File(None),
) -> StreamingResponse | JSONResponse:
    """Stream one turn of the workflow creator.

    Accepts setup fields as ``FormData`` with optional file attachments on
    every turn. Text attachments are extracted into ``file_contents``;
    supported images and videos are passed to the model as multimodal input.

    Args:
        descripcion: What the workflow does (or follow-up message).
        name: Workflow name suggested by the user.
        creator_id: Creator conversation id.
        agentes: JSON string with agents list.
        tools: JSON string with tools list.
        rag: JSON string with RAG collections list.
        tool_args: JSON string with tool args dict.
        schedule: JSON string with schedule dict.
        model: Optional model override.
        provider: Optional provider override.
        files: Optional attachments for any turn.

    Returns:
        A ``StreamingResponse`` with the loop SSE events plus, when the
        turn touched the workflow file, a terminal ``workflow_result_final`` event.

    Raises:
        RuntimeError: If an attachment cannot be read.
    """
    from backend.routes.create.common import parse_creator_dict, parse_creator_list

    descripcion = (descripcion or "").strip()
    if not descripcion:
        return error_response("La descripción es obligatoria.")
    cid = creator_id if creator_id and is_valid_id(creator_id) else str(uuid.uuid4())
    nombre = _validar_nombre_workflow(name)
    if name and not nombre:
        return error_response("Nombre inválido. Minúsculas, números, guiones.")

    agentes_list = parse_creator_list(agentes)
    tools_list = parse_creator_list(tools)
    rag_list = parse_creator_list(rag)
    tool_args_dict = parse_creator_dict(tool_args)
    schedule_dict = parse_creator_dict(schedule) or None
    schedule_norm: dict[str, Any] | None = None
    if schedule_dict:
        schedule_norm, schedule_error = normalize_schedule(schedule_dict)
        if schedule_error:
            return error_response(schedule_error)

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
            "agentes": agentes_list,
            "tools": tools_list,
            "rag": rag_list,
            "tool_args": tool_args_dict,
            "schedule": schedule_norm,
            "files": [{"name": n, "size": len(b)} for n, b, _ in raw_files],
        }
    else:
        user_setup = None

    try:
        recursos = await build_resource_context(
            agentes=agentes_list, tools=tools_list, tool_args=tool_args_dict,
            skills=None, rag=rag_list, with_skills=False, with_mcp=False,
        )
        system_prompt = agent.prompt(
            "create_workflow",
            archivo=str(_workflow_file_path(nombre or "workflow")),
            programada=schedule_norm is not None,
            schedule=schedule_norm or {},
            carpeta_workflows=_WORKFLOWS_DIR.as_posix(),
            carpeta_prompts=get_workflow_prompts_dir().as_posix(),
            carpeta_workspace=get_workspace_dir().as_posix(),
            carpeta_agentes=get_agents_dir().as_posix(),
            carpeta_tools=get_tools_dir().as_posix(),
            route_functions=list_route_functions(),
            **recursos,
        )
        user_message = (
            agent.prompt(
                "create_workflow_user",
                name=nombre,
                descripcion=descripcion,
                agentes=agentes_list,
                tools=tools_list,
                tool_args=tool_args_dict,
                rag=rag_list,
                programada=schedule_norm is not None,
                schedule=schedule_norm,
                archivos=[n for n, _ in file_contents],
            )
            if first_turn
            else descripcion
        )
    except Exception:
        logger.exception("No se pudieron cargar los prompts del creador de workflows.")
        return prompt_error_stream()

    return StreamingResponse(
        stream_creator_turn(
            kind="workflow",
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


@router.post("/workflow/verify")
async def post_verify_workflow(req: VerifyCreatorRequest):
    """Verify the workflow creator conversation on demand.

    Args:
        req: The verification request (creator conversation id).

    Returns:
        ``{"done", "reason"}``: whether the work fulfils the request.
    """
    return await verify_creator_conversation("workflow", creator_sessions, req.creator_id)


async def create_scheduled_task(req: CreateWorkflowRequest) -> dict[str, str]:
    """Create a scheduled task and wait for the result (used by Telegram).

    Runs the same creation as ``POST /api/create/workflow`` with a schedule and reads its
    stream until the final event.

    Args:
        req: The creation request; ``schedule`` and ``name`` are required.

    Returns:
        ``{"status": "success" | "error", "message": ...}`` with the final message of the creator.
    """
    import json

    final = {"status": "error", "message": "No se pudo crear la tarea programada."}
    last_text = ""
    response = await post_create_workflow_stream(
        descripcion=req.descripcion,
        name=req.name,
        creator_id=req.creator_id,
        agentes=json.dumps(req.agentes or []),
        tools=json.dumps(req.tools or []),
        rag=json.dumps(req.rag or []),
        tool_args=json.dumps(req.tool_args or {}),
        schedule=json.dumps(req.schedule) if req.schedule else None,
        model=req.model,
        provider=req.provider,
        files=None,
    )
    async for chunk in response.body_iterator:
        text = chunk.decode("utf-8") if isinstance(chunk, (bytes, bytearray)) else str(chunk)
        for line in text.splitlines():
            if not line.startswith("data: "):
                continue
            try:
                payload = json.loads(line[len("data: "):])
            except ValueError:
                continue
            if payload.get("type") == "chunk":
                last_text += str(payload.get("content") or "")
            elif payload.get("type") == "workflow_result_final":
                content = payload.get("content") or {}
                final = {"status": str(content.get("status", "error")), "message": str(content.get("message", ""))}
            elif payload.get("type") == "error":
                final = {"status": "error", "message": str(payload.get("content") or last_text or final["message"])}
    if final["status"] != "success" and last_text.strip() and final["message"] == "No se pudo crear la tarea programada.":
        final = {"status": "error", "message": last_text.strip()}
    return final
