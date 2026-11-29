"""Jinja user prompts of workflow agent nodes (``prompt_file``)."""

from pathlib import Path
from typing import Any

import pytest
from jinja2 import Environment, StrictUndefined

from backend.agent.agent import Agent
from backend.agent.utils import prompt_loader
from backend.agent.utils import workflow_loader
from backend.agent.utils.workflow_validator import validate_workflow


@pytest.fixture()
def prompts_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the prompts folder of the workflows to a temporary directory.

    Args:
        tmp_path: Temporary directory of the test.
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        The temporary directory.
    """
    monkeypatch.setattr(workflow_loader, "get_workflow_prompts_dir", lambda: tmp_path)
    return tmp_path


def _workflow(**node: Any) -> dict[str, Any]:
    """Build a workflow with one agent node.

    Args:
        **node: Fields that override the defaults of the node.

    Returns:
        The workflow dict, ready to validate.
    """
    base = {"id": "a", "type": "agent", "step": 1, "agent_name": "x", "final": True}
    return {"name": "w", "nodes": [{**base, **node}]}


def test_jinja_prompt_is_loaded_as_source(prompts_dir: Path) -> None:
    """A workflow Jinja prompt is loaded without pre-rendering.

    Args:
        prompts_dir: Temporary folder the workflows read their prompt files from.
    """
    template = "Revisá el tema {{ topic }}."
    (prompts_dir / "revisar.jinja").write_text(template, encoding="utf-8")
    result = workflow_loader.load_prompt_file("revisar")
    assert result["status"] == "success"
    assert result["data"] == template


@pytest.mark.parametrize("name", ["../x", "a/b", "a.b", ""])
def test_invalid_names_are_rejected(prompts_dir: Path, name: str) -> None:
    """Invalid names are rejected.

    Args:
        prompts_dir: Temporary folder the workflows read their prompt files from.
        name: Value of ``name`` for this case, from ``pytest.mark.parametrize``.
    """
    assert workflow_loader.load_prompt_file(name)["status"] == "error"


def test_missing_and_invalid_templates_report_why(prompts_dir: Path) -> None:
    """Missing and broken files report why.

    Args:
        prompts_dir: Temporary folder the workflows read their prompt files from.
    """
    assert "No existe" in workflow_loader.load_prompt_file("nada")["message"]
    (prompts_dir / "roto.jinja").write_text("{% if %}", encoding="utf-8")
    assert "Jinja válido" in workflow_loader.load_prompt_file("roto")["message"]


def test_agent_prompt_renders_workflow_template_with_inputs(
    prompts_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Render a namespaced workflow Jinja template through ``Agent.prompt``.

    Args:
        prompts_dir: Temporary folder used for workflow prompt templates.
        monkeypatch: Pytest monkeypatch fixture.
    """
    (prompts_dir / "revisar.jinja").write_text("Entrada: {{ input }}", encoding="utf-8")
    monkeypatch.setattr(prompt_loader, "get_workflow_prompts_dir", lambda: prompts_dir)
    instance = object.__new__(Agent)
    instance._prompt_env = Environment(
        loader=prompt_loader.build_prompt_loader(),
        undefined=StrictUndefined,
        autoescape=False,
    )

    assert Agent.prompt(instance, "workflow:revisar", input="astronomía") == "Entrada: astronomía"


def test_previous_node_results_are_rendered_as_context() -> None:
    """The runner keeps appending complete results from previous nodes."""
    from backend.agent.utils.workflow_runner import WorkflowRunner

    assert WorkflowRunner._build_context({"draft": "texto generado"}) == (
        "### draft\ntexto generado"
    )


def test_validator_keeps_prompt_file_only_for_agent_nodes() -> None:
    """Validator keeps prompt file only for agent nodes."""
    ok = validate_workflow(_workflow(prompt_file="revisar"))
    assert ok["status"] == "success"
    assert ok["data"]["nodes"][0]["prompt_file"] == "revisar"
    other = validate_workflow({"name": "w", "nodes": [
        {"id": "t", "type": "tool", "step": 1, "tool": "read", "prompt_file": "x", "final": True}]})
    assert other["data"]["nodes"][0]["prompt_file"] == ""
    assert validate_workflow(_workflow(prompt_file="../hack"))["status"] == "error"


def test_validator_accepts_only_required_workflow_inputs() -> None:
    """Input names are normalized as required fields and schedules cannot ask for them."""
    workflow = _workflow()
    workflow["inputs"] = ["topic"]
    result = validate_workflow(workflow)
    assert result["status"] == "success"
    assert result["data"]["inputs"] == ["topic"]

    scheduled = {
        **workflow,
        "schedule": {"enabled": True, "slots": [{"time": "09:00", "days": [1]}]},
    }
    assert validate_workflow(scheduled)["status"] == "error"
