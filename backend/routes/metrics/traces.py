"""Trace graph metrics endpoints backed by real database records."""

from __future__ import annotations

from fastapi import Query, APIRouter

from backend.agent.utils.contract import (
    make_error_response,
    make_success_response,
    validate_response,
    zero_usage,
)
from backend.agent.utils.error_logger import log_error
from backend.agent.utils.db import get_connection
from backend.agent.utils.queries import load_query
from backend.agent.utils.traces_helpers import (
    build_creator_nodes,
    build_grouped_edges,
    build_session_nodes,
    build_summary_nodes,
    build_workflow_nodes,
    interleave_summary_nodes,
    load_attachments,
)

router = APIRouter(tags=["metrics"])


@router.get("/metrics/workflow-runs/list")
async def list_workflow_runs() -> dict:
    """Return distinct workflow runs for filtering.

    Each run appears once with its first start time so the UI can
    show day and hour (manual and scheduled runs are all included).

    Returns:
        A contract response with the list of distinct workflow runs
        (run_id, workflow_name and started_at).
    """
    try:
        with get_connection() as conn:
            rows = conn.execute(
                load_query("metrics/traces/list_runs.sql")
            ).fetchall()
            runs = [{"run_id": r[0], "workflow_name": r[1], "started_at": r[2]} for r in rows]
        return validate_response(
            make_success_response(
                message="Workflow runs list",
                data={"runs": runs},
                usage=zero_usage(),
            )
        )
    except Exception as e:
        log_error(f"Error in list_workflow_runs: {str(e)}", source="backend/routes/metrics/traces.py:list_workflow_runs")
        return make_error_response(message="Error listing workflow runs")


@router.get("/metrics/traces/graph")
async def get_trace_graph(
    session_id: str | None = Query(None, description="Session ID filter"),
    creator_id: str | None = Query(None, description="Creator ID filter"),
    run_id: str | None = Query(None, description="Run ID filter"),
) -> dict:
    """Return a verbatim graph of the real execution trace from agent.db.

    Each section uses only its own table, like Langfuse/LangSmith
    (trace = one operation, runs = its steps, thread = turns):
    sessions read messages plus their context summaries (interleaved
    right after the last turn each one covers), creators read only
    creators, workflows read only workflow_runs. Errors stay at the exact
    position where they happened. Reasoning is returned as stored
    (empty string when the provider returned none, e.g. Google).

    Args:
        session_id: Session ID filter, or None for no session filter.
        creator_id: Creator ID filter, or None for no creator filter.
        run_id: Workflow run ID filter, or None for no run filter.

    Returns:
        A contract response with nodes and edges that mirror the exact
        stored rows ordered by turn, step, substep and id, with errors
        kept at the exact position where they happened. Edges group by
        (turn, step): same-step substeps are parallel siblings, so the
        call node fans out to each result and every result fans in to
        the next step instead of chaining siblings sequentially.
    """
    try:
        if not session_id and not creator_id and not run_id:
            return validate_response(
                make_success_response(
                    message="Seleccione una sesión o creador",
                    data={
                        "nodes": [],
                        "edges": [],
                    },
                    usage=zero_usage(),
                )
            )

        nodes: list[dict] = []

        with get_connection() as conn:
            if creator_id:
                creator_atts = load_attachments(conn, creator_id)
                c_rows = conn.execute(
                    load_query("metrics/traces/graph_by_creator.sql"),
                    (creator_id,)
                ).fetchall()
                nodes = build_creator_nodes(c_rows, creator_atts)
            elif session_id:
                msg_atts = load_attachments(conn, session_id)
                msg_rows = conn.execute(
                    load_query("metrics/traces/graph_by_session.sql"),
                    (session_id,)
                ).fetchall()
                nodes = build_session_nodes(msg_rows, msg_atts)
                sum_rows = conn.execute(
                    load_query("metrics/traces/graph_by_session_summaries.sql"),
                    (session_id,)
                ).fetchall()
                nodes = interleave_summary_nodes(nodes, build_summary_nodes(sum_rows))
            elif run_id:
                wf_rows = conn.execute(
                    load_query("metrics/traces/graph_by_run.sql"),
                    (run_id,)
                ).fetchall()
                nodes = build_workflow_nodes(wf_rows)

        edges = build_grouped_edges(nodes)

        return validate_response(
            make_success_response(
                message="Grafo de trazas obtenido desde BD",
                data={
                    "nodes": nodes,
                    "edges": edges,
                },
                usage=zero_usage(),
            )
        )
    except Exception as e:
        log_error(f"Unhandled exception in get_trace_graph: {str(e)}", source="backend/routes/metrics/traces.py:get_trace_graph")
        return make_error_response(message="Error fetching trace graph")
