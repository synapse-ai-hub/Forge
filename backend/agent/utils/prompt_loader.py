"""Locate built-in and workflow Jinja prompt templates.

Prompts live grouped by scope (``prompts/router/``, ``prompts/includes/``,
...); names are unique across folders, so a bare ``{name}.jinja`` lookup
and ``{% include %}`` resolve without folder prefixes. Workflow-owned prompts
are loaded separately through the ``workflow:<name>`` namespace.
"""

from __future__ import annotations

import os

from jinja2 import ChoiceLoader, FileSystemLoader, PrefixLoader

from backend.agent.utils.config_dir import get_workflow_prompts_dir

_PROMPTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts"
)


def prompt_searchpath() -> list[str]:
    """Search path for Jinja prompt templates (root plus every subfolder).

    Returns:
        The prompts root followed by every subfolder, sorted.
    """
    paths = [_PROMPTS_DIR]
    for root, dirs, _files in os.walk(_PROMPTS_DIR):
        for name in sorted(dirs):
            paths.append(os.path.join(root, name))
    return paths


def build_prompt_loader() -> ChoiceLoader:
    """Build the prompt loader, including namespaced workflow templates.

    Returns:
        Choice loader for built-in and workflow prompt templates.
    """
    return ChoiceLoader([
        PrefixLoader({
            "workflow": FileSystemLoader(str(get_workflow_prompts_dir())),
        }, delimiter=":"),
        FileSystemLoader(prompt_searchpath()),
    ])


def find_prompt_file(prompt_name: str) -> str | None:
    """Locate a built-in or namespaced workflow prompt template.

    Args:
        prompt_name: Template name without ``.jinja``; workflow prompts use
            the ``workflow:`` prefix.

    Returns:
        The full path of the first match, or ``None`` if not found.
    """
    if prompt_name.startswith("workflow:"):
        name = prompt_name.removeprefix("workflow:")
        if not name or not all(char.isalnum() or char in "_-" for char in name):
            return None
        target = get_workflow_prompts_dir() / f"{name}.jinja"
        return str(target) if target.is_file() else None

    target = f"{prompt_name}.jinja"
    for root, _dirs, files in os.walk(_PROMPTS_DIR):
        if target in files:
            return os.path.join(root, target)
    return None
