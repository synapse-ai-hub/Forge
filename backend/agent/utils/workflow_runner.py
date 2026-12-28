"""Deterministic DAG runner with barriers, retries, commits and shared state.

Own development, no LangGraph dependency. Patterns taken as reference from
LangGraph PregelRunner: super-step per ``step``, concurrent tasks in the same
super-step, commit per task, retry per node.

Same ``step`` runs in parallel with ``asyncio.gather`` and a barrier.
Different ``step`` runs sequentially.

The runner executes ONE attempt of a run (:meth:`WorkflowRunner.execute_attempt`).
Retries of the whole run, the judge, notifications and persistence of the run
row live in :mod:`backend.agent.utils.workflow_service`. Every node is
committed to ``workflow_run_steps`` (``open`` when dispatched, ``done`` with its
complete result): a later attempt, or a resume after a backend crash, rebuilds
the shared state from the committed nodes and only runs what is missing.

A run never opens a session nor writes in ``messages``: an agent node runs in
memory and everything it does (result, error, tokens, cost and time) is a row
of ``workflow_runs``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from typing import Any

from backend.agent.utils import workflow_db

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.agent.agent import Agent
    from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


def _as_text(data: Any) -> str:
    """Convert a node result to text.

    Args:
        data: Result of a node (text, dict, list or ``None``).

    Returns:
        The text itself, JSON for dicts and lists, or an empty string for ``None``.
    """
    if data is None:
        return ""
    if isinstance(data, (dict, list)):
        try:
            return json.dumps(data, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(data)
    return str(data)


def _add_usage(spend: dict[str, Any], provider: str | None, model: str | None, usage: dict[str, Any] | None) -> None:
    """Add the usage of one LLM call to the spend of a node.

    Args:
        spend: Spend of the node (``provider``, ``model`` and ``usage``), changed in place.
        provider: Provider of the call.
        model: Model of the call.
        usage: Usage report of the call (``prompt_tokens``, ``completion_tokens``,
            ``total_tokens``, ``total_time``), or ``None`` when none was captured.
    """
    spend["provider"] = provider or spend.get("provider")
    spend["model"] = model or spend.get("model")
    total = spend.setdefault("usage", {})
    for key in ("prompt_tokens", "completion_tokens", "total_tokens", "total_time"):
        total[key] = (total.get(key) or 0) + ((usage or {}).get(key) or 0)


class WorkflowRunner:
    """Execute one attempt of a validated workflow, step by step."""

    def __init__(self, agent: Agent) -> None:
        """Store the agent singleton.

        Args:
            agent: Agent singleton with tools, prompts and model resolution.
        """
        self._agent = agent

    async def execute_attempt(
        self,
        run_id: str,
        workflow: dict[str, Any],
        attempt: int,
        cancel_event: asyncio.Event,
        inputs: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Run the nodes that are not committed yet.

        Runs under a least-privilege permission snapshot: only the tools the
        validated YAML references. The snapshot is a ``ContextVar`` that is
        reset when the attempt ends, so the ambient permissions are never
        mutated.

        Args:
            run_id: Run identifier (owner of the commit rows).
            workflow: Validated workflow data from the loader.
            attempt: Attempt number (1..3).
            cancel_event: Set when the user cancels the run.
            inputs: Values supplied for the workflow's required inputs.

        Returns:
            ``{"status": "success" | "error" | "cancelled", "results": {...},
            "failures": [{"node", "type", "error"}], "final_text": str}``.
        """
        from backend.agent.utils.config_dir import get_workspace_dir, workspace_ctx
        from backend.agent.utils.error_logger import log_error
        from backend.agent.utils.loop_helpers import _tool_call_ctx, execute_tool

        nodes = list(workflow.get("nodes", []))
        allowed: dict[str, str] = {}
        try:
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                candidates = [node, *(node.get("body") or [])]
                for candidate in candidates:
                    if not isinstance(candidate, dict):
                        continue
                    kind = candidate.get("type")
                    if kind == "tool" and candidate.get("tool"):
                        if str(candidate["tool"]) != "task":
                            allowed[str(candidate["tool"])] = "allow"
                    elif kind == "run":
                        allowed["shell"] = "allow"
                    elif kind == "rag":
                        allowed["rag"] = "allow"
        except Exception as exc:
            log_error(str(exc), source="workflow_runner.py:allowset")
        # A run has no session: a workflow node tool never hangs from the chat session.
        token = _tool_call_ctx.set({"tool_permissions": allowed, "parent_session_id": None})
        # Every command of the run (run nodes and the shell of agent nodes)
        # starts in the workflow's own folder, never in the project root.
        workspace = get_workspace_dir(str(workflow.get("name", "") or "workflow"))
        ws_token = workspace_ctx.set(str(workspace))
        try:
            return await self._attempt(
                run_id, workflow, nodes, attempt, cancel_event, execute_tool, inputs or {},
            )
        finally:
            for ctx, tok in ((workspace_ctx, ws_token), (_tool_call_ctx, token)):
                try:
                    ctx.reset(tok)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Attempt
    # ------------------------------------------------------------------

    def _resume_state(self, run_id: str, nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Rebuild the committed results of a run.

        A node is skipped only when its commit is valid: committed nodes of
        the first step that still has pending work are kept (siblings of a
        failed node), committed nodes of later steps are invalidated because
        they ran without the missing context.

        Args:
            run_id: Run identifier.
            nodes: Normalized workflow nodes.

        Returns:
            Node id → ``{"result": str}``.
        """
        latest: dict[str, dict[str, Any]] = {}
        for row in workflow_db.load_done_steps(run_id):
            latest[row["node_id"]] = row
        pending_steps = [n["step"] for n in nodes if n["id"] not in latest]
        if pending_steps:
            restart = min(pending_steps)
            workflow_db.invalidate_steps_after(run_id, restart)
            latest = {k: v for k, v in latest.items() if v["step"] <= restart}
        known = {n["id"] for n in nodes}
        return {
            k: {"result": v.get("result") or ""}
            for k, v in latest.items()
            if k in known
        }

    async def _attempt(
        self,
        run_id: str,
        workflow: dict[str, Any],
        nodes: list[dict[str, Any]],
        attempt: int,
        cancel_event: asyncio.Event,
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
        inputs: dict[str, str],
    ) -> dict[str, Any]:
        """Execute the pending steps of the DAG (see :meth:`execute_attempt`).

        Args:
            run_id: Run identifier (owner of the commit rows).
            workflow: Validated workflow data.
            nodes: Normalized workflow nodes.
            attempt: Attempt number (1..3).
            cancel_event: Set when the user cancels the run.
            execute_tool: Tool executor from ``loop_helpers``.
            inputs: Values supplied for the workflow's declared inputs.

        Returns:
            The attempt outcome ``{status, results, failures, final_text}``.
        """
        if "edges" in workflow:
            return await self._attempt_graph(
                run_id, workflow, nodes, attempt, cancel_event, execute_tool, inputs,
            )
        on_failure = workflow.get("on_failure", "continue")
        name = workflow.get("name", "workflow")
        committed = self._resume_state(run_id, nodes)
        state: dict[str, Any] = {
            **inputs,
            "input": "",
            "_workflow_inputs": dict(inputs),
            "results": {k: v["result"] for k, v in committed.items()},
            "errors": {},
            "workflow": name,
        }
        failures: list[dict[str, str]] = []
        steps = sorted({n["step"] for n in nodes})

        for step in steps:
            if cancel_event.is_set():
                return self._outcome("cancelled", state, failures, nodes)
            group = [n for n in nodes if n["step"] == step]
            pending = [(pos, n) for pos, n in enumerate(group) if n["id"] not in committed]
            if not pending:
                continue

            rows: dict[str, int | None] = {}
            started_at = datetime.now().isoformat()
            for pos, node in pending:
                rows[node["id"]] = workflow_db.open_step(
                    run_id, attempt, step, pos, node["id"], node["type"], node.get("args"),
                )
            outcomes = await asyncio.gather(
                *(
                    self._timed_node(node, state, cancel_event, execute_tool)
                    for _, node in pending
                )
            )

            aborted = False
            for (pos, node), outcome in zip(pending, outcomes):
                row_id = rows.get(node["id"])
                spend = outcome.get("spend") or {}
                for call in spend.get("tools", []):
                    workflow_db.record_tool_call(run_id, attempt, step, pos, node["id"], **call)
                common = {
                    "started_at": started_at, "tool_name": self._tool_of(node),
                    "seconds": outcome.get("seconds", 0.0), "provider": spend.get("provider"),
                    "model": spend.get("model"), "usage": spend.get("usage"),
                }
                if outcome["status"] == "success":
                    data = _as_text(outcome["data"])
                    workflow_db.commit_step(row_id, data)
                    workflow_db.record_node(
                        run_id, attempt, step, pos, node["id"], node["type"], "success",
                        result=data, **common,
                    )
                    committed[node["id"]] = {"result": data}
                    state["results"][node["id"]] = data
                elif outcome["status"] == "cancelled":
                    workflow_db.fail_step(row_id, "Cancelado por el usuario.")
                    workflow_db.record_node(
                        run_id, attempt, step, pos, node["id"], node["type"], "cancelled",
                        error="Cancelado por el usuario.", **common,
                    )
                else:
                    message = str(outcome.get("message") or "Nodo fallido.")
                    workflow_db.fail_step(row_id, message)
                    workflow_db.record_node(
                        run_id, attempt, step, pos, node["id"], node["type"], "error",
                        error=message, **common,
                    )
                    state["errors"][node["id"]] = message
                    failures.append({"node": node["id"], "type": node["type"], "error": message})
                    if on_failure == "abort":
                        aborted = True
            if cancel_event.is_set():
                return self._outcome("cancelled", state, failures, nodes)
            if aborted:
                return self._outcome("error", state, failures, nodes)

        return self._outcome("error" if failures else "success", state, failures, nodes)

    async def _attempt_graph(
        self,
        run_id: str,
        workflow: dict[str, Any],
        nodes: list[dict[str, Any]],
        attempt: int,
        cancel_event: asyncio.Event,
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
        inputs: dict[str, str],
    ) -> dict[str, Any]:
        """Execute explicit graph layers, activating only selected branches.

        Args:
            run_id: Run identifier.
            workflow: Validated graph workflow.
            nodes: Normalized nodes with topological ``step`` values.
            attempt: Current run attempt.
            cancel_event: Set when the run is cancelled.
            execute_tool: Tool executor.
            inputs: Values supplied for the workflow's declared inputs.

        Returns:
            The standard workflow attempt outcome.
        """
        from backend.agent.utils.workflow_routes import get_route_function

        on_failure = workflow.get("on_failure", "continue")
        name = str(workflow.get("name", "workflow"))
        by_id = {node["id"]: node for node in nodes}
        edges = list(workflow.get("edges", []))
        route_sources = {
            edge["from"] for edge in edges if "route" in edge
        }
        incoming: dict[str, list[str]] = {node_id: [] for node_id in by_id}
        outgoing: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in by_id}
        for edge in edges:
            source = edge["from"]
            outgoing[source].append(edge)
            targets = (
                [edge["to"]]
                if "to" in edge
                else list(dict.fromkeys(edge["route"]["paths"].values()))
            )
            for target in targets:
                if source not in incoming[target]:
                    incoming[target].append(source)

        committed_rows = {
            row["node_id"]: row for row in workflow_db.load_done_steps(run_id)
        }

        def stored_result(row: dict[str, Any]) -> Any:
            """Load a persisted result, falling back to its display text.

            Args:
                row: Persisted workflow step row.

            Returns:
                Decoded result value or its display text.
            """
            raw = row.get("result_json")
            if isinstance(raw, str):
                try:
                    return json.loads(raw)
                except (TypeError, ValueError):
                    pass
            return row.get("result") or ""

        # If a pending active node exists, later commits may have depended on
        # its earlier failed result. Keep its layer and invalidate later layers.
        probe_edges: dict[tuple[str, str], bool] = {}
        probe_active: dict[str, bool] = {}
        probe_results = {
            node_id: stored_result(row) for node_id, row in committed_rows.items()
        }
        first_pending_step: int | None = None
        for step in sorted({node["step"] for node in nodes}):
            for node in (item for item in nodes if item["step"] == step):
                parents = incoming[node["id"]]
                active = not parents or any(
                    probe_edges.get((parent, node["id"]), False)
                    for parent in parents
                )
                probe_active[node["id"]] = active
                if not active:
                    continue
                row = committed_rows.get(node["id"])
                if row is None:
                    first_pending_step = step
                    break
                for edge in outgoing[node["id"]]:
                    if "route" not in edge:
                        probe_edges[(node["id"], edge["to"])] = True
                        continue
                    route = edge["route"]
                    spec = get_route_function(route["function"])
                    try:
                        label = spec.function({
                            "current_node": node["id"],
                            "results": probe_results,
                        }) if spec else None
                    except (KeyError, TypeError, ValueError) as exc:
                        return self._outcome(
                            "error",
                            {"results": {k: v.get("result", "") for k, v in committed_rows.items()}},
                            [{"node": node["id"], "type": "route", "error": str(exc)}],
                            nodes,
                        )
                    target = route["paths"].get(label)
                    if target is None:
                        return self._outcome(
                            "error",
                            {"results": {k: v.get("result", "") for k, v in committed_rows.items()}},
                            [{"node": node["id"], "type": "route", "error": f"No hay una ruta declarada para '{label}'."}],
                            nodes,
                        )
                    for destination in set(route["paths"].values()):
                        probe_edges[(node["id"], destination)] = destination == target
            if first_pending_step is not None:
                break

        if first_pending_step is not None:
            workflow_db.invalidate_steps_after(run_id, first_pending_step)
            committed_rows = {
                row["node_id"]: row for row in workflow_db.load_done_steps(run_id)
            }

        committed = {
            node_id: {
                "result": row.get("result") or "",
                "route_result": stored_result(row),
            }
            for node_id, row in committed_rows.items()
            if node_id in by_id
        }
        state: dict[str, Any] = {
            **inputs,
            "input": "",
            "_workflow_inputs": dict(inputs),
            "results": {node_id: value["result"] for node_id, value in committed.items()},
            "route_results": {node_id: value["route_result"] for node_id, value in committed.items()},
            "errors": {},
            "workflow": name,
            "on_failure": on_failure,
        }
        active_nodes: dict[str, bool] = {}
        active_edges: dict[tuple[str, str], bool] = {}
        failures: list[dict[str, str]] = []

        for step in sorted({node["step"] for node in nodes}):
            if cancel_event.is_set():
                return self._outcome("cancelled", state, failures, nodes)
            group = [node for node in nodes if node["step"] == step]
            pending: list[tuple[int, dict[str, Any]]] = []
            for position, node in enumerate(group):
                parents = incoming[node["id"]]
                active = not parents or any(
                    active_edges.get((parent, node["id"]), False)
                    for parent in parents
                )
                active_nodes[node["id"]] = active
                if active and node["id"] not in committed:
                    pending.append((position, node))
                elif not active:
                    workflow_db.record_node(
                        run_id, attempt, step, position, node["id"], node["type"],
                        "skipped", error="Ninguna ruta activa llega a este nodo.",
                    )

            rows: dict[str, int | None] = {}
            started_at = datetime.now().isoformat()
            for position, node in pending:
                rows[node["id"]] = workflow_db.open_step(
                    run_id, attempt, step, position, node["id"], node["type"], node.get("args"),
                )
            outcomes = await asyncio.gather(*(
                self._timed_node(node, state, cancel_event, execute_tool)
                for _, node in pending
            ))

            aborted = False
            for (position, node), outcome in zip(pending, outcomes):
                node_id = node["id"]
                row_id = rows.get(node_id)
                spend = outcome.get("spend") or {}
                for call in spend.get("tools", []):
                    workflow_db.record_tool_call(run_id, attempt, step, position, node_id, **call)
                common = {
                    "started_at": started_at,
                    "tool_name": self._tool_of(node),
                    "seconds": outcome.get("seconds", 0.0),
                    "provider": spend.get("provider"),
                    "model": spend.get("model"),
                    "usage": spend.get("usage"),
                }
                if outcome["status"] == "success":
                    result_text = _as_text(outcome.get("data"))
                    route_result = outcome.get("route_result", outcome.get("data"))
                    try:
                        result_json = json.dumps(route_result, ensure_ascii=False)
                    except (TypeError, ValueError):
                        result_json = None
                    if node_id in route_sources and result_json is None:
                        message = f"El resultado de '{node_id}' no se puede usar en una ruta: no es JSON serializable."
                        workflow_db.fail_step(row_id, message)
                        workflow_db.record_node(
                            run_id, attempt, step, position, node_id, node["type"], "error",
                            error=message, **common,
                        )
                        state["errors"][node_id] = message
                        failures.append({"node": node_id, "type": node["type"], "error": message})
                        aborted = aborted or on_failure == "abort"
                        continue
                    workflow_db.commit_step(row_id, result_text, result_json)
                    workflow_db.record_node(
                        run_id, attempt, step, position, node_id, node["type"], "success",
                        result=result_text, **common,
                    )
                    committed[node_id] = {"result": result_text, "route_result": route_result}
                    state["results"][node_id] = result_text
                    state["route_results"][node_id] = route_result
                elif outcome["status"] == "cancelled":
                    workflow_db.fail_step(row_id, "Cancelado por el usuario.")
                    workflow_db.record_node(
                        run_id, attempt, step, position, node_id, node["type"], "cancelled",
                        error="Cancelado por el usuario.", **common,
                    )
                else:
                    message = str(outcome.get("message") or "Nodo fallido.")
                    workflow_db.fail_step(row_id, message)
                    workflow_db.record_node(
                        run_id, attempt, step, position, node_id, node["type"], "error",
                        error=message, **common,
                    )
                    state["errors"][node_id] = message
                    failures.append({"node": node_id, "type": node["type"], "error": message})
                    aborted = aborted or on_failure == "abort"

            if cancel_event.is_set():
                return self._outcome("cancelled", state, failures, nodes)
            if aborted:
                return self._outcome("error", state, failures, nodes)

            for node in group:
                node_id = node["id"]
                if not active_nodes[node_id]:
                    for edge in outgoing[node_id]:
                        targets = (
                            [edge["to"]]
                            if "to" in edge
                            else set(edge["route"]["paths"].values())
                        )
                        for target in targets:
                            active_edges[(node_id, target)] = False
                    continue
                for edge in outgoing[node_id]:
                    if "route" not in edge:
                        active_edges[(node_id, edge["to"])] = True
                        continue
                    route = edge["route"]
                    spec = get_route_function(route["function"])
                    try:
                        label = spec.function({
                            "current_node": node_id,
                            "results": state["route_results"],
                        }) if spec else None
                    except (KeyError, TypeError, ValueError) as exc:
                        failures.append({"node": node_id, "type": "route", "error": str(exc)})
                        return self._outcome("error", state, failures, nodes)
                    target = route["paths"].get(label)
                    if target is None:
                        failures.append({
                            "node": node_id,
                            "type": "route",
                            "error": f"No hay una ruta declarada para '{label}'.",
                        })
                        return self._outcome("error", state, failures, nodes)
                    for destination in set(route["paths"].values()):
                        active_edges[(node_id, destination)] = destination == target

        return self._outcome("error" if failures else "success", state, failures, nodes)

    @staticmethod
    def _build_context(results: dict[str, Any]) -> str:
        """Render the results of the previous nodes as readable text.

        Every result goes in whole, with no cut.

        Args:
            results: Node id → result of the previous nodes.

        Returns:
            One section per node, or an empty string when there are no results.
        """
        if not results:
            return ""
        sections = []
        for node_id, value in results.items():
            sections.append(f"### {node_id}\n{_as_text(value).strip()}")
        return "\n\n".join(sections)

    @staticmethod
    def _outcome(
        status: str,
        state: dict[str, Any],
        failures: list[dict[str, str]],
        nodes: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Build the attempt result from every node result.

        Args:
            status: ``"success"``, ``"error"`` or ``"cancelled"``.
            state: Shared state of the attempt (``results`` of every node).
            failures: One dict per failed node with ``node``, ``type`` and ``error``.
            nodes: Normalized workflow nodes.

        Returns:
            The attempt outcome ``{status, results, failures, final_text}``.
            ``final_text`` is always empty here: the report is generated
            afterwards by ``generate_output`` from all results.
        """
        return {
            "status": status,
            "results": dict(state["results"]),
            "failures": failures,
            "final_text": "",
        }

    # ------------------------------------------------------------------
    # Node execution
    # ------------------------------------------------------------------

    @staticmethod
    def _tool_of(node: dict[str, Any]) -> str | None:
        """Name the tool a node runs.

        Args:
            node: Normalized node.

        Returns:
            ``shell`` for a ``run`` node, ``rag`` for a ``rag`` node, the tool of a
            ``tool`` node, or ``None`` for an ``agent`` node.
        """
        kind = node.get("type")
        if kind == "run":
            return "shell"
        if kind == "rag":
            return "rag"
        if kind == "tool":
            return str(node.get("tool") or "") or None
        return None

    async def _timed_node(
        self,
        node: dict[str, Any],
        state: dict[str, Any],
        cancel_event: asyncio.Event,
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Run one node (see :meth:`_run_node`) and measure how long it took.

        Args:
            node: Normalized node.
            state: Shared state of the attempt.
            cancel_event: Set when the user cancels the run.
            execute_tool: Tool executor from ``loop_helpers``.

        Returns:
            The outcome of :meth:`_run_node` with the ``seconds`` the node took.
        """
        started = time.monotonic()
        outcome = await self._run_node(node, state, cancel_event, execute_tool)
        return {**outcome, "seconds": round(time.monotonic() - started, 3)}

    async def _run_node(
        self,
        node: dict[str, Any],
        state: dict[str, Any],
        cancel_event: asyncio.Event,
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Run one node with its own retries (exponential backoff).

        Args:
            node: Normalized node.
            state: Shared state of the attempt.
            cancel_event: Set when the user cancels the run.
            execute_tool: Tool executor from ``loop_helpers``.

        Returns:
            ``{"status": "success" | "error" | "cancelled", "message", "data", "spend"}``;
            ``spend`` adds up the LLM calls of every retry of an agent node
            (``provider``, ``model`` and ``usage``) and keeps the tools it called
            (``tools``); it is empty in the other nodes.

        Raises:
            asyncio.CancelledError: If the workflow node is cancelled.
        """
        from backend.agent.utils.error_logger import log_error

        attempts = int(node.get("retries", 0)) + 1
        last_error = ""
        spend: dict[str, Any] = {}
        for attempt in range(1, attempts + 1):
            if cancel_event.is_set():
                return {"status": "cancelled", "message": "Cancelado.", "data": "", "spend": spend}
            try:
                if node["type"] == "agent":
                    result = await self._run_agent_node(node, state, spend)
                elif node["type"] == "tool":
                    result = await self._run_tool_node(node, state, execute_tool)
                elif node["type"] == "for_each":
                    result = await self._run_for_each_node(
                        node, state, cancel_event, execute_tool, spend,
                    )
                elif node["type"] == "run":
                    result = await self._run_run_node(node, execute_tool)
                else:
                    result = await self._run_rag_node(node, state, execute_tool)
                if result.get("status") == "error":
                    last_error = str(result.get("message", "")) or "Nodo fallido."
                    if attempt < attempts:
                        await asyncio.sleep(2 ** (attempt - 1))
                        continue
                    return {"status": "error", "message": last_error, "data": "", "spend": spend}
                return {
                    "status": "success",
                    "message": result.get("message", ""),
                    "data": result.get("data", ""),
                    "route_result": result.get("route_result", result.get("data", "")),
                    "spend": spend,
                }
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log_error(str(exc), source="workflow_runner.py:_run_node")
                last_error = str(exc) or "Nodo fallido."
                if attempt < attempts:
                    await asyncio.sleep(2 ** (attempt - 1))
        return {"status": "error", "message": last_error or "Nodo fallido.", "data": "", "spend": spend}

    async def _run_agent_node(
        self,
        node: dict[str, Any],
        state: dict[str, Any],
        spend: dict[str, Any],
    ) -> dict[str, Any]:
        """Run an agent node in memory, without a session and without writing in ``messages``.

        The agent uses its own markdown: its system prompt, the tools and skills it
        allows (``task`` is left out: a sub-agent would open a session) and its
        parameters (model, provider, temperature, top_p and max_tokens; the global
        overrides of temperature and top_p win, like in the chat). Every tool call is
        checked against its permissions. The user message is the node prompt
        (the ``prompt_file`` Jinja template when it has one) followed by the results of the
        previous steps. Workflow prompt templates are rendered through
        ``Agent.prompt`` with only the declared workflow inputs.

        Args:
            node: Normalized agent node.
            state: Shared state of the attempt.
            spend: Spend of the node, where the usage of every LLM call is added and
                every tool call is kept (``tools``).

        Returns:
            Contract dict ``{status, message, data}`` with the final text of the agent.

        Raises:
            asyncio.CancelledError: If the workflow agent node is cancelled.
        """
        import json as _json

        from backend.agent.loop.helpers import _read_param_override
        from backend.agent.permissions import get_agent_parameters, get_skill_permissions, get_template_permissions, get_tool_permissions
        from backend.agent.utils.create_helpers import stream_tool_calling_loop
        from backend.agent.utils.error_logger import log_error
        from backend.agent.utils.loop_helpers import _tool_call_ctx, build_system_prompt, execute_tool
        from backend.agent.utils.skill_loader import format_skills_section

        agent_name = node.get("agent_name", "")
        try:
            if not agent_name or ".." in agent_name or "/" in agent_name or "\\" in agent_name:
                return {"status": "error", "message": f"Nombre de agente inválido en nodo '{node.get('id', '')}'.", "data": ""}
            from backend.agent.utils.config_dir import get_agents_dir

            agent_file = get_agents_dir() / f"{agent_name}.md"
            if not agent_file.is_file():
                return {"status": "error",
                        "message": f"No se encontró el agente '{agent_name}' (nodo '{node.get('id', '')}'). Revisá que exista en la carpeta de agentes.",
                        "data": ""}
        except Exception as exc:
            log_error(str(exc), source="workflow_runner.py:agent_exists")
            return {"status": "error", "message": f"No se pudo verificar el agente '{agent_name}'.", "data": ""}
        prompt_template = node.get("prompt", "") or state.get("input", "")
        if node.get("prompt_file"):
            from backend.agent.utils.workflow_loader import load_prompt_file

            prompt_name = str(node["prompt_file"])
            loaded = load_prompt_file(prompt_name)
            if loaded.get("status") != "success":
                return {"status": "error", "message": str(loaded.get("message") or "No se pudo cargar el prompt."), "data": ""}
            prompt = self._agent.prompt(
                f"workflow:{prompt_name}",
                **state.get("_workflow_inputs", {}),
            )
        else:
            prompt = str(prompt_template)
        prompt = self._agent.prompt(
            "user_agent_node",
            prompt=prompt,
            contexto=self._build_context(state.get("results", {})),
        )

        tool_perms: dict = {}
        tp = get_tool_permissions(agent_name)
        if tp.get("status") == "success":
            try:
                tool_perms = _json.loads(tp["data"])
            except (ValueError, TypeError):
                tool_perms = {}
        skill_perms: dict = {}
        sp = get_skill_permissions(agent_name)
        if sp.get("status") == "success":
            try:
                skill_perms = _json.loads(sp["data"])
            except (ValueError, TypeError):
                skill_perms = {}
        template_perms: dict = {}
        tpl = get_template_permissions(agent_name)
        if tpl.get("status") == "success":
            try:
                template_perms = _json.loads(tpl["data"])
            except (ValueError, TypeError):
                template_perms = {}
        # The template loader tool activates automatically when the agent
        # has templates: hidden from the UI, exactly like the skill tool.
        if template_perms:
            tool_perms["template"] = "allow"
        # The skill loader tools (skill/reference/script) activate
        # automatically when the agent has skills: hidden from the UI,
        # exactly like in chat. Per-skill permission is enforced by name.
        if skill_perms:
            tool_perms["skill"] = "allow"
            tool_perms["reference"] = "allow"
            tool_perms["script"] = "allow"
            # Skills that need shell beyond the script tool activate it
            # too (locked in the UI while such a skill is active).
            from backend.agent.utils.skill_loader import requires_shell

            if requires_shell(skill_perms):
                tool_perms["shell"] = "allow"
        parameters: dict = {}
        pr = get_agent_parameters(agent_name)
        if pr.get("status") == "success":
            try:
                parameters = _json.loads(pr.get("data", "{}"))
            except (ValueError, TypeError):
                parameters = {}
        # A sub-agent (task) runs in a session of its own: never inside a workflow.
        tool_perms.pop("task", None)

        try:
            from backend.agent.utils.loop_helpers import load_context_text

            try:
                context_text = load_context_text()
            except Exception:
                context_text = ""
            system = self._agent.prompt(
                "system_agent_node",
                base=build_system_prompt(agent_name, context=context_text),
                skills=format_skills_section(
                    skill_permissions=skill_perms, tool_permissions=tool_perms
                )
                if (skill_perms or tool_perms)
                else "",
            )
            tools = list(self._agent.tools.tools_registry(tool_perms))
        except Exception as exc:
            log_error(str(exc), source="workflow_runner.py:agent_node(prepare)")
            return {"status": "error", "message": f"No se pudo preparar el agente '{agent_name}'.", "data": ""}

        model = parameters.get("model") or getattr(self._agent, "_resolved_model", None)
        provider = parameters.get("provider") or getattr(self._agent, "provider", None)
        temperature = parameters.get("temperature", 0.0)
        top_p = parameters.get("top_p", 0.5)
        override = _read_param_override("param_temperature")
        if override is not None:
            temperature = override
        override = _read_param_override("param_top_p")
        if override is not None:
            top_p = override

        async def run_tool(name: str, args: dict[str, Any]) -> Any:
            """Run a tool call of the agent under its own permissions and keep it in the spend of the node.

            Args:
                name: Name of the tool.
                args: Arguments the agent passed.

            Returns:
                The contract dict of the tool.
            """
            started_at = datetime.now().isoformat()
            started = time.monotonic()
            # No session: a workflow the agent runs through its tool has no caller session either.
            token = _tool_call_ctx.set({"tool_permissions": tool_perms, "skill_permissions": skill_perms, "template_permissions": template_perms, "parent_session_id": None})
            result: Any = None
            try:
                result = await execute_tool(self._agent, {"name": name, "args": args})
                return result
            finally:
                _tool_call_ctx.reset(token)
                if not isinstance(result, dict):
                    status, output, error = "error", None, "La tool no respondió."
                elif result.get("status") == "error":
                    status, output, error = "error", None, str(result.get("message") or "")
                else:
                    status, output, error = "success", _as_text(result.get("data")), None
                spend.setdefault("tools", []).append({
                    "tool_name": name,
                    "status": status,
                    "result": output,
                    "error": error,
                    "seconds": round(time.monotonic() - started, 3),
                    "started_at": started_at,
                    "finished_at": datetime.now().isoformat(),
                })

        msgs: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]
        final_text = ""
        failure = ""
        try:
            async for event in stream_tool_calling_loop(
                msgs, tools, f"El nodo agente '{agent_name}' no pudo responder.",
                model=model, provider=provider,
                temperature=temperature, top_p=top_p,
                max_tokens=int(parameters.get("max_tokens", 8192)),
                run_tool=run_tool,
                on_usage=lambda p, m, u: _add_usage(spend, p, m, u),
            ):
                if event["type"] == "chunk":
                    final_text += event.get("content", "")
                elif event["type"] == "tool_call":
                    # Only the text after the last tool call is the answer of the agent.
                    final_text = ""
                elif event["type"] in ("error", "aborted"):
                    failure = str(event.get("content") or "")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log_error(str(exc), source="workflow_runner.py:agent_node")
            return {"status": "error", "message": f"Error en el nodo agente '{agent_name}': {exc}", "data": ""}
        if failure:
            return {"status": "error", "message": failure, "data": ""}
        if not final_text.strip():
            return {"status": "error", "message": "El nodo agente no produjo respuesta.", "data": ""}
        return {
            "status": "success", "message": "Nodo agente ok.",
            "data": final_text, "route_result": final_text,
        }

    async def _run_tool_node(
        self,
        node: dict[str, Any],
        state: dict[str, Any],
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Run a tool node.

        Args:
            node: Normalized tool node.
            state: Shared state of the attempt.
            execute_tool: Tool executor from ``loop_helpers``.

        Returns:
            Contract dict ``{status, message, data}`` with the output of the tool as text.
        """
        import json as _json

        from backend.agent.utils.error_logger import log_error

        args = dict(node.get("args", {}))
        query = node.get("query", "") or state.get("input", "")
        injected_query = False
        if query and "query" not in args and "text" not in args and "content" not in args:
            args["query"] = query
            injected_query = True
        tc = {"name": node.get("tool", ""), "args": args}
        try:
            result = await execute_tool(self._agent, tc)
        except Exception as exc:
            log_error(str(exc), source="workflow_runner.py:tool_node")
            return {"status": "error", "message": f"Tool '{tc['name']}' falló: {exc}", "data": ""}
        if (
            isinstance(result, dict) and result.get("status") == "error"
            and injected_query and "unexpected keyword argument" in str(result.get("message", ""))
        ):
            # Strict handlers (e.g. read(file_path)) reject the injected
            # context key: retry once with only the declared args.
            try:
                args.pop("query", None)
                result = await execute_tool(self._agent, {"name": node.get("tool", ""), "args": args})
            except Exception as exc:
                log_error(str(exc), source="workflow_runner.py:tool_node(retry)")
                return {"status": "error", "message": f"Tool '{tc['name']}' falló: {exc}", "data": ""}
        if isinstance(result, dict) and result.get("status") == "error":
            return result
        data = result.get("data", "") if isinstance(result, dict) else result
        try:
            text = _json.dumps(data, ensure_ascii=False) if isinstance(data, (dict, list)) else str(data)
        except Exception:
            text = str(data)
        return {
            "status": "success", "message": "Nodo tool ok.",
            "data": text, "route_result": data,
        }

    async def _run_run_node(
        self,
        node: dict[str, Any],
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Run a run node (shell command, github-actions style).

        Executes ``node["run"]`` through the ``shell`` tool so it inherits
        its sandbox (worker thread, timeout, 50 KB truncation, cancel).
        It starts in the workspace of the workflow
        (``~/.config/synapseForge/workspace/<name>``); ``workdir`` is a
        subfolder of it and cannot leave it.

        Args:
            node: Normalized run node (``run``, ``timeout``, ``workdir``).
            execute_tool: Tool executor from ``loop_helpers``.

        Returns:
            Contract dict ``{status, message, data}`` with the command output.
        """
        import json as _json
        import os as _os

        from backend.agent.utils.config_dir import workspace_ctx
        from backend.agent.utils.error_logger import log_error
        from backend.agent.utils.workflow_validator import _valid_run_workdir

        command = str(node.get("run", "") or "")
        if not command.strip():
            return {"status": "error", "message": f"Nodo '{node.get('id', '')}' sin comando 'run'.", "data": ""}
        try:
            timeout = int(node.get("timeout", 30000))
        except (TypeError, ValueError):
            timeout = 30000
        timeout = min(max(timeout, 1000), 300000)
        args: dict[str, Any] = {"command": command, "timeout": timeout}
        workdir = str(node.get("workdir", "") or "").strip()
        if workdir:
            if not _valid_run_workdir(workdir):
                return {"status": "error", "message": f"Nodo '{node.get('id', '')}' con 'workdir' inválido.", "data": ""}
            try:
                base = _os.path.realpath(workspace_ctx.get() or _os.getcwd())
                full = _os.path.realpath(_os.path.join(base, workdir.strip().replace("\\", "/")))
                if _os.path.commonpath([base, full]) != base:
                    return {"status": "error", "message": f"Nodo '{node.get('id', '')}' con 'workdir' inválido.", "data": ""}
                args["workdir"] = full
            except Exception as exc:
                log_error(str(exc), source="workflow_runner.py:run_workdir")
                return {"status": "error", "message": f"Nodo '{node.get('id', '')}' con 'workdir' inválido.", "data": ""}
        tc = {"name": "shell", "args": args}
        try:
            result = await execute_tool(self._agent, tc)
        except Exception as exc:
            log_error(str(exc), source="workflow_runner.py:run_node")
            return {"status": "error", "message": f"Comando del nodo '{node.get('id', '')}' falló: {exc}", "data": ""}
        if isinstance(result, dict) and result.get("status") == "error":
            return result
        data = result.get("data", "") if isinstance(result, dict) else result
        # Like a GitHub Actions step: a command that exits with a non-zero
        # code fails the node. The shell tool already returns an error
        # contract in that case (handled above); this is a defensive
        # fallback for tools that still report the code inside data.
        if isinstance(data, dict) and isinstance(data.get("returncode"), int) and data["returncode"] != 0:
            output = str(data.get("output", "") or "").strip()
            tail = output[-500:] if output else "sin salida"
            return {
                "status": "error",
                "message": f"El comando del nodo '{node.get('id', '')}' terminó con código {data['returncode']}: {tail}",
                "data": "",
            }
        try:
            text = _json.dumps(data, ensure_ascii=False) if isinstance(data, (dict, list)) else str(data)
        except Exception:
            text = str(data)
        return {
            "status": "success", "message": "Nodo run ok.",
            "data": text, "route_result": data,
        }

    async def _run_rag_node(
        self,
        node: dict[str, Any],
        state: dict[str, Any],
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Run a rag node against a collection.

        Args:
            node: Normalized rag node.
            state: Shared state of the attempt.
            execute_tool: Tool executor from ``loop_helpers``.

        Returns:
            Contract dict ``{status, message, data}`` with the query results.
        """
        from backend.agent.utils.error_logger import log_error

        query = node.get("query", "") or state.get("input", "")
        tc = {"name": "rag", "args": {"collection": node.get("collection", ""), "query": query}}
        try:
            result = await execute_tool(self._agent, tc)
        except Exception as exc:
            log_error(str(exc), source="workflow_runner.py:rag_node")
            return {"status": "error", "message": f"RAG falló: {exc}", "data": ""}
        if isinstance(result, dict) and result.get("status") == "error":
            return result
        data = result.get("data", "") if isinstance(result, dict) else result
        return {
            "status": "success", "message": "Nodo rag ok.",
            "data": data, "route_result": data,
        }

    @staticmethod
    def _resolve_path(value: Any, path: str) -> Any:
        """Resolve a dotted path in JSON objects and arrays.

        Args:
            value: Root JSON value.
            path: Dot-separated object keys or array indexes.

        Returns:
            The value found at the path.

        Raises:
            KeyError: If an object key is missing.
            IndexError: If an array index is out of range.
            TypeError: If traversal reaches a scalar.
        """
        current = value
        for part in path.split("."):
            if isinstance(current, dict):
                current = current[part]
            elif isinstance(current, list) and part.isdigit():
                current = current[int(part)]
            else:
                raise TypeError(f"Cannot resolve '{part}' in a non-container value.")
        return current

    @classmethod
    def _resolve_item_refs(cls, value: Any, item_name: str, item: Any) -> Any:
        """Replace loop item references with values from the current item.

        Args:
            value: Value that may contain ``$workflow_ref`` objects.
            item_name: Loop's declared item name.
            item: Current JSON item.

        Returns:
            A recursively resolved value.

        Raises:
            KeyError: If a referenced item path is missing.
            TypeError: If a referenced item path cannot be traversed.
        """
        if isinstance(value, dict):
            reference = value.get("$workflow_ref")
            if isinstance(reference, dict):
                path = str(reference.get("path", ""))
                suffix = path[len(item_name):].lstrip(".")
                return item if not suffix else cls._resolve_path(item, suffix)
            return {
                key: cls._resolve_item_refs(child, item_name, item)
                for key, child in value.items()
            }
        if isinstance(value, list):
            return [cls._resolve_item_refs(child, item_name, item) for child in value]
        return value

    async def _run_for_each_node(
        self,
        node: dict[str, Any],
        state: dict[str, Any],
        cancel_event: asyncio.Event,
        execute_tool: Callable[..., Awaitable[dict[str, Any]]],
        spend: dict[str, Any],
    ) -> dict[str, Any]:
        """Run a bounded static body for each item in a predecessor result.

        Args:
            node: Normalized ``for_each`` node.
            state: Shared workflow state.
            cancel_event: Set when the run is cancelled.
            execute_tool: Tool executor.
            spend: Loop-node spend accumulator.

        Returns:
            A node result containing ordered per-item outputs.
        """
        from copy import deepcopy

        node_id = str(node.get("id", ""))
        item_name = str(node.get("item_name", "item"))
        source = str(node.get("items_from", {}).get("node", ""))
        try:
            source_result = state.get("route_results", {})[source]
            items = self._resolve_path(source_result, str(node["items_from"]["path"]))
        except (KeyError, IndexError, TypeError) as exc:
            return {
                "status": "error",
                "message": f"No se pudo obtener la lista para '{node_id}': {exc}",
                "data": "",
            }
        if not isinstance(items, list):
            return {
                "status": "error",
                "message": f"El resultado de '{source}' no contiene una lista para '{node_id}'.",
                "data": "",
            }
        max_items = int(node["max_items"])
        if len(items) > max_items:
            return {
                "status": "error",
                "message": f"El loop '{node_id}' recibió {len(items)} items; su límite es {max_items}.",
                "data": "",
            }

        concurrency = int(node.get("concurrency", 1))
        semaphore = asyncio.Semaphore(concurrency)
        stop_dispatch = asyncio.Event()
        on_failure = state.get("on_failure", "continue")

        async def run_item(index: int, item: Any) -> dict[str, Any]:
            """Run one item body while preserving per-item context.

            Args:
                index: Position of the item in the source list.
                item: Current item value.

            Returns:
                The outcome and execution context for this item.
            """
            async with semaphore:
                if stop_dispatch.is_set() or cancel_event.is_set():
                    return {"status": "not_started", "item": item, "index": index}
                item_state = {
                    **state,
                    "results": dict(state.get("results", {})),
                    "route_results": dict(state.get("route_results", {})),
                }
                item_key = f"{node_id}.{index}.{item_name}"
                item_state["results"][item_key] = _as_text(item)
                item_state["route_results"][item_key] = item
                last_result: Any = item
                item_tools: list[dict[str, Any]] = []
                item_usage: dict[str, Any] = {}
                item_provider: str | None = None
                item_model: str | None = None
                for body_node in node["body"]:
                    resolved = deepcopy(body_node)
                    resolved["args"] = self._resolve_item_refs(
                        resolved.get("args", {}), item_name, item,
                    )
                    outcome = await self._run_node(
                        resolved, item_state, cancel_event, execute_tool,
                    )
                    child_spend = outcome.get("spend") or {}
                    item_tools.extend(child_spend.get("tools", []))
                    item_provider = child_spend.get("provider") or item_provider
                    item_model = child_spend.get("model") or item_model
                    for key, value in (child_spend.get("usage") or {}).items():
                        item_usage[key] = (item_usage.get(key) or 0) + (value or 0)
                    if outcome.get("status") != "success":
                        if on_failure == "abort":
                            stop_dispatch.set()
                        return {
                            "status": outcome.get("status", "error"),
                            "index": index,
                            "item": item,
                            "message": outcome.get("message", "Falló un nodo del body."),
                            "tools": item_tools,
                            "usage": item_usage,
                            "provider": item_provider,
                            "model": item_model,
                        }
                    last_result = outcome.get("route_result", outcome.get("data", ""))
                    item_state["results"][body_node["id"]] = _as_text(outcome.get("data"))
                    item_state["route_results"][body_node["id"]] = last_result
                return {
                    "status": "success",
                    "index": index,
                    "item": item,
                    "result": last_result,
                    "tools": item_tools,
                    "usage": item_usage,
                    "provider": item_provider,
                    "model": item_model,
                }

        outcomes = await asyncio.gather(*(
            run_item(index, item) for index, item in enumerate(items)
        ))
        results: list[Any] = []
        errors: list[str] = []
        for outcome in outcomes:
            for key, value in (outcome.get("usage") or {}).items():
                spend.setdefault("usage", {})[key] = (
                    spend.setdefault("usage", {}).get(key, 0) + (value or 0)
                )
            spend.setdefault("tools", []).extend(outcome.get("tools", []))
            spend["provider"] = outcome.get("provider") or spend.get("provider")
            spend["model"] = outcome.get("model") or spend.get("model")
            if outcome["status"] == "success":
                results.append({"item": outcome["item"], "result": outcome["result"]})
            elif outcome["status"] == "not_started":
                continue
            elif outcome["status"] == "cancelled":
                return {"status": "cancelled", "message": "Cancelado.", "data": ""}
            else:
                errors.append(
                    f"Item {outcome['index']}: {outcome.get('message') or 'falló.'}"
                )
        if errors:
            return {
                "status": "error",
                "message": f"Fallaron items del loop '{node_id}': {'; '.join(errors)}",
                "data": "",
            }
        if cancel_event.is_set():
            return {"status": "cancelled", "message": "Cancelado.", "data": ""}
        return {
            "status": "success",
            "message": "Loop completado.",
            "data": results,
            "route_result": results,
        }
