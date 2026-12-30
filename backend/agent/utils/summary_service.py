"""Session summary service.

Generates a structured summary of a session conversation through an
independent ``llm_process`` call (system = ``summary`` template, user =
full conversation), persists it in ``session_summaries`` and registers
the call everywhere the rest of the traffic is registered: ``spend``
(inside ``llm_process``), an ``external_usage`` detail row and a
``messages`` row with role ``"summary"`` so the call also appears in
traces. Nothing is deleted from ``messages``: the summary only changes
what gets loaded into the context from its turn onward.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from backend.agent.utils.db import db_transaction, get_connection
from backend.agent.utils.error_logger import log_error
from backend.agent.utils.model_resolver import resolve_context_window
from backend.agent.utils.queries import load_query
from backend.agent.utils.spend_handler import calculate_cost, record_external_detail

logger = logging.getLogger(__name__)

_SUMMARY_ROLES = ("user", "assistant", "tool", "decisor")

# Sessions with a summary call currently running (manual + auto guard).
_SUMMARIZING: set[str] = set()


def get_latest_summary(session_id: str) -> dict[str, Any] | None:
    """Return the latest summary stored for a session, if any.

    Args:
        session_id: The session identifier.

    Returns:
        The summary row as a dict, or ``None`` when the session has none.
    """
    try:
        with get_connection() as conn:
            row = conn.execute(
                load_query("summaries/latest.sql"), (session_id,)
            ).fetchone()
        return dict(row) if row is not None else None
    except Exception as e:
        log_error(str(e), source="summary_service.py:get_latest_summary")
        logger.error("Failed to load latest summary: %s", e)
        return None


def update_summary_content(session_id: str, turn_number: int, content: str) -> bool:
    """Update only the text of a stored summary (manual in-place edit).

    Spend and usage rows are left untouched: text added by hand is not
    LLM spend. Both the context row (``session_summaries``) and the
    trace row (``messages`` with role ``summary``) are updated in one
    transaction so traces and context stay in sync.

    Args:
        session_id: The session the summary belongs to.
        turn_number: Last turn covered by the summary.
        content: New summary text.

    Returns:
        True when a summary row was updated, False when none exists.

    Raises:
        Exception: Database failures propagate so callers can answer
            500 instead of masking them as not-found.
    """
    try:
        with db_transaction() as conn:
            cursor = conn.execute(
                load_query("summaries/update_content.sql"),
                (content, session_id, turn_number),
            )
            updated = cursor.rowcount > 0
            if updated:
                conn.execute(
                    load_query("messages/update_summary_content.sql"),
                    (content, session_id, turn_number),
                )
        return updated
    except Exception as e:
        log_error(str(e), source="summary_service.py:update_summary_content")
        logger.error("Failed to update summary text: %s", e)
        raise


def delete_summary(session_id: str, turn_number: int) -> bool:
    """Delete a stored summary and its trace row.

    Original messages and spend are untouched: without this summary the
    full history loads into the context again (or the previous summary
    applies when one exists).

    Args:
        session_id: The session the summary belongs to.
        turn_number: Last turn covered by the summary.

    Returns:
        True when a summary row was deleted, False when none exists.

    Raises:
        Exception: Database failures propagate so callers can answer
            500 instead of masking them as not-found.
    """
    try:
        with db_transaction() as conn:
            cursor = conn.execute(
                load_query("summaries/delete_by_session_turn.sql"),
                (session_id, turn_number),
            )
            deleted = cursor.rowcount > 0
            if deleted:
                conn.execute(
                    load_query("messages/delete_summary_trace.sql"),
                    (session_id, turn_number),
                )
        return deleted
    except Exception as e:
        log_error(str(e), source="summary_service.py:delete_summary")
        logger.error("Failed to delete summary: %s", e)
        raise


def _estimate_tokens(text: str) -> int:
    """Rough token estimate for overflow guards (about 4 chars per token)."""
    return max(1, len(text) // 4)


def _serialize_messages(messages: list[dict[str, Any]]) -> str:
    """Serialize conversation messages as plain text for the summary call."""
    lines: list[str] = []
    for msg in messages:
        role = str(msg.get("role") or "")
        content = str(msg.get("content") or "").strip()
        if role not in _SUMMARY_ROLES or not content:
            continue
        turn = msg.get("turn_number")
        lines.append(f"[turno {turn}] {role}: {content}")
    return "\n".join(lines)


def _build_last_turn_text(messages: list[dict[str, Any]], last_turn: int) -> str:
    """Build the literal last-turn block for the summary prompt.

    Includes only the user message and the final assistant answer of the
    turn (same document indexed into vector memory), without tools or
    intermediate steps.

    Args:
        messages: Messages to summarize.
        last_turn: Turn number of the last saved turn.

    Returns:
        The literal block text, or an empty string when nothing is found.
    """
    from backend.agent.utils.rag_helpers import build_turn_document, strip_media_data_urls

    user_parts: list[str] = []
    assistant_text = ""
    for msg in messages:
        try:
            if int(msg.get("turn_number") or 0) != last_turn:
                continue
        except (TypeError, ValueError):
            continue
        role = str(msg.get("role") or "")
        content = msg.get("content")
        if not isinstance(content, str):
            continue
        text = content.strip()
        if not text:
            continue
        if role == "user":
            user_parts.append(text)
        elif role == "assistant":
            assistant_text = text
    if not user_parts and not assistant_text:
        return ""
    return build_turn_document(
        "\n\n".join(user_parts),
        strip_media_data_urls(assistant_text),
    )


async def _call_summarizer(
    agent: Any,
    *,
    provider: str,
    model: str,
    system_text: str,
    user_text: str,
    max_tokens: int,
) -> dict[str, Any]:
    """Run one summarization call through ``llm_process``.

    Returns:
        The contract response dict from ``llm_process``.
    """
    return await agent.llm_process(
        model=model,
        messages=[
            {"role": "system", "content": system_text},
            {"role": "user", "content": user_text},
        ],
        temperature=0.4,
        top_p=0.84,
        max_tokens=max_tokens,
        reasoning=False,
        provider=provider,
    )


async def summarize_session(
    agent: Any,
    session_manager: Any,
    session_id: str,
    provider: str,
    model: str,
    max_tokens: int = 10000,
) -> dict[str, Any]:
    """Summarize a session, rejecting concurrent runs for the same session.

    Args:
        agent: Agent instance used for the independent ``llm_process`` call.
        session_manager: Session manager used to load/save messages.
        session_id: Session to summarize.
        provider: Provider of the session model.
        model: Model of the session.
        max_tokens: Maximum tokens allowed in the summary (internal generation cap).

    Returns:
        The result dict from :func:`_summarize_session_impl`, or an error
        when a summary for this session is already running.
    """
    if session_id in _SUMMARIZING:
        return {
            "status": "error",
            "message": "Ya hay un resumen en curso para esta sesión.",
        }
    _SUMMARIZING.add(session_id)
    try:
        return await _summarize_session_impl(
            agent, session_manager, session_id, provider, model, max_tokens
        )
    finally:
        _SUMMARIZING.discard(session_id)


async def _summarize_session_impl(
    agent: Any,
    session_manager: Any,
    session_id: str,
    provider: str,
    model: str,
    max_tokens: int,
) -> dict[str, Any]:
    """Summarize a session conversation and persist the result.

    The conversation to summarize is the previous summary (when one
    exists) plus every message after its turn. On success the summary is
    stored in ``session_summaries``, a ``messages`` row with role
    ``"summary"`` is saved for traces, and an ``external_usage`` detail
    row is recorded; ``spend`` is recorded inside ``llm_process``. No
    previous message is deleted.

    Args:
        agent: Agent instance used for the independent ``llm_process`` call.
        session_manager: Session manager used to load/save messages.
        session_id: Session to summarize.
        provider: Provider of the session model.
        model: Model of the session.
        max_tokens: Maximum tokens allowed in the summary (internal generation cap).

    Returns:
        ``{"status": "success", "summary_tokens", "prompt_tokens",
        "turn_number", "max_tokens"}`` on success, or
        ``{"status": "error", "message": ...}`` on failure.
    """
    logger.info(
        "Summarizing session %s (provider=%s model=%s max_tokens=%s)",
        session_id, provider, model, max_tokens,
    )
    try:
        raw_messages = session_manager.load_messages(session_id)
    except Exception as e:
        log_error(str(e), source="summary_service.py:summarize_session:load")
        return {"status": "error", "message": "No se pudo cargar la conversación de la sesión."}

    current_turn = 0
    for msg in raw_messages:
        try:
            current_turn = max(current_turn, int(msg.get("turn_number") or 0))
        except (TypeError, ValueError):
            continue
    if current_turn <= 0:
        return {"status": "error", "message": "La sesión no tiene mensajes para resumir."}

    prior = get_latest_summary(session_id)
    prior_turn = int(prior["turn_number"]) if prior else 0
    prior_content = str(prior["content"]) if prior else ""

    to_summarize = [
        m for m in raw_messages
        if int(m.get("turn_number") or 0) > prior_turn
        and str(m.get("role") or "") != "summary"
    ]
    # Nothing new since the last summary: re-summarizing the summary
    # itself only loses information and costs a call.
    if not to_summarize:
        return {
            "status": "error",
            "message": "La sesión ya está resumida hasta el último turno.",
        }
    conversation_text = _serialize_messages(to_summarize)
    if not conversation_text.strip():
        return {"status": "error", "message": "La sesión no tiene mensajes para resumir."}
    if prior_content:
        conversation_text = f"Resumen previo:\n{prior_content}\n\n{conversation_text}"

    last_turn = 0
    for msg in to_summarize:
        if str(msg.get("role") or "") not in ("user", "assistant"):
            continue
        try:
            last_turn = max(last_turn, int(msg.get("turn_number") or 0))
        except (TypeError, ValueError):
            continue
    last_turn_text = _build_last_turn_text(to_summarize, last_turn) if last_turn else ""

    window = resolve_context_window(provider, model)
    # The system template also occupies window space.
    system_est = _estimate_tokens(
        agent.prompt("summary", max_tokens=max_tokens, ultimo_turno=last_turn_text)
    )
    estimated_input = _estimate_tokens(conversation_text) + system_est
    effective_max = max_tokens
    if window:
        # Input budget + output budget must fit the window together.
        input_budget = min(estimated_input, max(512, window // 2))
        effective_max = max(512, min(max_tokens, window - input_budget))

    system_text = agent.prompt(
        "summary", max_tokens=effective_max, ultimo_turno=last_turn_text
    )

    # Usage of every call (partials included) lands in the records below.
    usage_totals = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "total_time": 0.0,
    }
    call_count = 0

    def _accumulate(resp: dict[str, Any]) -> None:
        nonlocal call_count
        call_count += 1
        u = resp.get("usage") or {}
        usage_totals["prompt_tokens"] += int(u.get("prompt_tokens") or 0)
        usage_totals["completion_tokens"] += int(u.get("completion_tokens") or 0)
        usage_totals["total_tokens"] += int(u.get("total_tokens") or 0)
        usage_totals["total_time"] += float(u.get("total_time") or 0.0)

    def _flush_usage() -> None:
        """Record the external detail for calls already made (error paths)."""
        if call_count == 0:
            return
        try:
            record_external_detail(
                kind="summary",
                provider=provider,
                model=model,
                units=call_count,
                duration=usage_totals["total_time"] or None,
                prompt_tokens=usage_totals["prompt_tokens"],
                completion_tokens=usage_totals["completion_tokens"],
                session_id=session_id,
                turn_number=current_turn,
                step=0,
            )
        except Exception as e:
            log_error(
                str(e),
                source="summary_service.py:summarize_session:external_detail_error",
            )

    def _chunk_lines(text: str, budget: int) -> list[str]:
        chunks: list[str] = []
        current: list[str] = []
        current_est = 0
        for line in text.splitlines():
            line_est = _estimate_tokens(line)
            if line_est > budget:
                # A single huge line (e.g. a tool result) is sliced so
                # no chunk exceeds the budget.
                if current:
                    chunks.append("\n".join(current))
                    current = []
                    current_est = 0
                step = max(1, budget * 4)
                for i in range(0, len(line), step):
                    chunks.append(line[i:i + step])
                continue
            if current and current_est + line_est > budget:
                chunks.append("\n".join(current))
                current = []
                current_est = 0
            current.append(line)
            current_est += line_est
        if current:
            chunks.append("\n".join(current))
        return chunks

    try:
        if window and estimated_input + effective_max > window:
            # Map-reduce: summarize chunks that fit, then merge level by
            # level until the joined partials fit the window too.
            budget = max(512, int((window - effective_max - system_est) * 0.9))
            texts = _chunk_lines(conversation_text, budget)
            while len(texts) > 1:
                partials: list[str] = []
                for chunk in texts:
                    part = await _call_summarizer(
                        agent, provider=provider, model=model,
                        system_text=system_text, user_text=chunk,
                        max_tokens=effective_max,
                    )
                    if not isinstance(part, dict) or part.get("status") == "error" or not str(part.get("data") or "").strip():
                        _flush_usage()
                        return {"status": "error", "message": "El modelo no pudo generar el resumen."}
                    _accumulate(part)
                    partials.append(str(part["data"]).strip())
                joined = "\n\n".join(partials)
                if _estimate_tokens(joined) + system_est + effective_max <= window:
                    texts = [joined]
                    break
                next_texts = _chunk_lines(joined, budget)
                if len(next_texts) >= len(texts):
                    # No progress: fail instead of discarding chunks.
                    _flush_usage()
                    return {"status": "error", "message": "El modelo no pudo generar el resumen."}
                texts = next_texts
            response = await _call_summarizer(
                agent, provider=provider, model=model,
                system_text=system_text, user_text=texts[0] if texts else "",
                max_tokens=effective_max,
            )
        else:
            response = await _call_summarizer(
                agent, provider=provider, model=model,
                system_text=system_text, user_text=conversation_text,
                max_tokens=effective_max,
            )
    except Exception as e:
        log_error(str(e), source="summary_service.py:summarize_session:call")
        logger.error("Summary call failed: %s", e)
        _flush_usage()
        return {"status": "error", "message": "El modelo no pudo generar el resumen."}

    if not isinstance(response, dict) or response.get("status") == "error":
        _flush_usage()
        return {"status": "error", "message": "El modelo no pudo generar el resumen."}
    summary_text = str(response.get("data") or "").strip()
    if not summary_text:
        _flush_usage()
        return {"status": "error", "message": "El modelo no pudo generar el resumen."}
    _accumulate(response)

    prompt_tokens = usage_totals["prompt_tokens"]
    completion_tokens = usage_totals["completion_tokens"]
    total_tokens = usage_totals["total_tokens"] or (prompt_tokens + completion_tokens)
    total_time = usage_totals["total_time"]
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "total_time": total_time,
    }

    try:
        cost_input, cost_output, cost_total = calculate_cost(
            provider, model, prompt_tokens, completion_tokens
        )
    except Exception:
        cost_input, cost_output, cost_total = 0.0, 0.0, 0.0

    now = datetime.now().isoformat()
    try:
        with db_transaction() as conn:
            conn.execute(
                load_query("summaries/insert.sql"),
                (
                    session_id, current_turn, summary_text,
                    prompt_tokens, completion_tokens, total_tokens, total_time,
                    model, provider, cost_input, cost_output, cost_total, now,
                ),
            )
    except Exception as e:
        log_error(str(e), source="summary_service.py:summarize_session:insert")
        logger.error("Failed to persist summary: %s", e)
        _flush_usage()
        return {"status": "error", "message": "No se pudo guardar el resumen."}

    # The summary is only kept when every save succeeds: if a later step
    # fails, whatever was already persisted is removed and the call
    # reports an error, so a failed summary never leaves partial rows.
    def _rollback_saved() -> None:
        """Undo the summary/trace rows saved so far for this turn."""
        try:
            with db_transaction() as conn:
                conn.execute(
                    load_query("messages/delete_summary_trace.sql"),
                    (session_id, current_turn),
                )
                conn.execute(
                    load_query("summaries/delete_by_session_turn.sql"),
                    (session_id, current_turn),
                )
        except Exception as rollback_error:
            log_error(
                str(rollback_error),
                source="summary_service.py:summarize_session:rollback",
            )
            logger.error("Failed to roll back summary: %s", rollback_error)

    # Trace row: traces read only messages, so the call lands there with
    # its tokens and costs like every other LLM call.
    try:
        session_manager.save_message(
            session_id,
            role="summary",
            content=summary_text,
            usage=usage,
            model=model,
            provider=provider,
            turn_number=current_turn,
            step=0,
        )
    except Exception as e:
        log_error(str(e), source="summary_service.py:summarize_session:save_message")
        logger.error("Failed to save summary trace row: %s", e)
        _rollback_saved()
        _flush_usage()
        return {"status": "error", "message": "No se pudo guardar el resumen."}

    try:
        record_external_detail(
            kind="summary",
            provider=provider,
            model=model,
            units=call_count,
            duration=total_time or None,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            session_id=session_id,
            turn_number=current_turn,
            step=0,
        )
    except Exception as e:
        log_error(str(e), source="summary_service.py:summarize_session:external_detail")
        logger.error("Failed to record summary external detail: %s", e)
        _rollback_saved()
        _flush_usage()
        return {"status": "error", "message": "No se pudo guardar el resumen."}

    return {
        "status": "success",
        "summary_tokens": completion_tokens,
        "prompt_tokens": prompt_tokens,
        "total_tokens": total_tokens,
        "total_time": total_time,
        "turn_number": current_turn,
        "max_tokens": effective_max,
    }
