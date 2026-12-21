"""Helpers for the session routes: attachments and message blocks.

These functions back the endpoints in ``backend/routes/sessions.py``:
byte-range attachment responses, attachment metadata fetching and
ordered block building from turn messages.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import re
import sqlite3

from fastapi import Request
from fastapi.responses import Response

from backend.agent.utils.db import get_connection
from backend.agent.utils.error_logger import log_error
from backend.agent.utils.media_content import extract_media_blocks
from backend.agent.utils.queries import load_query

logger = logging.getLogger(__name__)

_BYTE_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def attachment_response(request: Request, row: sqlite3.Row) -> Response:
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


def fetch_attachments(session_id: str) -> dict[int, list[dict]]:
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
        log_error(str(exc), source="sessions_helpers.py:fetch_attachments")
        logger.warning("Failed to fetch attachments for session %s: %s", session_id, exc)
        return {}


def build_blocks(messages: list[dict]) -> list[dict] | None:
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
