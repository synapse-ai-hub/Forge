"""Helpers for trace graph building.

Low-level pure functions used by ``backend/routes/metrics/traces.py``:
- ``load_attachments`` loads attachment rows of a session.
- ``attachments_for_turn`` filters attachments by turn number.
- ``build_creator_nodes`` maps creator rows to graph nodes.
- ``build_session_nodes`` maps message rows to graph nodes.
- ``build_workflow_nodes`` maps workflow run rows to graph nodes.
- ``build_grouped_edges`` links nodes by (turn, step) group: nodes of
  the same step that carry different substeps are parallel siblings
  (fan-out from the call node, fan-in to the next step), never a chain.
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


def _unwrap_tool_output(content: Any) -> str:
    """Remove the ``<tool_output>`` wrapper stored around tool payloads.

    The loop persists tool rows as
    ``<tool_output name="x">\\n<payload>\\n</tool_output>``; only the
    payload matters when deciding whether the result adds information.

    Args:
        content: Stored tool row content.

    Returns:
        The unwrapped payload stripped of surrounding whitespace.
    """
    try:
        text = content if isinstance(content, str) else ("" if content is None else str(content))
        lines = text.splitlines()
        if lines and lines[0].lstrip().startswith("<tool_output"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "</tool_output>":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    except Exception:
        try:
            return str(content or "").strip()
        except Exception:
            return ""


def _iter_leaves(value: Any) -> Any:
    """Yield every scalar leaf of nested dicts/lists.

    Args:
        value: Parsed JSON value.

    Returns:
        Generator of leaf values.
    """
    if isinstance(value, dict):
        for v in value.values():
            yield from _iter_leaves(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _iter_leaves(v)
    else:
        yield value


def _find_call_args(tool_calls: Any, tool_call_id: Any, tool_name: Any) -> tuple[Any, str]:
    """Locate the args of one call inside a stored tool_calls JSON list.

    Args:
        tool_calls: Stored tool_calls value (JSON string or list).
        tool_call_id: Tool call id to match, if any.
        tool_name: Tool name to match as fallback.

    Returns:
        Tuple of (args dict or None, raw tool_calls text as fallback).
    """
    raw = tool_calls if isinstance(tool_calls, str) else ""
    if not raw:
        try:
            raw = json.dumps(tool_calls, ensure_ascii=False)
        except Exception:
            raw = ""
    try:
        data = json.loads(raw) if raw else None
    except Exception:
        data = None
    items = data if isinstance(data, list) else []
    chosen: Any = None
    try:
        for item in items:
            if isinstance(item, dict) and tool_call_id and item.get("id") == tool_call_id:
                chosen = item.get("args")
                break
        if chosen is None:
            for item in items:
                if isinstance(item, dict) and tool_name and item.get("name") == tool_name:
                    chosen = item.get("args")
                    break
        if chosen is None and len(items) == 1 and isinstance(items[0], dict):
            chosen = items[0].get("args")
    except Exception:
        chosen = None
    return chosen, raw


def _payload_is_echo(payload: str, args: Any, raw_calls: str) -> bool:
    """Decide whether a tool result only echoes the call arguments.

    Collapse rule: empty payloads, empty containers and payloads whose
    every leaf value already appears inside the call arguments carry no
    new information (e.g. write/edit returning ``{"file_path": ...}``).
    Anything else (read returning file content, skill returning
    SKILL.md, error messages) keeps its own node.

    Args:
        payload: Unwrapped tool result payload.
        args: Args dict of the matching call, or None.
        raw_calls: Raw tool_calls text used as fallback haystack.

    Returns:
        True when the result adds nothing over the call arguments.
    """
    try:
        text = (payload or "").strip()
        if not text:
            return True
        try:
            data = json.loads(text)
        except Exception:
            data = None
        if data is None:
            # Plain-text payload: a short string ("a", "ok", "1") is a
            # substring of almost any args dump, so substring alone would
            # wrongly collapse informative results. Require equality with
            # an argument value, or a minimum length for substring match.
            if isinstance(args, (dict, list)):
                arg_leaves = [str(a) for a in _iter_leaves(args)]
            elif args is not None:
                arg_leaves = [str(args)]
            else:
                arg_leaves = []
            if text in arg_leaves:
                return True
            if len(text) < 4:
                return False
            try:
                hay = json.dumps(args, ensure_ascii=False) if args is not None else (raw_calls or "")
            except Exception:
                hay = raw_calls or ""
            return bool(hay) and text in hay
        leaves = [leaf for leaf in _iter_leaves(data)]
        if not leaves:
            return True
        if isinstance(args, (dict, list)):
            haystacks = [str(a) for a in _iter_leaves(args)]
        elif args is not None:
            haystacks = [str(args)]
        else:
            haystacks = [raw_calls or ""]
        for leaf in leaves:
            if isinstance(leaf, str) and leaf == "":
                continue
            needle = str(leaf)
            if not needle:
                continue
            if not any(needle in hay for hay in haystacks):
                return False
        return True
    except Exception:
        return False


def _find_call_node(nodes: list[dict[str, Any]], turn: Any, step: Any) -> dict[str, Any] | None:
    """Return the most recent ``llamada_a_tool`` node of a turn/step.

    Args:
        nodes: Graph nodes built so far, in stored order.
        turn: Turn number to match.
        step: Step number to match.

    Returns:
        The matching call node dict, or None when absent.
    """
    try:
        for node in reversed(nodes):
            if not isinstance(node, dict):
                continue
            details = node.get("details", {})
            if not isinstance(details, dict):
                continue
            if (
                node.get("type") == "llamada_a_tool"
                and details.get("turn_number") == turn
                and details.get("step") == step
            ):
                return node
    except Exception:
        return None
    return None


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
                if role == "tool" and tname:
                    display_role = str(tname)
                parts = [("x", ntype, display_role, content or "", reasoning or "", tool_calls or "")]
            for part_index, (suffix, pntype, lname, pc, pr, ptc) in enumerate(parts):
                if is_error:
                    pntype = "error"
                # Echo results collapse into their call node: a tool_result
                # that only repeats the call arguments (write/edit returning
                # {"file_path": ...}) adds no information, so it is dropped
                # and its status is propagated to the call node, which
                # already carries the args and the outcome. Results with new
                # content (read, skill) and errors keep their own node; on
                # error the call node is also marked so the state is visible
                # on both steps.
                if role == "tool":
                    call_node = _find_call_node(nodes, t_num, step)
                    if call_node is not None:
                        if is_error:
                            call_node["status"] = "error"
                            if msg:
                                call_node["details"]["message"] = msg
                        else:
                            c_args, c_raw = _find_call_args(
                                call_node["details"].get("tool_calls"),
                                tool_call_id,
                                tname,
                            )
                            if _payload_is_echo(_unwrap_tool_output(pc), c_args, c_raw):
                                # Never downgrade: an echo arriving after an
                                # error on the same turn/step must not hide it.
                                if call_node.get("status") != "error":
                                    call_node["status"] = "success"
                                if msg:
                                    call_node["details"]["message"] = msg
                                continue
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
                        # One stored row split into parts (reasoning /
                        # text / tool call) is a single LLM call: its
                        # usage belongs to the first part only, never
                        # duplicated onto every part.
                        "prompt_tokens": (p_tok or 0) if part_index == 0 else 0,
                        "completion_tokens": (c_tok or 0) if part_index == 0 else 0,
                        "total_tokens": (tot_tok or 0) if part_index == 0 else 0,
                        "total_time": (t_time or 0.0) if part_index == 0 else 0.0,
                        "time_to_first_token": (ttft or 0.0) if part_index == 0 else 0.0,
                        "cost_input": (c_in or 0.0) if part_index == 0 else 0.0,
                        "cost_output": (c_out or 0.0) if part_index == 0 else 0.0,
                        "cost_total": (c_tot or 0.0) if part_index == 0 else 0.0,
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
                if role == "tool" and tname:
                    display_role = str(tname)
                parts = [("x", ntype, display_role, content or "", reasoning or "", tool_calls or "")]
            for part_index, (suffix, pntype, lname, pc, pr, ptc) in enumerate(parts):
                if is_error:
                    pntype = "error"
                # Echo results collapse into their call node: a tool_result
                # that only repeats the call arguments (write/edit returning
                # {"file_path": ...}) adds no information, so it is dropped
                # and its status is propagated to the call node, which
                # already carries the args and the outcome. Results with new
                # content (read, skill) and errors keep their own node; on
                # error the call node is also marked so the state is visible
                # on both steps.
                if role == "tool":
                    call_node = _find_call_node(nodes, t_num, step)
                    if call_node is not None:
                        if is_error:
                            call_node["status"] = "error"
                            if msg_text:
                                call_node["details"]["message"] = msg_text
                        else:
                            c_args, c_raw = _find_call_args(
                                call_node["details"].get("tool_calls"),
                                tool_call_id,
                                tname,
                            )
                            if _payload_is_echo(_unwrap_tool_output(pc), c_args, c_raw):
                                # Never downgrade: an echo arriving after an
                                # error on the same turn/step must not hide it.
                                if call_node.get("status") != "error":
                                    call_node["status"] = "success"
                                if msg_text:
                                    call_node["details"]["message"] = msg_text
                                continue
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
                        # One stored row split into parts (reasoning /
                        # text / tool call) is a single LLM call: its
                        # usage belongs to the first part only, never
                        # duplicated onto every part.
                        "prompt_tokens": (p_tok or 0) if part_index == 0 else 0,
                        "completion_tokens": (c_tok or 0) if part_index == 0 else 0,
                        "total_tokens": (tot_tok or 0) if part_index == 0 else 0,
                        "total_time": (t_time or 0.0) if part_index == 0 else 0.0,
                        "time_to_first_token": (ttft or 0.0) if part_index == 0 else 0.0,
                        "cost_input": (c_in or 0.0) if part_index == 0 else 0.0,
                        "cost_output": (c_out or 0.0) if part_index == 0 else 0.0,
                        "cost_total": (c_tot or 0.0) if part_index == 0 else 0.0,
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


def build_summary_nodes(sum_rows: list[Any]) -> list[dict[str, Any]]:
    """Map session summary rows to graph nodes.

    Args:
        sum_rows: Raw rows from ``metrics/traces/graph_by_session_summaries.sql``.

    Returns:
        List of graph node dicts, one per stored summary, in stored order.
    """
    nodes: list[dict[str, Any]] = []
    try:
        for r in sum_rows:
            (sum_id, t_num, content, p_tok, c_tok, tot_tok, t_time,
             model, provider, c_in, c_out, c_tot, ts) = r
            nodes.append({
                "id": f"summary-{sum_id}",
                "type": "resumen",
                "label": f"Turn {t_num} [Resumen]",
                "status": "success",
                "timestamp": str(ts or ""),
                "source": "session_summaries",
                "details": {
                    "content": content or "",
                    "reasoning": "",
                    "tool_calls": "",
                    "tool_results": "",
                    "tool_name": "",
                    "tool_call_id": "",
                    "provider": provider or "",
                    "model": model or "",
                    "prompt_tokens": p_tok or 0,
                    "completion_tokens": c_tok or 0,
                    "total_tokens": tot_tok or 0,
                    "total_time": t_time or 0.0,
                    "time_to_first_token": 0.0,
                    "cost_input": c_in or 0.0,
                    "cost_output": c_out or 0.0,
                    "cost_total": c_tot or 0.0,
                    "turn_number": t_num,
                    "step": None,
                    "substep": None,
                    "message": "",
                    "attachments": [],
                },
            })
    except Exception:
        return nodes
    return nodes


def interleave_summary_nodes(
    nodes: list[dict[str, Any]],
    summary_nodes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Insert summary nodes at the exact point each summary ran.

    A summary runs after the last turn it covers (its ``turn_number``) and
    before the next turn, so it goes right after every node of that turn.

    Args:
        nodes: Session graph nodes in stored order.
        summary_nodes: Summary graph nodes in stored order.

    Returns:
        The merged node list, summaries interleaved by turn.
    """
    if not summary_nodes:
        return nodes
    merged: list[dict[str, Any]] = []
    pending = list(summary_nodes)
    try:
        for node in nodes:
            node_turn = node.get("details", {}).get("turn_number") or 0
            while pending:
                sum_turn = pending[0].get("details", {}).get("turn_number") or 0
                if sum_turn >= node_turn:
                    break
                merged.append(pending.pop(0))
            merged.append(node)
        merged.extend(pending)
    except Exception:
        return nodes
    return merged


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


def _node_details(node: dict[str, Any]) -> dict[str, Any]:
    """Return the details dict of a graph node, or an empty dict.

    Args:
        node: Graph node dict.

    Returns:
        The node's details dict, or ``{}`` when absent or malformed.
    """
    try:
        details = node.get("details", {})
        return details if isinstance(details, dict) else {}
    except Exception:
        return {}


def build_grouped_edges(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Link nodes by (turn, step) group, honouring parallel substeps.

    Nodes sharing a step but carrying different substeps ran in
    parallel, so they are siblings, never a chain: the tool-call node
    fans out to every result of its step, and every result fans in to
    the first node of the next step (barrier). Parts of one assistant
    row share a substep and stay chained in order. Workflow nodes of
    one step are parallel lanes (one per substep, chained only within
    a lane), and every lane exit fans in to every entry of the next
    step. Nodes without a step (user, title, summaries) are singleton
    groups. For a purely sequential graph this yields the same edges
    as a plain chain.

    Args:
        nodes: Graph nodes in exact stored order.

    Returns:
        List of edge dicts with ``from``, ``to`` and ``durationMs``.
    """
    edges: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any]] = set()

    def add_edge(from_node: dict[str, Any], to_node: dict[str, Any]) -> None:
        """Append one deduplicated edge between two nodes.

        Args:
            from_node: Origin graph node.
            to_node: Destination graph node.
        """
        from_id = from_node.get("id")
        to_id = to_node.get("id")
        if not from_id or not to_id or from_id == to_id:
            return
        key = (from_id, to_id)
        if key in seen:
            return
        seen.add(key)
        edges.append({
            "from": from_id,
            "to": to_id,
            "durationMs": int((_node_details(to_node).get("total_time", 0.1) or 0.1) * 1000),
        })

    try:
        groups: list[list[dict[str, Any]]] = []
        by_key: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        for node in nodes:
            if not isinstance(node, dict):
                continue
            details = _node_details(node)
            step = details.get("step")
            if step is None:
                key = ("single", node.get("id"))
            else:
                key = ("step", details.get("turn_number"), step)
            if key not in by_key:
                by_key[key] = []
                groups.append(by_key[key])
            by_key[key].append(node)

        exits_per_group: list[list[dict[str, Any]]] = []
        entries_per_group: list[list[dict[str, Any]]] = []
        for group in groups:
            if not group:
                exits_per_group.append([])
                entries_per_group.append([])
                continue
            is_workflow = any(n.get("source") == "workflow_runs" for n in group)
            if is_workflow:
                by_substep: dict[Any, list[dict[str, Any]]] = {}
                substep_order: list[Any] = []
                for node in group:
                    substep = _node_details(node).get("substep")
                    if substep not in by_substep:
                        by_substep[substep] = []
                        substep_order.append(substep)
                    by_substep[substep].append(node)
                for substep in substep_order:
                    lane = by_substep[substep]
                    for prev_node, next_node in zip(lane, lane[1:]):
                        add_edge(prev_node, next_node)
                entries_per_group.append([by_substep[s][0] for s in substep_order])
                exits_per_group.append([by_substep[s][-1] for s in substep_order])
            else:
                first_substep = _node_details(group[0]).get("substep")
                pre = [
                    n for n in group
                    if _node_details(n).get("substep") == first_substep
                ]
                results = [
                    n for n in group
                    if _node_details(n).get("substep") != first_substep
                ]
                for prev_node, next_node in zip(pre, pre[1:]):
                    add_edge(prev_node, next_node)
                if results:
                    call_node = next(
                        (n for n in pre if n.get("type") == "llamada_a_tool"),
                        pre[-1] if pre else None,
                    )
                    if call_node is not None:
                        for result_node in results:
                            add_edge(call_node, result_node)
                    exits_per_group.append(results)
                else:
                    exits_per_group.append([group[-1]])
                entries_per_group.append([group[0]])

        for index in range(len(groups) - 1):
            for exit_node in exits_per_group[index]:
                for entry_node in entries_per_group[index + 1]:
                    add_edge(exit_node, entry_node)
    except Exception:
        return edges
    return edges


def build_sequential_edges(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Link nodes honouring parallel groups (legacy name).

    Kept for callers that imported the old sequential helper; it now
    delegates to :func:`build_grouped_edges` so parallel siblings are
    never chained as if they ran one after another.

    Args:
        nodes: Graph nodes in exact stored order.

    Returns:
        List of grouped edge dicts.
    """
    return build_grouped_edges(nodes)
