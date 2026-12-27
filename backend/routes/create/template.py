"""Endpoint to create or modify document templates.

Runs the agent loop with the template creator system prompt. Every turn of the
same ``creator_id`` continues the conversation (history persists in the
``creators`` table): the first turn carries the setup form, follow-ups carry
only the user message. Attachments travel as extracted text; attached images
are also passed as base64 data URIs so the creator can embed them in the
template. When the turn creates or modifies the template, a terminal
``template_result_final`` event is appended; a turn that only asks questions
emits none.
"""

from __future__ import annotations

import base64
import logging
import re
import uuid
from typing import Optional

from fastapi import File, Form, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

from backend.agent.creator_session import CreatorSessionManager
from backend.agent.utils.create_helpers import resolve_create_model_provider
from backend.agent.utils.creators import is_valid_id
from backend.instances import agent
from backend.routes.create.common import (
    _TEMPLATES_DIR,
    error_response,
    parse_creator_list,
    process_creator_attachments,
    prompt_error_stream,
    router,
    VerifyCreatorRequest,
    stream_creator_turn,
    verify_creator_conversation,
)

logger = logging.getLogger(__name__)

creator_sessions = CreatorSessionManager(kind="template")
"""Persistence of the template creator conversations."""


@router.post("/template", response_model=None)
async def post_create_template_stream(
    descripcion: str = Form(...),
    name: str | None = Form(None),
    creator_id: str | None = Form(None),
    header: str | None = Form(None),
    footer: str | None = Form(None),
    header_height: str | None = Form(None),
    font: str | None = Form(None),
    font_size: str | None = Form(None),
    title_color_h1: str | None = Form(None),
    title_color_h2: str | None = Form(None),
    title_color_h3: str | None = Form(None),
    text_color: str | None = Form(None),
    highlight_color: str | None = Form(None),
    file_type: str | None = Form(None),
    sections: str | None = Form(None),
    model: str | None = Form(None),
    provider: str | None = Form(None),
    files: Optional[list[UploadFile]] = File(None),
) -> StreamingResponse | JSONResponse:
    """Stream one turn of the template creator.

    Args:
        descripcion: What the template does (or the follow-up message).
        name: Template name suggested by the user.
        creator_id: Creator conversation id (a new one is issued when missing).
        header: Optional header text/HTML for every page.
        footer: Optional footer text/HTML for every page.
        header_height: Optional header height in mm.
        font: Optional CSS ``font-family`` value chosen by the user.
        font_size: Optional body font size (e.g. ``11pt``).
        title_color_h1: Optional CSS color for ``h1`` headings.
        title_color_h2: Optional CSS color for ``h2`` headings.
        title_color_h3: Optional CSS color for ``h3`` headings.
        text_color: Optional CSS color for body text.
        highlight_color: Optional CSS color for highlighted (``strong``) text.
        file_type: Optional target kind: ``documento`` (PDF/DOCX), ``excel``
            (XLSX) or ``pptx`` (PPTX). Defaults to ``documento``.
        sections: Optional JSON list of ``{tipo, titulo, descripcion}``.
        model: Optional model override chosen by the user.
        provider: Optional provider override chosen by the user.
        files: Optional attachments (yaml, docx, images). Images are
            embedded in the template as base64 data URIs.

    Returns:
        A ``StreamingResponse`` with the loop SSE events plus, when the
        turn touched the template, a terminal ``template_result_final`` event.

    Raises:
        RuntimeError: If an attachment cannot be read.
    """
    texto = (descripcion or "").strip()
    # A pasted form dump may carry the "Descripción:" label itself; the user
    # prompt template adds it again, which would duplicate it in the first
    # message. Strip one leading label if present.
    texto = re.sub(r"^Descripción\s*:\s*", "", texto, count=1, flags=re.IGNORECASE)
    if not texto:
        return error_response("La descripción es obligatoria.")
    cid = creator_id if creator_id and is_valid_id(creator_id) else str(uuid.uuid4())
    nombre = (name or "").strip()
    if not nombre:
        return error_response("El nombre es obligatorio.")
    header_value = (header or "").strip() or None
    footer_value = (footer or "").strip() or None
    header_height_value = (header_height or "").strip() or None
    font_value = (font or "").strip() or None
    font_size_value = (font_size or "").strip() or None
    title_color_h1_value = (title_color_h1 or "").strip() or None
    title_color_h2_value = (title_color_h2 or "").strip() or None
    title_color_h3_value = (title_color_h3 or "").strip() or None
    text_color_value = (text_color or "").strip() or None
    highlight_color_value = (highlight_color or "").strip() or None
    file_type_value = (file_type or "").strip().lower() or None
    if file_type_value not in ("documento", "excel", "pptx"):
        file_type_value = None
    secciones_list = [
        {
            "tipo": str(s.get("tipo") or "h2").strip() or "h2",
            "titulo": str(s.get("titulo") or "").strip(),
            "descripcion": str(s.get("descripcion") or "").strip(),
        }
        for s in parse_creator_list(sections)
        if isinstance(s, dict) and (str(s.get("titulo") or "").strip() or str(s.get("descripcion") or "").strip())
    ]

    parameters: dict | None = None
    resolved_model: str | None = None
    resolved_provider: str | None = None
    if model or provider:
        resolved_model, resolved_provider = resolve_create_model_provider(model, provider)
        parameters = {"model": resolved_model, "provider": resolved_provider}

    first_turn = not creator_sessions.has_rows(cid)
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

    imagenes_base64 = [
        {
            "name": filename,
            "data_uri": f"data:{mime_type};base64,{base64.b64encode(content).decode('ascii')}",
        }
        for filename, mime_type, content in (image_contents or [])
        if content
    ]

    if first_turn:
        user_setup: dict | None = {
            "name": nombre,
            "descripcion": texto,
            "header": header_value,
            "footer": footer_value,
            "header_height": header_height_value,
            "font": font_value,
            "font_size": font_size_value,
            "title_color_h1": title_color_h1_value,
            "title_color_h2": title_color_h2_value,
            "title_color_h3": title_color_h3_value,
            "text_color": text_color_value,
            "highlight_color": highlight_color_value,
            "file_type": file_type_value,
            "sections": secciones_list,
            "files": [{"name": n, "size": len(b)} for n, b, _ in raw_files],
        }
    else:
        user_setup = None

    try:
        from backend.agent.utils.email_accounts import load_email_accounts_text

        system_prompt = agent.prompt(
            "create_template",
            archivo=str(_TEMPLATES_DIR / f"{nombre}.yaml"),
            carpeta_templates=_TEMPLATES_DIR.as_posix(),
            file_type=file_type_value,
            email_accounts=load_email_accounts_text(),
        )
        user_message = (
            agent.prompt(
                "create_template_user",
                nombre=nombre,
                descripcion=texto,
                header=header_value,
                footer=footer_value,
                header_height=header_height_value,
                font=font_value,
                font_size=font_size_value,
                title_color_h1=title_color_h1_value,
                title_color_h2=title_color_h2_value,
                title_color_h3=title_color_h3_value,
                text_color=text_color_value,
                highlight_color=highlight_color_value,
                file_type=file_type_value,
                secciones=secciones_list,
                archivos=[n for n, _ in file_contents],
                imagenes_base64=imagenes_base64,
            )
            if first_turn
            else texto
        )
    except Exception:
        logger.exception("No se pudieron cargar los prompts del creador de templates.")
        return prompt_error_stream()

    return StreamingResponse(
        stream_creator_turn(
            kind="template",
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


@router.post("/template/verify")
async def post_verify_template(req: VerifyCreatorRequest):
    """Verify the template creator conversation on demand.

    Args:
        req: The verification request (creator conversation id).

    Returns:
        ``{"done", "reason"}``: whether the work fulfils the request.
    """
    return await verify_creator_conversation("template", creator_sessions, req.creator_id)
