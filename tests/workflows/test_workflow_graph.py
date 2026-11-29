"""Validation and execution tests for workflow graphs and bounded loops."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from backend.agent.utils import workflow_db
from backend.agent.utils.workflow_routes import route_on_status, route_on_truthiness
from backend.agent.utils.workflow_runner import WorkflowRunner
from backend.agent.utils.workflow_validator import validate_workflow


def _conditional_workflow() -> dict[str, Any]:
    """Build a graph with one conditional branch and an explicit join.

    Returns:
        A valid graph definition.
    """
    return {
        "name": "conditional-flow",
        "nodes": [
            {"id": "inspect", "type": "tool", "tool": "inspect_file"},
            {"id": "accept", "type": "run", "run": "echo accept"},
            {"id": "reject", "type": "run", "run": "echo reject"},
            {"id": "finish", "type": "run", "run": "echo finish", "join": "all_active"},
        ],
        "edges": [
            {
                "from": "inspect",
                "route": {
                    "function": "route_on_truthiness",
                    "paths": {"true": "accept", "false": "reject"},
                },
            },
            {"from": "accept", "to": "finish"},
            {"from": "reject", "to": "finish"},
        ],
    }


def test_conditional_graph_validates_and_assigns_layers() -> None:
    """Explicit edges are normalized to deterministic execution layers."""
    result = validate_workflow(_conditional_workflow())

    assert result["status"] == "success"
    nodes = {node["id"]: node for node in result["data"]["nodes"]}
    assert nodes["inspect"]["step"] == 1
    assert nodes["accept"]["step"] == nodes["reject"]["step"] == 2
    assert nodes["finish"]["step"] == 3


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda graph: graph["edges"][0]["route"].update(function="custom"), "no permitida"),
        (lambda graph: graph["nodes"][-1].pop("join"), "join: all_active"),
        (lambda graph: graph["edges"][0]["route"]["paths"].update(true="missing"), "Rutas inválidas"),
    ],
)
def test_invalid_graph_contracts_are_rejected(mutation: Any, message: str) -> None:
    """Reject unknown route functions, missing joins, and invalid targets.

    Args:
        mutation: Mutation applied to the graph definition.
        message: Expected validation message fragment.
    """
    workflow = _conditional_workflow()
    mutation(workflow)

    result = validate_workflow(workflow)

    assert result["status"] == "error"
    assert message in result["message"]


def test_graph_cycles_are_rejected() -> None:
    """Graph edges cannot introduce cycles."""
    result = validate_workflow({
        "name": "cycle",
        "nodes": [
            {"id": "first", "type": "run", "run": "echo first"},
            {"id": "second", "type": "run", "run": "echo second"},
        ],
        "edges": [
            {"from": "first", "to": "second"},
            {"from": "second", "to": "first"},
        ],
    })

    assert result["status"] == "error"
    assert "ciclo" in result["message"]


def test_for_each_requires_a_direct_source_and_valid_item_references() -> None:
    """Bounded loops validate their source, limits, and scoped references."""
    workflow = {
        "name": "loop-flow",
        "nodes": [
            {"id": "list_files", "type": "tool", "tool": "list_files"},
            {
                "id": "read_files",
                "type": "for_each",
                "items_from": {"node": "list_files", "path": "files"},
                "item_name": "file",
                "max_items": 25,
                "concurrency": 3,
                "body": [{
                    "id": "read",
                    "type": "tool",
                    "tool": "read",
                    "args": {
                        "file_path": {
                            "$workflow_ref": {"scope": "item", "path": "file.path"},
                        },
                    },
                }],
            },
        ],
        "edges": [{"from": "list_files", "to": "read_files"}],
    }

    result = validate_workflow(workflow)

    assert result["status"] == "success"
    loop = result["data"]["nodes"][1]
    assert loop["type"] == "for_each"
    assert loop["body"][0]["args"]["file_path"]["$workflow_ref"]["path"] == "file.path"

    workflow["nodes"][1]["body"][0]["args"]["file_path"]["$workflow_ref"]["path"] = "other.path"
    assert validate_workflow(workflow)["status"] == "error"


def test_route_functions_use_typed_results() -> None:
    """Route functions inspect values rather than parsing rendered text."""
    assert route_on_truthiness({"current_node": "check", "results": {"check": False}}) == "false"
    assert route_on_status({"current_node": "check", "results": {"check": {"status": "ready"}}}) == "ready"
    with pytest.raises(TypeError):
        route_on_status({"current_node": "check", "results": {"check": '{"status":"ready"}'}})


def test_graph_runner_executes_only_the_selected_branch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run only the selected branch and execute its reachable join once.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
    """
    run_nodes: list[str] = []
    skipped: list[str] = []
    commits: list[tuple[str, str | None]] = []
    row_id = 0

    monkeypatch.setattr(workflow_db, "load_done_steps", lambda _run_id: [])
    monkeypatch.setattr(workflow_db, "invalidate_steps_after", lambda *_args: None)

    def open_step(_run_id: str, _attempt: int, _step: int, _substep: int, node_id: str, *_args: Any) -> int:
        """Return a unique simulated workflow-step row id.

        Args:
            _run_id: Workflow run identifier.
            _attempt: Current attempt number.
            _step: Workflow layer.
            _substep: Position within the layer.
            node_id: Node identifier being recorded.
            *_args: Additional database arguments ignored by the test.

        Returns:
            A unique simulated row id.
        """
        nonlocal row_id
        row_id += 1
        return row_id

    monkeypatch.setattr(workflow_db, "open_step", open_step)
    monkeypatch.setattr(
        workflow_db, "commit_step",
        lambda _row_id, result, result_json=None: commits.append((result, result_json)),
    )
    monkeypatch.setattr(workflow_db, "fail_step", lambda *_args: None)
    monkeypatch.setattr(workflow_db, "record_tool_call", lambda *_args, **_kwargs: None)

    def record_node(*args: Any, **_kwargs: Any) -> bool:
        """Record skipped nodes and report successful persistence.

        Args:
            *args: Positional node record fields.
            **_kwargs: Keyword node record fields.

        Returns:
            ``True`` to indicate the simulated record succeeded.
        """
        if args[6] == "skipped":
            skipped.append(args[4])
        return True

    monkeypatch.setattr(workflow_db, "record_node", record_node)

    runner = WorkflowRunner(agent=object())

    async def timed_node(node: dict[str, Any], *_args: Any) -> dict[str, Any]:
        """Return a simulated node outcome for the selected branch.

        Args:
            node: Workflow node being executed.
            *_args: Additional runner arguments ignored by the test.

        Returns:
            Successful result with typed route data.
        """
        run_nodes.append(node["id"])
        if node["id"] == "inspect":
            return {"status": "success", "data": "false", "route_result": False, "seconds": 0}
        return {"status": "success", "data": node["id"], "route_result": node["id"], "seconds": 0}

    runner._timed_node = timed_node  # type: ignore[method-assign]
    outcome = asyncio.run(runner._attempt_graph(
        "run-1", validate_workflow(_conditional_workflow())["data"],
        validate_workflow(_conditional_workflow())["data"]["nodes"], 1,
        asyncio.Event(), lambda *_args: asyncio.sleep(0), {},
    ))

    assert outcome["status"] == "success"
    assert run_nodes == ["inspect", "reject", "finish"]
    assert skipped == ["accept"]
    assert ("false", "false") in commits


def test_for_each_executes_body_for_each_item_in_order() -> None:
    """A bounded loop resolves item paths and returns ordered structured results."""
    runner = WorkflowRunner(agent=object())
    calls: list[str] = []

    async def execute_tool(_agent: Any, call: dict[str, Any]) -> dict[str, Any]:
        """Return the requested file path as a successful tool result.

        Args:
            _agent: Agent argument unused by this test.
            call: Tool call with the file path in its arguments.

        Returns:
            Successful tool result containing the file path.
        """
        path = call["args"]["file_path"]
        calls.append(path)
        return {"status": "success", "data": path}

    node = {
        "id": "read_files",
        "type": "for_each",
        "items_from": {"node": "list_files", "path": "files"},
        "item_name": "file",
        "max_items": 5,
        "concurrency": 2,
        "body": [{
            "id": "read",
            "type": "tool",
            "tool": "read",
            "args": {
                "file_path": {
                    "$workflow_ref": {"scope": "item", "path": "file.path"},
                },
            },
        }],
    }
    state = {
        "input": "",
        "results": {},
        "route_results": {"list_files": {"files": [{"path": "a.txt"}, {"path": "b.txt"}]}},
        "on_failure": "continue",
    }
    spend: dict[str, Any] = {}
    outcome = asyncio.run(runner._run_for_each_node(
        node, state, asyncio.Event(), execute_tool, spend,
    ))

    assert outcome["status"] == "success"
    assert calls == ["a.txt", "b.txt"]
    assert outcome["route_result"] == [
        {"item": {"path": "a.txt"}, "result": "a.txt"},
        {"item": {"path": "b.txt"}, "result": "b.txt"},
    ]
