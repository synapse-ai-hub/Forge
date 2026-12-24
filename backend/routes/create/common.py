"""Shared router, request models and helpers of the creation endpoints.

The four creators (skill, tool, agent, workflow) run on the agent loop with a
creator system prompt and a fixed set of native tools. This module holds what
they share: the router, the SSE helper, the request models, the tool
permissions of the creators and the outcome scan that detects the created or
modified item at the end of a turn.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from backend.agent.utils.config_dir import get_agents_dir, get_skills_dir, get_templates_dir, get_tools_dir, get_workflows_dir
from backend.agent.utils.contract import zero_usage
from backend.agent.utils.loop_helpers import (
    register_stream_cancel,
    unregister_stream_cancel,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/create", tags=["create"])
"""Shared router where the creation endpoints register their routes."""

_AGENT_TOOLS_PERMS: dict[str, Any] = {
    "read": "allow",
    "write": "allow",
    "edit": "allow",
    "shell": "allow",
    "list_dir": "allow",
    "glob": "allow",
    "grep": "allow",
    "websearch": "allow",
    "webfetch": "allow",
    "query_model_capabilities": "allow",
    "skill": "allow",
    "reference": "allow",
}

"""Native tools enabled for the creators (read/explore + web + file edition).

The ``skill`` tool is enabled so creators can load their internal skills
(allowed list arrives later via ``skill_permissions``); without explicit
skill permissions every ``skill()`` call is denied by name.
``reference`` is always enabled with ``skill`` (hidden from the UI):
it loads the reference files listed in a skill.
"""

_CREATOR_MAX_FILES = 10
_CREATOR_MAX_FILE_BYTES = 10 * 1024 * 1024
_CREATOR_MAX_TOTAL_BYTES = 25 * 1024 * 1024


def parse_creator_list(value: str | None) -> list:
    """Parse a JSON list coming from creator ``FormData``.

    Args:
        value: JSON string or None.

    Returns:
        The parsed list, or [] when missing or invalid.
    """
    if not value:
        return []
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def parse_creator_dict(value: str | None) -> dict:
    """Parse a JSON dict coming from creator ``FormData``.

    Args:
        value: JSON string or None.

    Returns:
        The parsed dict, or {} when missing or invalid.
    """
    if not value:
        return {}
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


async def process_creator_attachments(
    files: list[UploadFile] | None,
    creator_id: str,
    session_manager: Any,
    model: str | None = None,
    provider: str | None = None,
) -> tuple[
    list[tuple[str, str]],
    list[tuple[str, bytes, str | None]],
    list[tuple[str, str, bytes]],
    list[tuple[str, str, bytes]],
    list[tuple[str, str, bytes]],
]:
    """Extract text, transcribe audio, and persist creator attachment binaries.

    Shared by the four creators so setup and iteration turns behave like
    the main chat: files travel as extracted text in ``file_contents``
    while supported images, videos, and audio are passed as multimodal input.
    Audio transcripts are persisted alongside original binaries in
    ``attachments`` with ``session_id = creator_id``.

    Args:
        files: Optional list of ``UploadFile`` from the request.
        creator_id: Creator conversation id (used as ``session_id``).
        session_manager: Creator session manager of the kind.
        model: Optional effective model override for this creator turn.
        provider: Optional effective provider override for this creator turn.

    Returns:
        Tuple ``(file_contents, raw_files, image_contents, video_contents,
        audio_contents)`` where
        ``file_contents`` is ``[(filename, text)]`` for the loop,
        ``raw_files`` is ``[(filename, bytes, transcription)]`` for setup
        metadata and attachment persistence, and
        ``image_contents`` is ``[(filename, mime_type, bytes)]`` for the LLM.
        ``video_contents`` and ``audio_contents`` have the same shape for
        their respective media.

    Raises:
        ValueError: If media is unsupported by the effective model, audio
            transcription fails, attachment metadata/content is invalid, or
            attachments exceed their size limits.
        RuntimeError: If an attachment cannot be read.
    """
    from datetime import datetime

    from backend.agent.utils.db import db_transaction
    from backend.instances import agent

    from backend.agent.utils.media_inputs import (
        get_audio_mime_type,
        get_image_mime_type,
        get_video_mime_type,
        is_audio_upload,
        is_image_upload,
        is_video_upload,
        model_supports_audio_input,
        model_supports_image_input,
        model_supports_video_input,
    )
    from backend.agent.utils.queries import load_query
    from backend.routes.file_text_extractor import extract_text_from_bytes

    file_contents: list[tuple[str, str]] = []
    raw_files: list[tuple[str, bytes, str | None]] = []
    image_contents: list[tuple[str, str, bytes]] = []
    video_contents: list[tuple[str, str, bytes]] = []
    audio_contents: list[tuple[str, str, bytes]] = []
    mime_map: dict[str, str | None] = {}
    if not files:
        return file_contents, raw_files, image_contents, video_contents, audio_contents

    if len(files) > _CREATOR_MAX_FILES:
        raise ValueError(f"Se permiten hasta {_CREATOR_MAX_FILES} archivos por turno.")
    limited_files = files
    image_files = [
        file
        for file in limited_files
        if is_image_upload(
            getattr(file, "filename", None) or "",
            getattr(file, "content_type", None),
        )
    ]
    video_files = [
        file
        for file in limited_files
        if is_video_upload(
            getattr(file, "filename", None) or "",
            getattr(file, "content_type", None),
        )
    ]
    if video_files:
        effective_model = model or getattr(agent, "_resolved_model", None)
        effective_provider = provider or getattr(agent, "provider", None)
        supports_videos = await asyncio.to_thread(
            model_supports_video_input, effective_provider, effective_model
        )
        if not supports_videos:
            raise ValueError("El modelo seleccionado no admite videos de entrada.")

    try:
        total_bytes = 0
        for i, file in enumerate(limited_files):
            filename = getattr(file, "filename", None) or f"archivo_{i + 1}"
            try:
                content = await file.read()
            except Exception as exc:
                logger.exception("Error leyendo el adjunto %s.", filename)
                raise RuntimeError(f"No se pudo leer el archivo {filename}.") from exc
            if len(content) > _CREATOR_MAX_FILE_BYTES:
                raise ValueError("Cada adjunto debe tener un máximo de 10 MB.")
            total_bytes += len(content)
            if total_bytes > _CREATOR_MAX_TOTAL_BYTES:
                raise ValueError("Los adjuntos superan 25 MB en total.")
            raw_files.append((filename, content, None))
            mime_map[filename] = None
            content_type = getattr(file, "content_type", None)
            if is_image_upload(filename, content_type):
                if not content:
                    placeholder = f"[Error al procesar {filename}: archivo vacío.]"
                    file_contents.append((filename, placeholder))
                    raw_files[-1] = (filename, content, placeholder)
                    continue
                mime_type = get_image_mime_type(filename, content_type)
                if mime_type is None:
                    raise ValueError(
                        f"Formato de imagen no compatible: {filename}. "
                        "Usá GIF, JPEG, PNG o WebP."
                    )
                mime_map[filename] = mime_type
                effective_model = model or getattr(agent, "_resolved_model", None)
                effective_provider = provider or getattr(agent, "provider", None)
                supports_img = await asyncio.to_thread(
                    model_supports_image_input, effective_provider, effective_model
                )
                if supports_img:
                    image_contents.append((filename, mime_type, content))
                    placeholder = "[Imagen adjunta; contenido visual disponible para el modelo.]"
                    description = None
                else:
                    description = f"[Imagen adjunta: {filename}]"
                    try:
                        from PIL import Image
                        import io
                        import pytesseract
                        img = Image.open(io.BytesIO(content))
                        ocr_text = pytesseract.image_to_string(img, lang="spa+eng").strip()
                        if ocr_text:
                            description = f"[Imagen adjunta: {filename}; OCR: {ocr_text}]"
                    except Exception:
                        pass
                    placeholder = description
                file_contents.append((filename, placeholder))
                raw_files[-1] = (filename, content, description)
                continue
            if is_video_upload(filename, content_type):
                if not content:
                    placeholder = f"[Error al procesar {filename}: archivo vacío.]"
                    file_contents.append((filename, placeholder))
                    raw_files[-1] = (filename, content, placeholder)
                    continue
                mime_type = get_video_mime_type(filename, content_type)
                if mime_type is None:
                    raise ValueError(
                        f"Formato de video no compatible: {filename}. Usá MP4 o MOV."
                    )
                mime_map[filename] = mime_type
                file_contents.append(
                    (filename, "[Video adjunto; contenido audiovisual disponible para el modelo.]")
                )
                raw_files[-1] = (
                    filename,
                    content,
                    "[Video adjunto; contenido audiovisual disponible para el modelo.]",
                )
                video_contents.append((filename, mime_type, content))
                continue
            if is_audio_upload(filename, content_type):
                if not content:
                    placeholder = f"[Error al procesar {filename}: archivo vacío.]"
                    file_contents.append((filename, placeholder))
                    raw_files[-1] = (filename, content, placeholder)
                    continue
                mime_type = get_audio_mime_type(filename, content_type, content)
                if mime_type is None:
                    raise ValueError(
                        f"Formato de audio no compatible o ambiguo: {filename}."
                    )
                mime_map[filename] = mime_type
                effective_model = model or getattr(agent, "_resolved_model", None)
                effective_provider = provider or getattr(agent, "provider", None)
                supports_audio = await asyncio.to_thread(
                    model_supports_audio_input,
                    effective_provider,
                    effective_model,
                    mime_type,
                    len(content),
                )
                if supports_audio:
                    audio_placeholder = "[Audio adjunto; contenido de audio disponible para el modelo.]"
                    file_contents.append((filename, audio_placeholder))
                    # Always transcribe: the transcript is stored as
                    # attachment metadata so turns without native audio
                    # support still get the content.
                    transcript: str | None = None
                    try:
                        from backend.agent.utils.audio_transcription import (
                            transcribe_audio_with_groq,
                        )

                        transcript = await transcribe_audio_with_groq(
                            content,
                            filename=filename,
                            content_type=mime_type,
                            language=None,
                        )
                        transcript = transcript.strip() or None
                    except Exception as exc:
                        logger.warning(
                            "Audio transcription failed, continuing without transcript: %s",
                            exc,
                        )
                        transcript = None
                    raw_files[-1] = (
                        filename,
                        content,
                        transcript or audio_placeholder,
                    )
                    audio_contents.append((filename, mime_type, content))
                    continue

                import httpx

                from backend.agent.utils.audio_transcription import (
                    TranscriptionConfigurationError,
                    TranscriptionProviderError,
                    UnsupportedAudioFormatError,
                    transcribe_audio_with_groq,
                )

                try:
                    transcript = await transcribe_audio_with_groq(
                        content,
                        filename=filename,
                        content_type=mime_type,
                        language=None,
                    )
                except TranscriptionConfigurationError as exc:
                    raise ValueError(str(exc)) from exc
                except TranscriptionProviderError as exc:
                    raise ValueError(
                        f"No se pudo transcribir el audio {filename}."
                    ) from exc
                except UnsupportedAudioFormatError as exc:
                    raise ValueError(str(exc)) from exc
                except httpx.HTTPError as exc:
                    logger.warning("Fallo HTTP transcribiendo %s: %s", filename, exc)
                    raise ValueError(
                        f"No se pudo transcribir el audio {filename}."
                    ) from exc
                raw_files[-1] = (filename, content, transcript)
                if not transcript:
                    raise ValueError(
                        f"No se detectó voz en el audio {filename}."
                    )
                file_contents.append((filename, transcript))
                continue
            try:
                result = extract_text_from_bytes(filename, content)
                file_contents.append((filename, result.text or f"[Error al procesar {filename}]"))
            except Exception as exc:
                logger.warning("Error extrayendo texto de %s: %s", filename, exc)
                file_contents.append((filename, f"[Error al procesar {filename}.]"))
        if raw_files:
            turn_number = session_manager.get_last_turn_number(creator_id) + 1
            now = datetime.now().isoformat()
            with db_transaction() as conn:
                for filename, blob, transcription in raw_files:
                    conn.execute(
                        load_query("attachments/insert_with_transcription.sql"),
                        (
                            creator_id,
                            turn_number,
                            filename,
                            len(blob),
                            blob,
                            transcription,
                            mime_map.get(filename),
                            now,
                        ),
                    )
    except ValueError:
        raise
    except Exception:
        logger.exception("Error procesando adjuntos del creador.")
        raise
    return file_contents, raw_files, image_contents, video_contents, audio_contents


_TOOLS_DIR = get_tools_dir()
_SKILLS_DIR = get_skills_dir()
_AGENTS_DIR = get_agents_dir()
_WORKFLOWS_DIR = get_workflows_dir()
_TEMPLATES_DIR = get_templates_dir()


class CreateToolRequest(BaseModel):
    """Request to create or modify an external tool."""

    descripcion: str
    name: str | None = None
    creator_id: str | None = None
    parametros: list[dict[str, Any]] | None = None
    datos: list[dict[str, Any]] | None = None
    model: str | None = None
    provider: str | None = None


class CreateAgentRequest(BaseModel):
    """Request to create or modify a specialized agent."""

    descripcion: str
    name: str | None = None
    creator_id: str | None = None
    agentes: list[str] | None = None
    tools: list[str] | None = None
    skills: list[str] | None = None
    rag: list[str] | None = None
    tool_args: dict[str, dict[str, Any]] | None = None
    model: str | None = None
    provider: str | None = None


class VerifyCreatorRequest(BaseModel):
    """Request to verify a creator conversation on demand."""

    creator_id: str


def _sse(event: dict[str, Any]) -> str:
    """Serialize one SSE event.

    Args:
        event: The event dict with ``type`` and ``content``.

    Returns:
        The ``data: {...}\\n\\n`` line.
    """
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def error_response(message: str, status_code: int = 400) -> JSONResponse:
    """Build a JSON error response for a rejected creator request.

    Args:
        message: Human-readable error message.
        status_code: HTTP status code.

    Returns:
        A ``JSONResponse`` with the error contract.
    """
    return JSONResponse(
        status_code=status_code,
        content={"status": "error", "message": message, "data": None, "usage": None},
    )


def prompt_error_stream() -> StreamingResponse:
    """Stream a user-friendly error when a creator prompt cannot be loaded.

    The frontend opens an SSE stream for creator turns, so a JSON error
    would show nothing. This yields the same message the chat shows when
    the loop fails, as an ``error`` event plus ``[DONE]``.

    Returns:
        A ``StreamingResponse`` with the error event and ``[DONE]``.
    """
    async def _events() -> AsyncGenerator[str, None]:
        """Yield the creator prompt-load error and terminate the SSE stream.

        Yields:
            Serialized error event followed by the stream completion marker.
        """
        yield _sse({
            "type": "error",
            "content": "En este momento no se puede ejecutar la solicitud. Por favor, intentá más tarde.",
        })
        yield "data: [DONE]\n\n"

    return StreamingResponse(_events(), media_type="text/event-stream")


def _touched(path: Path, since_ts: float) -> bool:
    """Check whether a path exists and was modified after a timestamp.

    Args:
        path: File or directory to check.
        since_ts: Reference timestamp (seconds since the epoch).

    Returns:
        True when the path exists and its mtime is not older than the reference.
    """
    try:
        return path.exists() and path.stat().st_mtime >= since_ts - 1.0
    except OSError:
        return False


def _is_plain_item_name(name: str) -> bool:
    """Check that a creator item name is a single path component."""
    if not name or name in (".", ".."):
        return False
    if any(ch in name for ch in ("/", "\\", ":")):
        return False
    return ".." not in name and Path(name).name == name


def find_created_item(kind: str, name: str | None, since_ts: float) -> dict | None:
    """Detect the item a creator turn created or modified.

    Looks for the expected path first (by name) and falls back to the newest
    item of the kind touched during the turn. Only items modified after
    ``since_ts`` count: a turn that only asks questions emits no outcome.

    Args:
        kind: ``"tool"``, ``"skill"``, ``"agent"``, ``"workflow"`` or ``"template"``.
        name: Item name suggested by the user (may be None).
        since_ts: Turn start timestamp (seconds since the epoch).

    Returns:
        ``{"item_name", "path"}`` when something was touched this turn,
        otherwise None. Never raises.
    """
    try:
        clean = (name or "").strip()
        if not _is_plain_item_name(clean):
            clean = ""
        if kind == "tool":
            if clean:
                candidate = _TOOLS_DIR / f"{clean}.py"
                if _touched(candidate, since_ts):
                    return {"item_name": clean, "path": str(candidate)}
            newest: Path | None = None
            newest_mtime = since_ts - 1.0
            try:
                for entry in _TOOLS_DIR.iterdir():
                    if not entry.is_file() or entry.suffix != ".py":
                        continue
                    mtime = entry.stat().st_mtime
                    if mtime >= since_ts - 1.0 and mtime > newest_mtime:
                        newest, newest_mtime = entry, mtime
            except OSError:
                pass
            if newest is not None:
                return {"item_name": newest.stem, "path": str(newest)}
            return None
        if kind == "skill":
            if clean:
                candidate = _SKILLS_DIR / clean / "SKILL.md"
                if _touched(candidate, since_ts):
                    return {"item_name": clean, "path": str(candidate.parent)}
            newest_dir: Path | None = None
            newest_mtime = since_ts - 1.0
            try:
                for entry in _SKILLS_DIR.iterdir():
                    if not entry.is_dir():
                        continue
                    skill_md = entry / "SKILL.md"
                    if not skill_md.is_file():
                        continue
                    mtime = skill_md.stat().st_mtime
                    if mtime >= since_ts - 1.0 and mtime > newest_mtime:
                        newest_dir, newest_mtime = entry, mtime
            except OSError:
                pass
            if newest_dir is not None:
                return {"item_name": newest_dir.name, "path": str(newest_dir)}
            return None
        if kind == "agent":
            if clean:
                candidate = _AGENTS_DIR / f"{clean}.md"
                if _touched(candidate, since_ts):
                    return {"item_name": clean, "path": str(candidate)}
            newest_md: Path | None = None
            newest_mtime = since_ts - 1.0
            try:
                for entry in _AGENTS_DIR.iterdir():
                    if not entry.is_file() or entry.suffix != ".md":
                        continue
                    mtime = entry.stat().st_mtime
                    if mtime >= since_ts - 1.0 and mtime > newest_mtime:
                        newest_md, newest_mtime = entry, mtime
            except OSError:
                pass
            if newest_md is not None:
                return {"item_name": newest_md.stem, "path": str(newest_md)}
            return None
        if kind == "workflow":
            from backend.agent.utils.workflows_helpers import _workflow_file_path

            if clean:
                try:
                    candidate = _workflow_file_path(clean)
                except ValueError:
                    candidate = None
                if candidate is not None and _touched(candidate, since_ts):
                    return {"item_name": clean, "path": str(candidate)}
            newest_yaml: Path | None = None
            newest_mtime = since_ts - 1.0
            try:
                for entry in _WORKFLOWS_DIR.iterdir():
                    if not entry.is_file() or entry.suffix != ".yaml":
                        continue
                    mtime = entry.stat().st_mtime
                    if mtime >= since_ts - 1.0 and mtime > newest_mtime:
                        newest_yaml, newest_mtime = entry, mtime
            except OSError:
                pass
            if newest_yaml is not None:
                return {"item_name": newest_yaml.stem, "path": str(newest_yaml)}
            return None
        if kind == "template":
            templates_dir = get_templates_dir()
            if clean:
                candidate = templates_dir / f"{clean}.jinja"
                if _touched(candidate, since_ts):
                    return {"item_name": clean, "path": str(candidate)}
            newest_jinja: Path | None = None
            newest_mtime = since_ts - 1.0
            try:
                for entry in templates_dir.iterdir():
                    if not entry.is_file() or entry.suffix != ".jinja":
                        continue
                    mtime = entry.stat().st_mtime
                    if mtime >= since_ts - 1.0 and mtime > newest_mtime:
                        newest_jinja, newest_mtime = entry, mtime
            except OSError:
                pass
            if newest_jinja is not None:
                return {"item_name": newest_jinja.stem, "path": str(newest_jinja)}
            return None
        return None
    except Exception as exc:
        logger.warning("Outcome scan failed for %s '%s': %s", kind, name, exc)
        return None


def current_timestamp() -> float:
    """Return the current time in seconds since the epoch.

    Args:
        None.

    Returns:
        The current timestamp (used as the outcome scan reference).
    """
    return time.time()


_RESULT_EVENT = {
    "tool": "tool_result_final",
    "skill": "skill_result_final",
    "agent": "agent_result_final",
    "workflow": "workflow_result_final",
    "template": "template_result_final",
}
"""Terminal event type of each creator (kept for the UI and Telegram)."""

_RESULT_ITEM_KEY = {
    "tool": "tool",
    "skill": "skill",
    "agent": "agent",
    "workflow": "workflow",
    "template": "template",
}
"""``data`` key holding the item name in each terminal event."""

_RESULT_PATH_KEY = {
    "tool": "tool_path",
    "skill": "skill_path",
    "agent": "agent_path",
    "workflow": "workflow_path",
    "template": "template_path",
}
"""``data`` key holding the item path in each terminal event."""


async def stream_creator_turn(
    kind: str,
    creator_id: str,
    user_message: str,
    system_prompt: str,
    session_manager: Any,
    user_setup: dict[str, Any] | None = None,
    parameters: dict[str, Any] | None = None,
    file_contents: list[tuple[str, str]] | None = None,
    image_contents: list[tuple[str, str, bytes]] | None = None,
    video_contents: list[tuple[str, str, bytes]] | None = None,
    audio_contents: list[tuple[str, str, bytes]] | None = None,
) -> AsyncGenerator[str, None]:
    """Run one creator turn on the agent loop and stream it as SSE.

    The turn runs exactly like a chat turn (same loop, same events) with a
    creator system prompt and the creator tool permissions. When the turn
    ends, the outcome scan looks for the created or modified item: only when
    something was touched during the turn a terminal
    ``{kind}_result_final`` event is appended (a turn that only asks
    questions emits none).

    Args:
        kind: ``"tool"``, ``"skill"``, ``"agent"`` or ``"workflow"``.
        creator_id: Creator conversation id (persists in ``creators``).
        user_message: Raw user message (with the setup form prepended on
            the first turn).
        system_prompt: Rendered creator system prompt.
        session_manager: Creator session manager of this kind.
        user_setup: Setup form stored as JSON on the first user row.
        parameters: Optional ``{"model", "provider"}`` override chosen by
            the user for this turn.
        file_contents: Optional ``(filename, text)`` attachments.
        image_contents: Optional ``(filename, MIME type, bytes)`` images.
        video_contents: Optional ``(filename, MIME type, bytes)`` videos.
        audio_contents: Optional ``(filename, MIME type, bytes)`` audio files.

    Yields:
        Serialized SSE lines (``data: {...}\\n\\n``) plus ``data: [DONE]``.
        On the first turn (``user_setup`` given) the first event is
        ``{"type": "user_message", "content": user_message}`` carrying the
        rendered setup form, so the UI shows from the start exactly what
        is persisted and later reloaded from the history.
    """
    from backend.agent.loop.agent_loop import AgentLoop
    from backend.instances import agent

    if user_setup is not None:
        # First turn: ``user_message`` is the rendered setup form (the
        # ``create_*_user`` jinja), which is also what the loop persists
        # and what the history shows on reload. Emit it FIRST, before any
        # warmup/registry work, so the page replaces its optimistic user
        # bubble (which only carries the raw description) with the exact
        # same text immediately instead of flashing the raw text while the
        # creator prepares to run.
        yield _sse({"type": "user_message", "content": user_message})

    start_ts = current_timestamp()
    item_name = (user_setup or {}).get("name")
    existed_before = _exact_path(kind, item_name).exists() if item_name else False
    tool_permissions: dict[str, Any] = dict(_AGENT_TOOLS_PERMS)
    if kind == "tool":
        # Internal context7 (updated library docs) is only granted to the
        # tool creator: it is code-defined (not in mcp.json) and hidden from
        # every other permission set by filter_tools.
        try:
            from backend.agent.utils.mcp_helper import (
                CONTEXT7_INTERNAL_LABEL,
                ensure_context7_in_registry,
            )

            added = await asyncio.to_thread(
                ensure_context7_in_registry, agent.tools._tools_registry
            )
            if added:
                logger.info("Context7 interno agregado al registry: %s", added)
            tool_permissions[CONTEXT7_INTERNAL_LABEL] = {"*": "allow"}
        except Exception as exc:
            logger.warning("No se pudo habilitar context7 interno: %s", exc)
    try:
        # Validation warmup: fails early with a friendly SSE error when the
        # registry cannot be built. loop.run() re-resolves the tools itself.
        _tools_warmup = list(agent.tools.tools_registry(tool_permissions))
    except Exception as exc:
        logger.exception("Error obteniendo tools del creador: %s", exc)
        yield _sse({"type": "error", "content": "No se pudieron cargar las herramientas del creador."})
        yield "data: [DONE]\n\n"
        return

    loop = AgentLoop(agent, session_manager)
    stream_cancel_event, stream_keep_event = register_stream_cancel(creator_id)
    try:
        async for event in loop.run(
            session_id=creator_id,
            user_message=user_message,
            file_contents=file_contents,
            image_contents=image_contents,
            video_contents=video_contents,
            audio_contents=audio_contents,
            stream_cancel_event=stream_cancel_event,
            stream_keep_event=stream_keep_event,
            system_prompt=system_prompt,
            tool_permissions=tool_permissions,
            parameters=parameters,
            agent_name=f"creator_{kind}",
            is_creator=True,
            user_setup=user_setup,
        ):
            yield event
    except Exception as exc:
        try:
            from backend.agent.utils.error_logger import log_error

            log_error(
                f"{type(exc).__name__}: {exc}",
                session_id=creator_id,
                source=f"create/common.py:stream_creator_turn({kind})",
            )
        except Exception:
            pass
        logger.exception("Error en turno del creador %s: %s", kind, exc)
        yield _sse({"type": "error", "content": "En este momento no se puede ejecutar la solicitud. Por favor, intentá más tarde."})
        yield "data: [DONE]\n\n"
        return
    finally:
        unregister_stream_cancel(creator_id)

    found = find_created_item(kind, item_name, start_ts)
    if found is not None:
        item = found["item_name"]
        action = "modificada" if existed_before else "creada"
        label = {"tool": "Tool", "skill": "Skill", "agent": "Agente", "workflow": "Workflow", "template": "Template"}[kind]
        message = f"{label} '{item}' {action} exitosamente."
        yield _sse({
            "type": _RESULT_EVENT[kind],
            "content": {
                "status": "success",
                "message": message,
                "data": {
                    "exist": "Sí",
                    _RESULT_ITEM_KEY[kind]: item,
                    _RESULT_PATH_KEY[kind]: found["path"],
                },
            },
        })
    yield "data: [DONE]\n\n"


def _exact_path(kind: str, item_name: str | None) -> Path:
    """Return the expected path of a creator item by name.

    Args:
        kind: Creator kind.
        item_name: Item name (may be None or blank).

    Returns:
        The expected path, or an empty path when the name is unusable.
    """
    clean = (item_name or "").strip()
    if not clean or not _is_plain_item_name(clean):
        return Path("")
    if kind == "tool":
        return _TOOLS_DIR / f"{clean}.py"
    if kind == "skill":
        return _SKILLS_DIR / clean / "SKILL.md"
    if kind == "agent":
        return _AGENTS_DIR / f"{clean}.md"
    if kind == "workflow":
        from backend.agent.utils.workflows_helpers import _workflow_file_path

        try:
            return _workflow_file_path(clean)
        except ValueError:
            return Path("")
    if kind == "template":
        return get_templates_dir() / f"{clean}.jinja"
    return Path("")


async def verify_creator_conversation(kind: str, session_manager: Any,
                                     creator_id: str | None) -> JSONResponse:
    """Verify a creator conversation on demand (Verificar button).

    Evaluates the full context (request, history, created items) with the
    decision model when enabled, otherwise with an LLM with JSON output.
    The verdict is persisted as a ``"decisor"`` row in ``creators`` and,
    when it is done, the step frontier of the conversation is deleted.

    Args:
        kind: Creator kind (only used for the error messages).
        session_manager: ``CreatorSessionManager`` of the kind.
        creator_id: Creator conversation id.

    Returns:
        A ``JSONResponse`` with ``{"done", "reason"}``.
    """
    from backend.agent.utils.creators import is_valid_id
    from backend.agent.utils.decision import verify_creator

    if not creator_id or not is_valid_id(creator_id):
        return error_response("Falta el identificador de la conversación.")
    if not session_manager.has_rows(creator_id):
        return error_response("La conversación no existe.")
    try:
        result = await verify_creator(session_manager, creator_id)
    except Exception as exc:
        logger.exception("Error verificando el creador de %s: %s", kind, exc)
        return error_response("No se pudo verificar la conversación.", status_code=500)
    return JSONResponse(status_code=200, content={
        "status": "success",
        "message": result.get("reason") or "",
        "data": {"done": bool(result.get("done"))},
        "usage": zero_usage(),
    })
