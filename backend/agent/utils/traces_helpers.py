"""Helpers for trace graph building.

Low-level pure functions used by ``backend/routes/metrics/traces.py``:
- ``load_attachments`` loads attachment rows of a session.
- ``attachments_for_turn`` filters attachments by turn number.
- ``build_creator_nodes`` maps creator rows to graph nodes.
- ``build_session_nodes`` maps message rows to graph nodes.
- ``build_workflow_nodes`` maps workflow run rows to graph nodes.
- ``build_sequential_edges`` links nodes in stored order.
"""

from __future__ import annotations

import json
from typing import Any

from backend.agent.utils.queries import load_query


def _tool_names(tool_calls: Any, tname: Any) -> list[str]:
    """Extract tool names from a stored tool_calls JSON value.

    Args:
        tool_calls: Stored tool_calls value (JSON string or list).
        tname: Stored tool_name column value as fallback.

    Returns:
        List of tool names in stored order, possibly empty.
    """
    names: list[str] = []
    try:
        data = json.loads(tool_calls) if isinstance(tool_calls, str) else tool_calls
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("name"):
                    names.append(str(item["name"]))
    except Exception:
        names = []
    if not names and tname:
        names = [str(tname)]
    return names


def _assistant_parts(
    role: Any, content: Any, reasoning: Any, tool_calls: Any, tname: Any
) -> list[tuple[str, str, str, str, str, str]]:
    """Split an assistant row into one display part per step kind.

    Reasoning, assistant text and tool calls are distinct steps even
    when the provider returned them inside a single response row.

    Args:
        role: Stored role value.
        content: Stored text content.
        reasoning: Stored reasoning text.
        tool_calls: Stored tool_calls value.
        tname: Stored tool_name value.

    Returns:
        List of ``(suffix, node_type, label_name, content, reasoning,
        tool_calls)`` tuples, one per non-empty part. A row with no
        parts at all yields a single empty assistant part so no stored
        row is ever dropped.
    """
    if role != "assistant":
        return []
    has_reasoning = bool((reasoning or "").strip())
    has_text = bool((content or "").strip())
    has_calls = bool(tool_calls or tname)
    parts: list[tuple[str, str, str, str, str, str]] = []
    if has_reasoning:
        parts.append(("reasoning", "razonamiento", "Reasoning", "", (reasoning or ""), ""))
    if has_text:
        parts.append((
            "assistant",
            "mensaje",
            "Assistant",
            (content or ""),
            "",
            "",
        ))
    if has_calls:
        names = _tool_names(tool_calls, tname)
        parts.append((
            "toolcall",
            "llamada_a_tool",
            ", ".join(names) if names else "Assistant",
            "",
            "",
            (tool_calls or ""),
        ))
    if not parts:
        parts.append(("assistant", "razonamiento", "Assistant", (content or ""), (reasoning or ""), (tool_calls or "")))
    return parts


def load_attachments(conn: Any, sid: str) -> list[dict[str, Any]]:
    """Load attachment rows of a session.

    Args:
        conn: Open DB connection.
        sid: Session ID or creator ID used as session key.

    Returns:
        List of attachment dicts with id, turn_number, filename,
        file_size, mime_type and transcription.
    """
    try:
        rows = conn.execute(
            load_query("attachments/list_for_session.sql"),
            (sid,),
        ).fetchall()
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    try:
        for att in rows:
            out.append({
                "id": att[0],
                "turn_number": att[1],
                "filename": att[2],
                "file_size": att[3],
                "mime_type": att[4],
                "transcription": att[5] if len(att) > 5 else "",
            })
    except Exception:
        return []
    return out


def attachments_for_turn(atts: list[dict[str, Any]], turn: Any) -> list[dict[str, Any]]:
    """Filter attachments by turn number.

    Args:
        atts: Attachment list from :func:`load_attachments`.
        turn: Turn number to match, or None for no match.

    Returns:
        Attachments whose turn_number equals the given turn.
    """
    try:
        if turn is None:
            return []
        return [a for a in atts if a.get("turn_number") == turn]
    except Exception:
        return []


def build_creator_nodes(
    c_rows: list[Any],
    creator_atts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Map creator rows to graph nodes in stored order.

    Args:
        c_rows: Raw rows from ``metrics/traces/graph_by_creator.sql``.
        creator_atts: Attachments from :func:`load_attachments`.

    Returns:
        List of graph node dicts mirroring the exact stored rows.
    """
    nodes: list[dict[str, Any]] = []
    try:
        for r in c_rows:
            (cid, _ccid, kind, role, content, reasoning, tool_calls,
             tool_results, tname, status, msg, caller, action, item_name,
             setup, provider, model, p_tok, c_tok, tot_tok, t_time, ttft,
             c_in, c_out, c_tot, t_num, step, substep, tool_call_id,
             created) = r
            is_error = (status == "error")
            if role == "assistant":
                parts = _assistant_parts(role, content, reasoning, tool_calls, tname)
            else:
                if role == "user":
                    ntype = "usuario"
                elif role == "tool":
                    ntype = "tool_result"
                elif role in ("result", "call"):
                    ntype = "workflow"
                else:
                    ntype = "razonamiento"
                display_role = (role or kind or "call").capitalize()
                parts = [("x", ntype, display_role, content or "", reasoning or "", tool_calls or "")]
            for suffix, pntype, lname, pc, pr, ptc in parts:
                if is_error:
                    pntype = "error"
                if step is None:
                    label = f"Turn {t_num} [{lname}]"
                else:
                    label = f"Turn {t_num} - Step {step}.{substep} [{lname}]"
                # Results only ever render on result nodes and calls
                # only ever render on call nodes: each category shows
                # strictly its own data, never duplicated across nodes.
                part_results = (tool_results or "") if pntype == "tool_result" else ""
                part_calls = ptc if pntype == "llamada_a_tool" else ""
                node_id = f"creator-{cid}" if len(parts) == 1 else f"creator-{cid}-{suffix}"
                nodes.append({
                    "id": node_id,
                    "type": pntype,
                    "label": label,
                    "status": "error" if is_error else "success",
                    "timestamp": created or "0",
                    "source": "creators",
                    "details": {
                        "content": pc,
                        "reasoning": pr,
                        "tool_calls": part_calls,
                        "tool_results": part_results,
                        "tool_name": tname,
                        "tool_call_id": tool_call_id or "",
                        "caller": caller or "",
                        "action": action or "",
                        "item_name": item_name or "",
                        "setup": setup or "",
                        "kind": kind or "",
                        "provider": provider or "",
                        "model": model or "",
                        "prompt_tokens": p_tok or 0,
                        "completion_tokens": c_tok or 0,
                        "total_tokens": tot_tok or 0,
                        "total_time": t_time or 0.0,
                        "time_to_first_token": ttft or 0.0,
                        "cost_input": c_in or 0.0,
                        "cost_output": c_out or 0.0,
                        "cost_total": c_tot or 0.0,
                        "turn_number": t_num,
                        "step": step,
                        "substep": substep,
                        "message": msg or "",
                        "attachments": attachments_for_turn(creator_atts, t_num) if role == "user" else [],
                    },
                })
    except Exception:
        return nodes
    return nodes


def build_session_nodes(
    msg_rows: list[Any],
    msg_atts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Map message rows to graph nodes in stored order.

    Args:
        msg_rows: Raw rows from ``metrics/traces/graph_by_session.sql``.
        msg_atts: Attachments from :func:`load_attachments`.

    Returns:
        List of graph node dicts mirroring the exact stored rows.
    """
    nodes: list[dict[str, Any]] = []
    try:
        for r in msg_rows:
            (msg_id, role, content, reasoning, tool_calls, tool_results,
             m_status, msg_text, p_tok, c_tok, tot_tok, t_time, ttft,
             tool_call_id, tname, model, provider, c_in, c_out, c_tot,
             t_num, step, substep, ts) = r
            is_error = (m_status == "error")
            if role == "assistant":
                parts = _assistant_parts(role, content, reasoning, tool_calls, tname)
            else:
                if role == "user":
                    ntype = "usuario"
                elif role == "tool":
                    ntype = "tool_result"
                elif role in ("title", "decisor", "system"):
                    ntype = "workflow"
                else:
                    ntype = "razonamiento"
                display_role = (role or "?").capitalize()
                parts = [("x", ntype, display_role, content or "", reasoning or "", tool_calls or "")]
            for suffix, pntype, lname, pc, pr, ptc in parts:
                if is_error:
                    pntype = "error"
                if step is None:
                    label = f"Turn {t_num} [{lname}]"
                else:
                    label = f"Turn {t_num} - Step {step}.{substep} [{lname}]"
                # Results only ever render on result nodes and calls
                # only ever render on call nodes: each category shows
                # strictly its own data, never duplicated across nodes.
                part_results = (tool_results or "") if pntype == "tool_result" else ""
                part_calls = ptc if pntype == "llamada_a_tool" else ""
                node_id = f"msg-{msg_id}" if len(parts) == 1 else f"msg-{msg_id}-{suffix}"
                nodes.append({
                    "id": node_id,
                    "type": pntype,
                    "label": label,
                    "status": "error" if is_error else "success",
                    "timestamp": str(ts or ""),
                    "source": "messages",
                    "details": {
                        "content": pc,
                        "reasoning": pr,
                        "tool_calls": part_calls,
                        "tool_results": part_results,
                        "tool_name": tname or "",
                        "tool_call_id": tool_call_id or "",
                        "provider": provider or "",
                        "model": model or "",
                        "prompt_tokens": p_tok or 0,
                        "completion_tokens": c_tok or 0,
                        "total_tokens": tot_tok or 0,
                        "total_time": t_time or 0.0,
                        "time_to_first_token": ttft or 0.0,
                        "cost_input": c_in or 0.0,
                        "cost_output": c_out or 0.0,
                        "cost_total": c_tot or 0.0,
                        "turn_number": t_num,
                        "step": step,
                        "substep": substep,
                        "message": msg_text or "",
                        "attachments": attachments_for_turn(msg_atts, t_num) if role == "user" else [],
                    },
                })
    except Exception:
        return nodes
    return nodes


def build_workflow_nodes(wf_rows: list[Any]) -> list[dict[str, Any]]:
    """Map workflow run rows to graph nodes in stored order.

    Args:
        wf_rows: Raw rows from ``metrics/traces/graph_by_run.sql``.

    Returns:
        List of graph node dicts mirroring the exact stored rows.
    """
    nodes: list[dict[str, Any]] = []
    try:
        for r in wf_rows:
            (rid, run_uuid, wname, kind, attempt, w_step, w_substep,
             node_id, w_ntype, tname, status, source, inputs_json, result,
             err_text, provider, model, p_tok, c_tok, tot_tok, t_time,
             c_in, c_out, c_tot, started, finished) = r
            is_error = (status == "error" or bool(err_text))
            if kind == "tool":
                mapped = "tool_result"
            elif kind == "node" and w_ntype == "agent":
                mapped = "mensaje"
            elif kind == "node":
                mapped = "tool_result"
            elif kind in ("run", "decision", "judge", "output", "explain"):
                mapped = "workflow"
            else:
                mapped = "workflow"
            if is_error:
                mapped = "error"
            label = f"Step {w_step}.{w_substep} [{kind}]"
            if node_id:
                label = f"Step {w_step}.{w_substep} [{node_id}]"
            if attempt and attempt > 1:
                label = f"{label} (intento {attempt})"
            nodes.append({
                "id": f"wf-{rid}",
                "type": mapped,
                "label": label,
                "status": "error" if is_error else "success",
                "timestamp": started or "",
                "source": "workflow_runs",
                "details": {
                    "workflow_name": wname,
                    "run_id": run_uuid,
                    "kind": kind,
                    "attempt": attempt,
                    "step": w_step,
                    "substep": w_substep,
                    "node_id": node_id or "",
                    "node_type": w_ntype or "",
                    "tool_name": tname or "",
                    "result": result or "",
                    "error": err_text or "",
                    "provider": provider or "",
                    "model": model or "",
                    "inputs": inputs_json or "{}",
                    "prompt_tokens": p_tok or 0,
                    "completion_tokens": c_tok or 0,
                    "total_tokens": tot_tok or 0,
                    "total_time": t_time or 0.0,
                    "cost_input": c_in or 0.0,
                    "cost_output": c_out or 0.0,
                    "cost_total": c_tot or 0.0,
                    "started_at": started or "",
                    "finished_at": finished or "",
                    "source_run": source or "",
                    "attachments": [],
                },
            })
    except Exception:
        return nodes
    return nodes


def build_sequential_edges(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Link nodes sequentially in stored order.

    Args:
        nodes: Graph nodes in exact stored order.

    Returns:
        List of edge dicts linking each node to the next one.
    """
    edges: list[dict[str, Any]] = []
    try:
        for i in range(len(nodes) - 1):
            edges.append({
                "from": nodes[i]["id"],
                "to": nodes[i + 1]["id"],
                "durationMs": int((nodes[i + 1].get("details", {}).get("total_time", 0.1) or 0.1) * 1000),
            })
    except Exception:
        return edges
    return edges
