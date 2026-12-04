"""Chat SSE streaming endpoint for the <nombre>nombre_proyecto</nombre>."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import sys
import time as _time
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional

import httpx
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

# ---------------------------------------------------------------------------
# Ensure the project root is in sys.path so absolute imports (backend.*)
# resolve correctly regardless of how the file is invoked.
# chat.py is at backend/routes/ -> need 3 dirname() calls to reach root.
# ---------------------------------------------------------------------------
_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(_current_dir))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.loop import AgentLoop
from backend.agent.permissions import (
    get_agent_parameters,
    get_agent_prompt,
    get_skill_permissions,
    get_tool_permissions,
)
from backend.agent.session_config import SessionChatConfig, default_chat_config
from backend.agent.utils.db import db_transaction, get_connection
from backend.agent.utils.error_logger import log_error, reset_error_context, set_error_context
from backend.agent.utils.media_inputs import (
    get_image_mime_type,
    get_video_mime_type,
    is_image_upload,
    is_video_upload,
    model_supports_image_input,
    model_supports_video_input,
)
from backend.agent.utils.queries import load_query
from backend.agent.utils.contract import make_error_response
from backend.instances import agent, session_manager
from backend.routes.file_text_extractor import (
    ExtractionResult,
    extract_text_from_bytes,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

# Limits for attachments
MAX_ATTACHMENTS = 3
MAX_TOTAL_SIZE_MB = 100
MAX_TOTAL_SIZE_BYTES = MAX_TOTAL_SIZE_MB * 1024 * 1024
MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024
MAX_VIDEO_FILE_SIZE_BYTES = 100 * 1024 * 1024


def _read_chat_config(
    session_id: str,
    raw_config: str | None,
) -> SessionChatConfig:
    """Resolve the persisted or submitted chat configuration for a session.

    Args:
        session_id: The session identifier.
        raw_config: JSON configuration submitted for this chat turn, if any.

    Returns:
        A validated session configuration.

    Raises:
        ValueError: If stored or submitted configuration is invalid.
    """
    metadata = session_manager.get_session_metadata(session_id)
    if raw_config:
        return SessionChatConfig.model_validate_json(raw_config)
    persisted = metadata.get("chat_config")
    if persisted is not None:
        return SessionChatConfig.model_validate(persisted)
    return SessionChatConfig.model_validate(default_chat_config())


def _agent_config_data(result: dict[str, Any], label: str) -> dict[str, Any]:
    """Decode a permission resolver's contract data as a dictionary.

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


def _resolve_direct_agent_config(
    agent_name: str,
    resources: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Resolve YAML permissions or the session's explicit direct-agent allowlist.

    Args:
        agent_name: Name of the selected agent.
        resources: Session resource selections.

    Returns:
        A tuple of tool permissions, skill permissions, and model parameters.

    Raises:
        ValueError: If the agent's YAML configuration cannot be resolved.
    """
    parameters = _agent_config_data(get_agent_parameters(agent_name), "agent parameters")
    selected = any(resources.get(key) for key in ("agentes", "tools", "skills", "rag"))
    if not selected:
        tool_permissions = _agent_config_data(
            get_tool_permissions(agent_name), "agent tool permissions"
        )
        skill_permissions = _agent_config_data(
            get_skill_permissions(agent_name), "agent skill permissions"
        )
        return tool_permissions, skill_permissions, parameters

    tool_permissions: dict[str, Any] = {
        name: "allow"
        for name in resources.get("tools", [])
        if isinstance(name, str) and name not in ("task", "rag")
    }
    if resources.get("agentes"):
        tool_permissions["task"] = {
            name: "allow" for name in resources["agentes"] if isinstance(name, str)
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
MAX_AUDIO_TRANSCRIPTION_FILE_SIZE_BYTES = 25_000_000


@router.post("/chat/transcribe-audio")
async def transcribe_chat_audio(audio: UploadFile = File(...)) -> JSONResponse:
    """Transcribe a browser recording for direct submission to chat.

    Args:
        audio: Uploaded audio recording. The content is limited to 25 MB and
            is not persisted.

    Returns:
        A JSON response containing the transcript, or an error response when
        the upload is empty, too large, unsupported, or cannot be transcribed.
    """
    content = await audio.read(MAX_AUDIO_TRANSCRIPTION_FILE_SIZE_BYTES + 1)
    if len(content) > MAX_AUDIO_TRANSCRIPTION_FILE_SIZE_BYTES:
        return JSONResponse(
            status_code=413,
            content={"status": "error", "message": "El audio supera el límite de 25 MB."},
        )
    if not content:
        return JSONResponse(
            status_code=400,
            content={"status": "error", "message": "La grabación de audio está vacía."},
        )

    from backend.agent.utils.audio_transcription import (
        TranscriptionConfigurationError,
        TranscriptionProviderError,
        UnsupportedAudioFormatError,
        transcribe_audio_with_groq,
    )

    try:
        transcript = await transcribe_audio_with_groq(
            content,
            filename=audio.filename or "recording",
            content_type=audio.content_type,
        )
    except TranscriptionConfigurationError as exc:
        return JSONResponse(
            status_code=503,
            content={"status": "error", "message": str(exc)},
        )
    except UnsupportedAudioFormatError as exc:
        return JSONResponse(
            status_code=415,
            content={"status": "error", "message": str(exc)},
        )
    except (TranscriptionProviderError, httpx.HTTPError) as exc:
        logger.warning("Audio transcription failed: %s", exc)
        return JSONResponse(
            status_code=502,
            content={"status": "error", "message": "No se pudo transcribir el audio."},
        )

    if not transcript:
        return JSONResponse(
            status_code=422,
            content={"status": "error", "message": "No se detectó voz en la grabación."},
        )
    return JSONResponse(
        status_code=200,
        content={"status": "success", "transcript": transcript},
    )


def _save_attachments(session_id: str, turn_number: int, files_data: list[tuple[str, bytes, str]]) -> None:
    """Save file attachments to the database.

    Args:
        session_id: The session identifier.
        turn_number: The turn number for this conversation turn.
        files_data: List of (filename, binary_content, extracted_text) tuples.

    Raises:
        Exception: If the attachment data cannot be saved.
    """
    if not files_data:
        return
    try:
        with db_transaction() as conn:
            now = datetime.now().isoformat()
            for filename, binary_content, _extracted_text in files_data:
                conn.execute(
                    load_query("attachments/insert.sql"),
                    (session_id, turn_number, filename, len(binary_content), binary_content, now),
                )
    except Exception as exc:
        log_error(str(exc), source="backend/routes/chat.py:_save_attachments")
        logger.exception("Failed to save attachments.")
        raise


def _get_last_assistant_text(session_id: str, turn_number: int) -> str:
    """Return the content of the last assistant message of the given turn.

    Reads from the DB (single source of truth) so the Telegram reply matches
    exactly what was persisted, avoiding intermediate tool-calling content
    that the raw SSE ``chunk`` events would include.

    Args:
        session_id: The session identifier.
        turn_number: The turn number to look for.

    Returns:
        The last assistant message content of that turn, or ``""`` if none.
    """
    try:
        msg = session_manager.get_last_assistant_message(session_id, turn_number)
        if msg:
            return (msg.get("content") or "").strip()
    except Exception as exc:
        log_error(str(exc), source="backend/routes/chat.py:_get_last_assistant_text")
        logger.warning("Failed to load last assistant message: %s", exc)

    return ""


@router.post("/chat", response_model=None)
async def chat_endpoint(
    request: Request,
    message: str = Form(...),
    session_id: str | None = Form(None),
    chat_config: str | None = Form(None),
    stream_id: str | None = Form(None),
    telegram_chat_id: str | None = Form(None),
    files: Optional[list[UploadFile]] = File(None),
) -> StreamingResponse | JSONResponse:
    """Stream a conversation turn via Server-Sent Events.

    Accepts the user's message as ``FormData``, optionally with attached
    files. Supported images and videos are passed to the model as multimodal
    input after the selected model's capabilities are checked. The endpoint
    returns a ``StreamingResponse`` with ``text/event-stream`` content type.

    Args:
        request: The request, used to detect when the client disconnects.
        message: Text the user wrote.
        session_id: Session of the conversation, or None to start a new one.
        chat_config: Optional JSON configuration for this session and turn.
        stream_id: Identifier the client uses to cancel the stream.
        telegram_chat_id: Telegram chat the turn comes from, when it does.
        files: Files attached to the message, including supported images and
            videos.

    Returns:
        A ``StreamingResponse`` with SSE events, or a ``JSONResponse`` when
        attachment validation fails.
    """
    # Ensure session_id exists (generate one if not provided)
    if session_id is None or not session_id.strip():
        session_id = uuid.uuid4().hex

    try:
        effective_chat_config = _read_chat_config(session_id, chat_config)
    except Exception as exc:
        log_error(str(exc), source="chat.py:chat_endpoint:session_config")
        return JSONResponse(
            status_code=400,
            content=make_error_response(message="La configuración de chat no es válida."),
        )

    direct_agent_name = (
        effective_chat_config.target.name
        if effective_chat_config.target.type == "agent"
        else None
    )
    direct_tool_permissions: dict[str, Any] | None = None
    direct_skill_permissions: dict[str, Any] | None = None
    direct_parameters: dict[str, Any] | None = None
    runtime_model = effective_chat_config.model.model
    runtime_provider = effective_chat_config.model.provider
    if effective_chat_config.target.type == "agent":
        if not direct_agent_name:
            return JSONResponse(
                status_code=422,
                content=make_error_response(message="El agente seleccionado no es válido."),
            )
        prompt_result = get_agent_prompt(direct_agent_name)
        if prompt_result.get("status") != "success":
            return JSONResponse(
                status_code=422,
                content=make_error_response(message="El agente seleccionado no existe."),
            )
        try:
            direct_tool_permissions, direct_skill_permissions, direct_parameters = (
                _resolve_direct_agent_config(
                    direct_agent_name,
                    effective_chat_config.resources.model_dump(mode="json"),
                )
            )
        except ValueError as exc:
            log_error(str(exc), source="chat.py:chat_endpoint:agent_config")
            return JSONResponse(
                status_code=422,
                content=make_error_response(message=str(exc)),
            )
        runtime_model = direct_parameters.get("model") or runtime_model
        runtime_provider = direct_parameters.get("provider") or runtime_provider

    media_parameters = dict(direct_parameters or {})
    media_parameters.update(
        {
            key: value
            for key, value in effective_chat_config.model.parameters.model_dump().items()
            if value is not None
        }
    )

    # Process up to 3 attachments, with 100 MB total and video-specific sizing.
    file_contents: list[tuple[str, str]] = []  # (filename, extracted_text) for the loop
    files_data: list[tuple[str, bytes, str]] = []  # (filename, binary_content, extracted_text) for DB
    image_contents: list[tuple[str, str, bytes]] = []
    video_contents: list[tuple[str, str, bytes]] = []
    total_size = 0
    if files:
        if len(files) > MAX_ATTACHMENTS:
            return JSONResponse(
                status_code=413,
                content={
                    "status": "error",
                    "message": f"Se permiten hasta {MAX_ATTACHMENTS} archivos por mensaje.",
                },
            )

        image_mimes: dict[int, str] = {}
        video_mimes: dict[int, str] = {}
        for i, file in enumerate(files):
            filename = file.filename or f"archivo_{i + 1}"
            if is_image_upload(filename, file.content_type):
                mime_type = get_image_mime_type(filename, file.content_type)
                if mime_type is None:
                    return JSONResponse(
                        status_code=400,
                        content={
                            "status": "error",
                            "message": f"Formato de imagen no compatible: {filename}. Usá GIF, JPEG, PNG o WebP.",
                        },
                    )
                image_mimes[i] = mime_type
            elif is_video_upload(filename, file.content_type):
                mime_type = get_video_mime_type(filename, file.content_type)
                if mime_type is None:
                    return JSONResponse(
                        status_code=400,
                        content={
                            "status": "error",
                            "message": f"Formato de video no compatible: {filename}. Usá MP4 o MOV.",
                        },
                    )
                video_mimes[i] = mime_type

        if image_mimes:
            supports_images = await asyncio.to_thread(
                model_supports_image_input,
                runtime_provider,
                runtime_model,
            )
            if not supports_images:
                return JSONResponse(
                    status_code=400,
                    content={
                        "status": "error",
                        "message": "El modelo seleccionado no admite imágenes de entrada.",
                    },
                )

        if video_mimes:
            supports_videos = await asyncio.to_thread(
                model_supports_video_input,
                runtime_provider,
                runtime_model,
            )
            if not supports_videos:
                return JSONResponse(
                    status_code=400,
                    content={
                        "status": "error",
                        "message": "El modelo seleccionado no admite videos de entrada.",
                    },
                )

        for i, file in enumerate(files):
            filename = file.filename or f"archivo_{i + 1}"
            try:
                content = await file.read()
            except Exception as exc:
                log_error(str(exc), source="backend/routes/chat.py:file_read")
                logger.exception("Error reading attachment %s.", filename)
                return JSONResponse(
                    status_code=400,
                    content={"status": "error", "message": f"No se pudo leer el archivo {filename}."},
                )
            
            # Check total size limit
            total_size += len(content)
            if total_size > MAX_TOTAL_SIZE_BYTES:
                return JSONResponse(
                    status_code=413,
                    content={
                        "status": "error",
                        "message": f"Los archivos superan el límite total de {MAX_TOTAL_SIZE_MB} MB.",
                    },
                )

            if i in image_mimes:
                if not content:
                    return JSONResponse(
                        status_code=400,
                        content={"status": "error", "message": f"La imagen {filename} está vacía."},
                    )
                if len(content) > MAX_FILE_SIZE_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "status": "error",
                            "message": f"El archivo {filename} supera el límite de 10 MB.",
                        },
                    )
                image_contents.append((filename, image_mimes[i], content))
                placeholder = "[Imagen adjunta; contenido visual disponible para el modelo.]"
                file_contents.append((filename, placeholder))
                files_data.append((filename, content, placeholder))
                continue

            if i in video_mimes:
                if not content:
                    return JSONResponse(
                        status_code=400,
                        content={"status": "error", "message": f"El video {filename} está vacío."},
                    )
                if len(content) > MAX_VIDEO_FILE_SIZE_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "status": "error",
                            "message": f"El video {filename} supera el límite de 100 MB.",
                        },
                    )
                video_contents.append((filename, video_mimes[i], content))
                placeholder = "[Video adjunto; contenido audiovisual disponible para el modelo.]"
                file_contents.append((filename, placeholder))
                files_data.append((filename, content, placeholder))
                continue

            result: ExtractionResult = extract_text_from_bytes(filename, content)
            if not result.success:
                if result.error_code in ("file_too_large", "unsupported_type", "missing_dependency"):
                    logger.warning(
                        "Skipping file %s (error_code=%s): %s",
                        filename,
                        result.error_code,
                        result.error_detail or "unknown",
                    )
                    total_size -= len(content)  # don't count skipped files
                    continue
                file_contents.append((filename, result.text or f"[Error al procesar {filename}]"))
                files_data.append((filename, content, result.text or f"[Error al procesar {filename}]"))
                continue
            text = (result.text or "").strip()
            if not text:
                file_contents.append(
                    (filename, f"[Error al procesar {filename}: no se encontró texto legible en el archivo.]")
                )
                files_data.append((filename, content, f"[Error al procesar {filename}: no se encontró texto legible en el archivo.]"))
                continue
            file_contents.append((filename, text))
            files_data.append((filename, content, text))

    session_result = session_manager.create_session(
        session_id,
        metadata={"chat_config": effective_chat_config.model_dump(mode="json")},
    )
    if session_result.get("status") == "error":
        session_message = str(session_result.get("message") or "")
        if "already exists" not in session_message.lower():
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": session_message or "No se pudo iniciar la sesión.",
                },
            )
        if chat_config:
            config_result = session_manager.update_session_chat_config(
                session_id,
                effective_chat_config.model_dump(mode="json"),
            )
            if config_result.get("status") == "error":
                return JSONResponse(
                    status_code=500,
                    content={
                        "status": "error",
                        "message": "No se pudo guardar la configuración de la sesión.",
                    },
                )

    # Get the next turn number and save attachments
    turn_number = session_manager.get_last_turn_number(session_id) + 1
    if files_data:
        _save_attachments(session_id, turn_number, files_data)


    logger.info("Processing chat request for session_id=%s, turn_number=%d", session_id, turn_number)

    # Create a cancellation event tied to the client disconnection
    stream_cancel_event = asyncio.Event()

    async def event_stream() -> AsyncGenerator[str, None]:
        """Run the agent loop and generate the SSE events of the turn.

        Yields:
            SSE lines.
        """
        _t0 = _time.time()
        # # logger.info("[DEBUG_TIEMPO_SSE] event_stream() started — t=%.3f", _t0)
        # Set error context for this request (inside event_stream so set/reset share same async context)
        error_ctx_token = set_error_context(session_id=session_id, turn_number=turn_number)
        try:
            # Media-only models (TTS / image, no text output) run a
            # one-shot turn outside the agent loop: a direct SDK call
            # with the user's text and any validated images.
            use_oneshot = False
            try:
                from backend.agent.llm.outputs import is_media_only_turn
                from backend.agent.utils.model_catalog import get_reasoning_options

                _model = runtime_model
                _provider = runtime_provider
                _caps = get_reasoning_options(
                    (_provider or "").strip() if isinstance(_provider, str) else "",
                    _model,
                )
                use_oneshot, _ = is_media_only_turn((_caps or {}).get("output_modalities"))
            except Exception:
                use_oneshot = False
            if use_oneshot:
                from backend.agent.loop.media_oneshot import run_media_oneshot

                event_source = run_media_oneshot(
                    session_id=session_id,
                    user_message=message,
                    turn_number=turn_number,
                    agent=agent,
                    session_manager=session_manager,
                    stream_cancel_event=stream_cancel_event,
                    image_contents=image_contents or None,
                    video_contents=video_contents or None,
                    model_override=runtime_model,
                    provider_override=runtime_provider,
                    model_parameters=media_parameters,
                )
            else:
                agent_loop = AgentLoop(
                    agent=agent,
                    session_manager=session_manager,
                )
                event_source = agent_loop.run(
                    session_id=session_id,
                    user_message=message,
                    file_contents=file_contents,
                    stream_cancel_event=stream_cancel_event,
                    image_contents=image_contents or None,
                    video_contents=video_contents or None,
                    agent_name=direct_agent_name,
                    tool_permissions=direct_tool_permissions,
                    skill_permissions=direct_skill_permissions,
                    parameters=direct_parameters,
                    session_config=effective_chat_config.model_dump(mode="json"),
                )
            async for sse_event in event_source:
                # If client disconnected, signal cancellation but let generator finish naturally
                # (loop.py will handle aborted event, save partial response, and yield [DONE])
                if await request.is_disconnected():
                    stream_cancel_event.set()
                yield sse_event
            # Stream finished: deliver the final answer to Telegram if requested.
            # Read the final assistant message from the DB (single source of truth)
            # instead of accumulating raw chunk events, which can include
            # intermediate tool-calling content (ghost responses).
            if telegram_chat_id:
                try:
                    from backend.telegram.instance import telegram_bot

                    if stream_cancel_event.is_set():
                        # The client aborted the stream: notify Telegram with the
                        # same message the frontend shows, instead of the partial
                        # response that was persisted to the DB.

                        await telegram_bot.send_message(
                            int(telegram_chat_id), "*Transmisión cancelada.*"
                        )
                    else:
                        final_text = _get_last_assistant_text(session_id, turn_number)

                        if final_text:
                            await telegram_bot.send_message(int(telegram_chat_id), final_text)
                        else:
                            # The agent finished without producing output (e.g. it
                            # failed silently). Notify Telegram so the user knows,
                            # even if they are not looking at the frontend.
                            await telegram_bot.send_message(
                                int(telegram_chat_id),
                                "La solicitud no pudo completarse. Revisá la aplicación para más detalles.",
                            )
                except Exception as exc:
                    log_error(str(exc), source="backend/routes/chat.py:telegram_reply")
                    logger.warning("Failed to send final answer to Telegram: %s", exc)
        except Exception as exc:
            log_error(str(exc), source="backend/routes/chat.py")
            logger.exception("[DEBUG_TIEMPO_SSE] Error in agent loop stream: %s", exc)
            # Yield a terminal error event so the client sees something
            yield f"data: {json.dumps({'type': 'chunk', 'content': 'En este momento no se puede ejecutar la solicitud. Por favor, intentá más tarde.'})}\n\n"
            yield "data: [DONE]\n\n"
            # Notify Telegram so the user knows even if they are not watching
            # the frontend.
            if telegram_chat_id:
                try:
                    from backend.telegram.instance import telegram_bot
                    await telegram_bot.send_message(
                        int(telegram_chat_id),
                        "La solicitud no pudo completarse. Revisá la aplicación para más detalles.",
                    )
                except Exception as exc2:
                    log_error(str(exc2), source="backend/routes/chat.py:telegram_error_notify")
                    logger.warning("Failed to send Telegram error notification: %s", exc2)
        finally:
            _t_fin = _time.time()
            # # logger.info("[DEBUG_TIEMPO_SSE] event_stream() finished — t=%.3f, total=%.3f", _t_fin, _t_fin - _t0)
            reset_error_context(error_ctx_token)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
