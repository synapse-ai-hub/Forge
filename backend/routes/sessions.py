"""Session listing and retrieval endpoints for the chat.

Provides REST endpoints to list chat sessions, load the full message
history of a session, and delete a session. These back the frontend
sidebar that shows the conversation history.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import sqlite3
import sys

from backend.agent.utils.error_logger import log_error
from backend.agent.utils.db import db_transaction, get_connection
from backend.agent.utils.queries import load_query
from backend.agent.permissions import get_agent_parameters, get_agent_prompt
from backend.agent.session_config import SessionChatConfig, default_chat_config
from backend.agent.utils.media_content import extract_media_blocks
from backend.agent.utils.rag_sources import collect_turn_rag_sources

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

# ---------------------------------------------------------------------------
# Ensure the project root is in sys.path so absolute imports (backend.*)
# resolve correctly regardless of how the file is invoked.
# sessions.py is at backend/routes/ -> need 3 dirname() calls to reach root.
# ---------------------------------------------------------------------------
_current_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.dirname(os.path.dirname(_current_dir))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from backend.agent.loop.constants import BLOCKED_USER_TEXT
from backend.instances import session_manager
from backend.agent.utils.contract import (
    make_error_response,
    make_success_response,
    validate_response,
    zero_usage,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["sessions"])
_BYTE_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def _attachment_response(request: Request, row: sqlite3.Row) -> Response:
    """Return an attachment response with byte-range support for media seeking.

    Args:
        request: Incoming request, including an optional ``Range`` header.
        row: Attachment row containing name, content, and MIME type.

    Returns:
        A full ``200`` response, partial ``206`` response, or ``416`` response
        when the requested range is invalid.
    """
    data = bytes(row["content"])
    name = (row["file_name"] or "archivo").replace('"', "").replace("\r", "").replace("\n", "")
    media_type = row["mime_type"] or mimetypes.guess_type(name)[0]
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{name}"',
    }
    range_header = request.headers.get("range")
    if range_header is None:
        return Response(
            content=data,
            media_type=media_type or "application/octet-stream",
            headers=headers,
        )

    match = _BYTE_RANGE_RE.fullmatch(range_header.strip())
    total_size = len(data)
    if match is None or total_size == 0:
        return Response(
            status_code=416,
            headers={**headers, "Content-Range": f"bytes */{total_size}"},
        )

    start_text, end_text = match.groups()
    if not start_text:
        suffix_size = int(end_text or "0")
        if suffix_size <= 0:
            return Response(
                status_code=416,
                headers={**headers, "Content-Range": f"bytes */{total_size}"},
            )
        start = max(total_size - suffix_size, 0)
        end = total_size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else total_size - 1

    if start >= total_size or end < start:
        return Response(
            status_code=416,
            headers={**headers, "Content-Range": f"bytes */{total_size}"},
        )

    end = min(end, total_size - 1)
    return Response(
        content=data[start : end + 1],
        status_code=206,
        media_type=media_type or "application/octet-stream",
        headers={
            **headers,
            "Content-Range": f"bytes {start}-{end}/{total_size}",
        },
    )


def _fetch_attachments(session_id: str) -> dict[int, list[dict]]:
    """Fetch attachment metadata needed to restore media previews.

    Args:
        session_id: Session identifier.

    Returns:
        Dict mapping turn_number to attachment metadata dictionaries.
    """
    try:
        with get_connection() as conn:
            rows = conn.execute(
                load_query("attachments/list_for_session.sql"),
                (session_id,),
            ).fetchall()

        attachments: dict[int, list[dict]] = {}
        for row in rows:
            tn = row["turn_number"]
            mime_type = row["mime_type"]
            if (
                not mime_type
                and row["transcription"] is not None
                and str(row["file_name"]).lower().endswith(".mp4")
            ):
                mime_type = "audio/mp4"
            if not mime_type:
                mime_type = mimetypes.guess_type(row["file_name"])[0]
            attachments.setdefault(tn, []).append(
                {
                    "id": row["id"],
                    "name": row["file_name"],
                    "size": row["size"],
                    "mime_type": mime_type,
                }
            )
        return attachments
    except Exception as exc:
        log_error(str(exc), source="sessions.py:_fetch_attachments")
        logger.warning("Failed to fetch attachments for session %s: %s", session_id, exc)
        return {}


@router.get("/sessions/titles")
async def list_titles() -> dict:
    """Return all existing session titles.

    Returns:
        A contract response with ``data`` containing the list of titles.
    """
    if session_manager is None:
        return make_error_response(message="Session manager no disponible")
    try:
        titles = session_manager.get_all_titles()
        return validate_response(
            make_success_response(
                message="Títulos obtenidos",
                data=titles,
                usage=zero_usage(),
            )
        )
    except Exception as exc:
        log_error(str(exc), source="sessions.py:list_titles")
        logger.exception("Error listing titles: %s", exc)
        return make_error_response(message="Error al obtener los títulos")


@router.get("/sessions")
async def list_sessions() -> dict:
    """Return all chat sessions ordered by most recent activity.

    Returns:
        A contract response with ``data`` containing the list of sessions.
    """
    if session_manager is None:
        return make_error_response(message="Session manager no disponible")
    try:
        sessions = session_manager.list_sessions()
        return validate_response(
            make_success_response(
                message="Sesiones obtenidas",
                data=sessions,
                usage=zero_usage(),
            )
        )
    except Exception as exc:
        log_error(str(exc), source="sessions.py:list_sessions")
        logger.exception("Error listing sessions: %s", exc)
        return make_error_response(message="Error al obtener las sesiones")


def _build_blocks(messages: list[dict]) -> list[dict] | None:
    """Build ordered blocks from assistant + tool messages in one turn.

    Each step produces a text block (if the LLM wrote something) followed
    by one tool block per tool call. The tool result is matched to the
    first unmatched tool block, preferring tool_call_id when available
    and falling back to name match in emission order.

    Args:
        messages: All messages in a turn, ordered by ``(turn_number, step, id)``.

    Returns:
        A list of ``{"type","content"}`` / ``{"type","name","args","result"}``
        dicts, or ``None`` if the list is empty.
    """
    blocks: list[dict] = []
    for msg in messages:
        role = msg.get("role")
        if role == "assistant":
            # Reasoning block (si existe) — va ANTES del texto/tools porque en streaming
            # el LLM razona antes de responder
            reasoning = msg.get("reasoning")
            if reasoning and reasoning != "no mostrado":
                blocks.append({"type": "reasoning", "content": reasoning})
            content = msg.get("content") or ""
            if content:
                blocks.extend(extract_media_blocks(content))
            tool_calls = msg.get("tool_calls")
            if tool_calls:
                for tc in tool_calls:
                    name = tc.get("name", "")
                    args = tc.get("args", tc.get("function", {}).get("arguments", {}))
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except (json.JSONDecodeError, TypeError):
                            args = {"raw": args}
                    if not isinstance(args, dict):
                        args = {"raw": str(args)}
                    blocks.append({
                        "type": "tool",
                        "name": name,
                        "args": args,
                        "result": None,
                        "tool_call_id": tc.get("id", "") or tc.get("tool_call_id", ""),
                    })
        elif role == "tool":
            tool_name = msg.get("tool_name", "")
            tool_call_id = msg.get("tool_call_id", "")
            raw_content = msg.get("content") or ""
            parsed: str | dict = raw_content
            try:
                parsed = json.loads(raw_content) if raw_content else ""
            except (json.JSONDecodeError, TypeError):
                parsed = raw_content
            matched = False
            if tool_call_id:
                for b in blocks:
                    if b["type"] == "tool" and b.get("result") is None and b.get("tool_call_id") == tool_call_id:
                        b["result"] = parsed
                        matched = True
                        break
            if not matched:
                # Match to first unmatched tool block with same name (emission order)
                for b in blocks:
                    if b["type"] == "tool" and b["name"] == tool_name and b.get("result") is None:
                        b["result"] = parsed
                        matched = True
                        break
            if not matched:
                # Provider without ids/names: first pending block in order
                for b in blocks:
                    if b["type"] == "tool" and b.get("result") is None:
                        b["result"] = parsed
                        break

    # Fallback: fill remaining None results from assistant's tool_results
    for msg in messages:
        if msg.get("role") == "assistant" and msg.get("tool_results"):
            trs = msg["tool_results"]
            if isinstance(trs, str):
                try:
                    trs = json.loads(trs)
                except (json.JSONDecodeError, TypeError):
                    continue
            for tr in trs:
                if not isinstance(tr, dict):
                    continue
                tr_id = tr.get("tool_call_id", "")
                tr_name = tr.get("tool_name", tr.get("name", ""))
                tr_result = tr.get("result", "")
                placed = False
                if tr_id:
                    for b in blocks:
                        if b["type"] == "tool" and b.get("result") is None and b.get("tool_call_id") == tr_id:
                            b["result"] = tr_result
                            placed = True
                            break
                if not placed and tr_name:
                    for b in blocks:
                        if b["type"] == "tool" and b.get("result") is None and b.get("name") == tr_name:
                            b["result"] = tr_result
                            placed = True
                            break
                if not placed:
                    for b in blocks:
                        if b["type"] == "tool" and b.get("result") is None:
                            b["result"] = tr_result
                            break

    return blocks if blocks else None


@router.get("/sessions/{session_id}")
async def get_session(session_id: str) -> dict:
    """Return the full message history of a session.

    Messages are grouped by turn. Each **assistant turn** is collapsed
    into a single message with an ordered ``blocks`` array that preserves
    the exact order of text and tool invocations.

    Args:
        session_id: The session identifier.

    Returns:
        A contract response with ``data`` containing the session id and
        the list of messages.
    """
    if session_manager is None:
        return make_error_response(message="Session manager no disponible")
    try:
        raw_messages = session_manager.load_messages(session_id)
        # When the session has a summary, the gauge reflects the summary
        # plus the turns after it; earlier turns stay in DB (traces and
        # metrics) but no longer fill the context window.
        from backend.agent.utils.summary_service import get_latest_summary

        summary_row = get_latest_summary(session_id)
        summary_turn = None
        if summary_row and summary_row.get("turn_number") is not None:
            try:
                summary_turn = int(summary_row["turn_number"])
            except (TypeError, ValueError):
                summary_turn = None
        gauge_messages = raw_messages
        if summary_turn is not None:
            gauge_messages = [
                m for m in raw_messages
                if int(m.get("turn_number") or 0) > summary_turn
            ]
        # "Tokens used" = the current prompt size (the last assistant message's
        # prompt_tokens), which is what fills the context window. Summing would
        # double-count the conversation history across turns.
        prompt_tokens = max(
            (int(m.get("prompt_tokens") or 0) for m in gauge_messages),
            default=0,
        )
        total_tokens = max(
            (int(m.get("total_tokens") or 0) for m in gauge_messages),
            default=0,
        )
        if summary_turn is not None and not gauge_messages:
            prompt_tokens = int(summary_row.get("completion_tokens") or 0)
            total_tokens = int(summary_row.get("total_tokens") or 0)
        metadata = session_manager.get_session_metadata(session_id)
        raw_chat_config = metadata.get("chat_config")
        try:
            chat_config = SessionChatConfig.model_validate(
                raw_chat_config if raw_chat_config is not None else default_chat_config()
            )
        except Exception as exc:
            log_error(str(exc), source="sessions.py:get_session:chat_config")
            return make_error_response(message="La configuración de la sesión es inválida.")

        model = chat_config.model.model
        provider = chat_config.model.provider
        if chat_config.target.type == "agent" and chat_config.target.name:
            params_result = get_agent_parameters(chat_config.target.name)
            if params_result.get("status") == "success":
                try:
                    agent_parameters = json.loads(params_result.get("data", "{}"))
                except (json.JSONDecodeError, TypeError) as exc:
                    log_error(str(exc), source="sessions.py:get_session:agent_parameters")
                    agent_parameters = {}
                model = agent_parameters.get("model") or model
                provider = agent_parameters.get("provider") or provider
        try:
            if provider.strip().upper() == "LOCAL":
                from backend.agent.utils.model_resolver import get_ollama_context_window

                context_window = get_ollama_context_window(model)
            else:
                from backend.agent.utils.model_catalog import get_context_window

                context_window = get_context_window(provider, model)
        except Exception as exc:
            log_error(str(exc), source="sessions.py:get_session:context_window")
            context_window = None
        percent = round((prompt_tokens / context_window) * 100, 2) if context_window else None
        # Turn counts for the gauge: with a summary, every covered turn
        # collapses into one single total turn; loaded mirrors
        # build_initial_messages, where the summary counts as one more
        # turn and only the last max_turns units are loaded.
        all_turns = sorted({
            int(m["turn_number"])
            for m in raw_messages
            if m.get("turn_number") is not None
        })
        has_summary = bool(
            summary_row and str(summary_row.get("content") or "").strip()
        )
        if has_summary:
            effective_summary_turn = summary_turn if summary_turn is not None else 0
            post_summary_turns = [t for t in all_turns if t > effective_summary_turn]
            # Covered turns collapse into the summary: one single total turn.
            total_turns = 1 + len(post_summary_turns)
        else:
            post_summary_turns = all_turns
            total_turns = len(all_turns)
        context_units = len(post_summary_turns) + (1 if has_summary else 0)
        max_turns = chat_config.context_window.max_turns
        loaded_turns = (
            context_units if max_turns <= 0 else min(max_turns, context_units)
        )
        # Fetch attachments for this session
        attachments = _fetch_attachments(session_id)
        # Group by turn_number
        turns: dict[int, list[dict]] = {}
        for msg in raw_messages:
            tn = msg.get("turn_number") or 0
            turns.setdefault(tn, []).append(msg)

        mapped: list[dict] = []
        for tn in sorted(turns.keys()):
            turn_msgs = turns[tn]

            user_msgs = [m for m in turn_msgs if m.get("role") == "user"]
            non_user = [m for m in turn_msgs if m.get("role") != "user"]

            # The loop marks the answer to a guardrail-blocked message with
            # ``message="blocked"``; its user message is shown as the fixed text.
            blocked = any(
                m.get("role") == "assistant" and m.get("message") == "blocked"
                for m in non_user
            )

            for um in user_msgs:
                content = BLOCKED_USER_TEXT if blocked else (um.get("content") or "")
                if not blocked:
                    for attachment in attachments.get(tn, []):
                        if not str(attachment.get("mime_type") or "").lower().startswith("audio/"):
                            continue
                        marker = f"Transcripción de audio ({attachment.get('name', '')}):"
                        marker_index = content.find(marker)
                        if marker_index >= 0:
                            content = content[:marker_index].rstrip()
                mapped.append({
                    "id": f"msg-{um.get('id')}",
                    "type": "user",
                    "content": content,
                    "blocked": blocked,
                    "turn_number": tn,
                    "files": attachments.get(tn, []),
                })

            if non_user:
                blocks = _build_blocks(non_user)
                if blocks:
                    # Acumular reasoning de todos los mensajes assistant del turno
                    # (puede haber reasoning en step de tool_calls y en step final)
                    reasoning_parts = [
                        m["reasoning"] for m in non_user
                        if m.get("role") == "assistant" and m.get("reasoning")
                        and m.get("reasoning") != "no mostrado"
                    ]
                    turn_reasoning = "\n\n".join(reasoning_parts) if reasoning_parts else None
                    # SPEC-3: turn-level RAG sources, rebuilt from the
                    # already-persisted ``rag`` tool contracts (no migration).
                    # Mirrors the per-turn ``files`` list on user messages.
                    try:
                        stored_results: list[dict] = []
                        for m in non_user:
                            try:
                                trs = m.get("tool_results")
                                if isinstance(trs, str):
                                    trs = json.loads(trs)
                                if isinstance(trs, list):
                                    stored_results.extend(
                                        [t for t in trs if isinstance(t, dict)]
                                    )
                            except Exception:
                                continue
                        for b in blocks:
                            try:
                                if (
                                    isinstance(b, dict)
                                    and b.get("type") == "tool"
                                    and b.get("name") in ("rag", "search_help", "search_memory")
                                    and isinstance(b.get("result"), dict)
                                ):
                                    stored_results.append({
                                        "tool_name": b.get("name"),
                                        "result": b.get("result"),
                                    })
                            except Exception:
                                continue
                        turn_sources = collect_turn_rag_sources(stored_results)
                    except Exception:
                        turn_sources = []
                    mapped.append({
                        "id": f"turn-{tn}",
                        "type": "assistant",
                        "content": "",  # blocks replace flat content
                        "blocks": blocks,
                        "reasoning": turn_reasoning,
                        "turn_number": tn,
                        "sources": turn_sources,
                    })

        return validate_response(
            make_success_response(
                message="Mensajes obtenidos",
                data={
                    "session_id": session_id,
                    "messages": mapped,
                    "summary": (
                        {
                            "turn_number": summary_turn,
                            "content": summary_row.get("content"),
                            "completion_tokens": summary_row.get("completion_tokens"),
                            "total_tokens": summary_row.get("total_tokens"),
                            "created_at": summary_row.get("created_at"),
                        }
                        if summary_row
                        else None
                    ),
                    "chat_config": chat_config.model_dump(mode="json"),
                    "context": {
                        "context_window": context_window,
                        "prompt_tokens": prompt_tokens,
                        "total_tokens": total_tokens,
                        "percent": percent,
                        "total_turns": total_turns,
                        "loaded_turns": loaded_turns,
                    },
                },
                usage=zero_usage(),
            )
        )
    except Exception as exc:
        log_error(str(exc), source="sessions.py:get_session")
        logger.exception("Error loading session %s: %s", session_id, exc)
        return make_error_response(message="Error al obtener la sesión")


@router.post("/sessions/{session_id}/summary")
async def summarize_session(session_id: str) -> dict:
    """Generate or refresh the summary of a session on demand.

    Uses the session model. The summary replaces the loaded history
    from its turn onward; the original messages stay in DB for traces
    and metrics.

    Args:
        session_id: The session identifier.

    Returns:
        A contract response with the summary token usage, or an error
        when the session has nothing to summarize or the model fails.
    """
    if session_manager is None:
        return validate_response(
            make_error_response(message="Session manager no disponible")
        )
    try:
        from backend.agent.utils.chat_helpers import read_chat_config
        from backend.agent.utils.summary_service import (
            summarize_session as run_summary,
        )
        from backend.instances import agent

        chat_config = read_chat_config(session_id, None)
        # Same effective model the loop uses: the target agent's
        # frontmatter provider/model win over the session model.
        provider = chat_config.model.provider
        model = chat_config.model.model
        if chat_config.target.type == "agent" and chat_config.target.name:
            try:
                import json as _json

                from backend.agent.permissions import get_agent_parameters

                params_resp = get_agent_parameters(chat_config.target.name)
                params = _json.loads(params_resp.get("data") or "{}")
                if params.get("provider"):
                    provider = params["provider"]
                if params.get("model"):
                    model = params["model"]
            except Exception as exc:
                log_error(
                    str(exc),
                    source="sessions.py:summarize_session:agent_params",
                )
        result = await run_summary(
            agent,
            session_manager,
            session_id,
            provider,
            model,
        )
        if result.get("status") != "success":
            return validate_response(
                make_error_response(
                    message=str(result.get("message") or "No se pudo generar el resumen.")
                )
            )
        return validate_response(
            make_success_response(
                message="Resumen generado",
                data={
                    "summary_tokens": result.get("summary_tokens"),
                    "prompt_tokens": result.get("prompt_tokens"),
                    "total_tokens": result.get("total_tokens"),
                    "turn_number": result.get("turn_number"),
                    "max_tokens": result.get("max_tokens"),
                },
                usage=zero_usage(),
            )
        )
    except Exception as exc:
        log_error(str(exc), source="sessions.py:summarize_session")
        logger.exception("Error summarizing session %s: %s", session_id, exc)
        return validate_response(
            make_error_response(message="Error al generar el resumen")
        )


@router.put("/sessions/{session_id}/summary/{turn_number}")
async def update_summary_content(
    session_id: str, turn_number: int, request: Request
) -> dict:
    """Update only the text of a stored summary (manual in-place edit).

    Spend and usage are never touched: text added by hand is not LLM
    spend. Both the context row and the trace row are updated.

    Args:
        session_id: The session the summary belongs to.
        turn_number: Last turn covered by the summary.
        request: JSON body with the new ``content`` text.

    Returns:
        A contract response with the updated summary, or an error when
        the content is empty or the summary does not exist.
    """
    if session_manager is None:
        return validate_response(
            make_error_response(message="Session manager no disponible")
        )
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, str) or not content.strip():
        return JSONResponse(
            status_code=422,
            content=validate_response(
                make_error_response(message="El resumen no puede quedar vacío.")
            ),
        )
    try:
        from backend.agent.utils.summary_service import (
            update_summary_content as run_update,
        )

        if not run_update(session_id, turn_number, content):
            return JSONResponse(
                status_code=404,
                content=validate_response(
                    make_error_response(message="Resumen no encontrado.")
                ),
            )
        return validate_response(
            make_success_response(
                message="Resumen actualizado",
                data={"turn_number": turn_number, "content": content},
                usage=zero_usage(),
            )
        )
    except Exception as exc:
        log_error(str(exc), source="sessions.py:update_summary_content")
        logger.exception(
            "Error updating summary %s turn %s: %s", session_id, turn_number, exc
        )
        return JSONResponse(
            status_code=500,
            content=validate_response(
                make_error_response(message="Error al guardar el resumen.")
            ),
        )


@router.delete("/sessions/{session_id}/summary/{turn_number}")
async def remove_summary(session_id: str, turn_number: int) -> dict:
    """Delete a stored summary and its trace row.

    Original messages and spend are untouched: without this summary the
    full history loads into the context again (or the previous summary
    applies when one exists).

    Args:
        session_id: The session the summary belongs to.
        turn_number: Last turn covered by the summary.

    Returns:
        A contract response confirming the deletion, or an error when
        the summary does not exist.
    """
    if session_manager is None:
        return validate_response(
            make_error_response(message="Session manager no disponible")
        )
    try:
        from backend.agent.utils.summary_service import (
            delete_summary as run_delete,
        )

        if not run_delete(session_id, turn_number):
            return JSONResponse(
                status_code=404,
                content=validate_response(
                    make_error_response(message="Resumen no encontrado.")
                ),
            )
        return validate_response(
            make_success_response(
                message="Resumen eliminado",
                data={"turn_number": turn_number, "deleted": True},
                usage=zero_usage(),
            )
        )
    except Exception as exc:
        log_error(str(exc), source="sessions.py:remove_summary")
        logger.exception(
            "Error deleting summary %s turn %s: %s", session_id, turn_number, exc
        )
        return JSONResponse(
            status_code=500,
            content=validate_response(
                make_error_response(message="Error al eliminar el resumen.")
            ),
        )


@router.put("/sessions/{session_id}/config")
async def update_session_config(session_id: str, chat_config: SessionChatConfig) -> dict:
    """Persist the chat configuration owned by a session.

    Args:
        session_id: The session identifier.
        chat_config: The validated session configuration.

    Returns:
        A contract response describing the update result.
    """
    if session_manager is None:
        return make_error_response(message="Session manager no disponible")
    if chat_config.target.type == "agent":
        if not chat_config.target.name:
            return JSONResponse(
                status_code=422,
                content=make_error_response(message="El agente seleccionado no es válido."),
            )
        prompt_result = get_agent_prompt(chat_config.target.name)
        if prompt_result.get("status") != "success":
            return JSONResponse(
                status_code=422,
                content=make_error_response(message="El agente seleccionado no existe."),
            )

    try:
        result = session_manager.update_session_chat_config(
            session_id,
            chat_config.model_dump(mode="json"),
        )
        if result.get("status") == "success":
            return result
        if "not found" in str(result.get("message", "")).lower():
            return JSONResponse(status_code=404, content=result)
        return JSONResponse(status_code=500, content=result)
    except Exception as exc:
        log_error(str(exc), source="sessions.py:update_session_config")
        logger.exception("Error updating session configuration %s: %s", session_id, exc)
        return JSONResponse(
            status_code=500,
            content=make_error_response(message="Error al guardar la configuración de sesión."),
        )


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str) -> dict:
    """Delete a session and all its messages.

    Args:
        session_id: The session identifier to remove.

    Returns:
        A contract response indicating success or failure.
    """
    if session_manager is None:
        return make_error_response(message="Session manager no disponible")
    try:
        result = session_manager.delete_session(session_id)
        return validate_response(result)
    except Exception as exc:
        log_error(str(exc), source="sessions.py:delete_session")
        logger.exception("Error deleting session %s: %s", session_id, exc)
        return make_error_response(message="Error al eliminar la sesión")


@router.get("/sessions/{session_id}/attachments/by-name/{file_name}")
async def open_attachment_by_name(
    session_id: str,
    file_name: str,
    request: Request,
):
    """Open the latest binary with this name, without requiring turn.

    Lets just-sent messages (optimistic UI without turn yet) open the file.

    Args:
        session_id: Session (or creator_id) that owns the file.
        file_name: Original file name.
        request: Incoming request with an optional byte range.

    Returns:
        The file bytes inline, or 404 when missing.
    """
    try:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT file_name, content, mime_type FROM attachments WHERE session_id = ? AND file_name = ? ORDER BY id DESC LIMIT 1",
                (session_id, file_name),
            ).fetchone()
        if row is None or row["content"] is None:
            return JSONResponse(
                status_code=404,
                content=validate_response(make_error_response(message="Archivo no encontrado", usage=zero_usage())),
            )
        return _attachment_response(request, row)
    except Exception as exc:
        log_error(str(exc), source="sessions.py:open_attachment_by_name")
        logger.exception("Error opening attachment %s: %s", file_name, exc)
        return JSONResponse(
            status_code=500,
            content=validate_response(make_error_response(message="Error al abrir el archivo", usage=zero_usage())),
        )


@router.get("/sessions/{session_id}/attachments/by-id/{attachment_id}")
async def open_attachment_by_id(
    session_id: str,
    attachment_id: int,
    request: Request,
):
    """Open an attachment by its unique database id.

    Args:
        session_id: Session that owns the file.
        attachment_id: Attachment row identifier.
        request: Incoming request with an optional byte range.

    Returns:
        The file bytes inline, or 404 when missing.
    """
    try:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT file_name, content, mime_type FROM attachments WHERE session_id = ? AND id = ?",
                (session_id, attachment_id),
            ).fetchone()
        if row is None or row["content"] is None:
            return JSONResponse(
                status_code=404,
                content=validate_response(make_error_response(message="Archivo no encontrado", usage=zero_usage())),
            )
        return _attachment_response(request, row)
    except Exception as exc:
        log_error(str(exc), source="sessions.py:open_attachment_by_id")
        logger.exception("Error opening attachment with id %s.", attachment_id)
        return JSONResponse(
            status_code=500,
            content=validate_response(make_error_response(message="Error al abrir el archivo", usage=zero_usage())),
        )


@router.get("/sessions/{session_id}/attachments/{turn_number}/{file_name}")
async def download_attachment(
    session_id: str,
    turn_number: int,
    file_name: str,
    request: Request,
):
    """Open the binary of a file attached to a chat turn inline.

    Args:
        session_id: Session (or creator_id) that owns the file.
        turn_number: Turn the file was attached to.
        file_name: Original file name.
        request: Incoming request with an optional byte range.

    Returns:
        The file bytes inline, or 404 when missing.
    """
    try:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT file_name, content, mime_type FROM attachments WHERE session_id = ? AND turn_number = ? AND file_name = ? ORDER BY id DESC LIMIT 1",
                (session_id, int(turn_number), file_name),
            ).fetchone()
        if row is None or row["content"] is None:
            return JSONResponse(
                status_code=404,
                content=validate_response(make_error_response(message="Archivo no encontrado", usage=zero_usage())),
            )
        return _attachment_response(request, row)
    except Exception as exc:
        log_error(str(exc), source="sessions.py:download_attachment")
        logger.exception("Error downloading attachment %s: %s", file_name, exc)
        return JSONResponse(
            status_code=500,
            content=validate_response(make_error_response(message="Error al descargar el archivo", usage=zero_usage())),
        )


