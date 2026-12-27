"""Helpers for AgentInfo endpoints.

Reuses existing functions from permissions, skill_loader, tools, and mcp_helper.
Each helper returns structured data (list of dicts) for the frontend.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from backend.agent.utils.config_dir import get_skills_dir
from backend.agent.permissions import (
    dict_to_ruleset,
    evaluate,
    filter_tools,
    get_skill_permissions,
    get_template_permissions,
    get_tool_permissions,
    is_tool_allowed,
    list_agents,
)
from backend.agent.utils.skill_loader import _parse_frontmatter as parse_skill_frontmatter
from backend.agent.utils.mcp_helper import check_all_mcp_servers_health, is_internal_mcp_tool, is_mcp_tool
from backend.instances import agent

logger = logging.getLogger(__name__)

_HIDDEN_FROM_UI = frozenset({
    "query_model_capabilities",
    "rag",
    "save_user_memory",
    "search_help",
    "search_memory",
    "skill",
    "reference",
    "script",
    "template",
})
"""Native helpers never listed in the UI dropdowns (not for the user)."""


def _decode_agent_permissions(
    result: dict[str, Any],
    agent_name: str,
    permission_type: str,
) -> dict[str, Any]:
    """Decode a permission resolver response for an agent.

    Args:
        result: Contract response returned by a permission resolver.
        agent_name: Name of the agent whose permissions were resolved.
        permission_type: Human-readable permission category.

    Returns:
        The decoded permission mapping.

    Raises:
        ValueError: If resolution fails or the response data is invalid.
    """
    if result.get("status") != "success":
        raise ValueError(
            result.get("message")
            or f"Could not resolve {permission_type} for agent '{agent_name}'."
        )
    raw_data = result.get("data", "{}")
    try:
        permissions = json.loads(raw_data) if isinstance(raw_data, str) else raw_data
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(
            f"Invalid {permission_type} for agent '{agent_name}'."
        ) from exc
    if not isinstance(permissions, dict):
        raise ValueError(f"Invalid {permission_type} for agent '{agent_name}'.")
    return permissions


def get_skills_list() -> list[dict[str, str]]:
    """Scan skills directory and return structured list.

    For each subfolder containing a ``SKILL.md``, reads the frontmatter
    and returns ``{"name": <folder_name>, "description": <description>}``.

    Returns:
        List of skill dicts with ``name`` and ``description`` keys.
    """
    skills_dir = get_skills_dir()
    if not skills_dir.is_dir():
        return []

    result: list[dict[str, str]] = []
    for item in sorted(os.listdir(str(skills_dir))):
        skill_path = skills_dir / item
        if not skill_path.is_dir():
            continue

        skill_md = skill_path / "SKILL.md"
        if not skill_md.is_file():
            continue

        try:
            with open(str(skill_md), encoding="utf-8") as f:
                content = f.read()
        except (OSError, UnicodeDecodeError) as e:
            logger.warning("Error leyendo %s: %s", skill_md, e)
            continue

        fm = parse_skill_frontmatter(content)
        description = fm.get("description", "")
        if description:
            result.append({"name": item, "description": description})

    return result


def get_templates_list() -> list[dict[str, str]]:
    """Scan templates directory and return structured list.

    Returns:
        List of template dicts with ``name`` and ``description`` keys.
    """
    try:
        from backend.agent.utils.template_loader import list_templates

        return list_templates()
    except Exception as e:
        logger.warning("Error listando templates: %s", e)
        return []


def get_tools_list(include_mcp: bool = False) -> list[dict[str, Any]]:
    """Return all available tools from the agent's registry.

    Reads the already-built ``_tools_registry`` (native + external tools)
    **without** applying any permission filtering. MCP tools are excluded
    by default because they are managed separately via the MCP endpoint.
    Internal helpers and system-provided memory tools are never listed:
    they are not selectable resources in the UI.

    Args:
        include_mcp: When ``True``, MCP tools are listed too (the router
            panel needs them to pick which ones the router may use).

    Returns:
        List of tool dicts with ``name``, ``description`` and ``parameters`` (the JSON
        Schema of its arguments, as the router receives it) keys.
    """
    if agent is None or agent.tools is None:
        return []

    registry = getattr(agent.tools, "_tools_registry", [])
    result: list[dict[str, Any]] = []
    for entry in registry:
        func = entry.get("function", {})
        name = func.get("name", "")
        description = func.get("description", "")
        if name in _HIDDEN_FROM_UI:
            continue
        if is_internal_mcp_tool(name):
            continue
        if name and (include_mcp or not is_mcp_tool(name)):
            result.append({
                "name": name,
                "description": description,
                "parameters": func.get("parameters") or {"type": "object", "properties": {}, "required": []},
            })
    return result


def get_agents_list() -> list[dict[str, Any]]:
    """Return sub-agents with display metadata and their effective resources.

    Reuses ``list_agents()`` from permissions, which reads the agents
    directory and parses frontmatter for display and model metadata. Each
    agent's effective YAML permissions are expanded to the resource names
    available in the current runtime for display in the chat resources panel.

    Returns:
        List of agent dicts with ``name``, ``description`` and optional
        ``color`` and ``resources`` keys.
    """
    agents_result = list_agents()
    if agents_result.get("status") != "success":
        return []
    try:
        data = json.loads(agents_result.get("data", "[]"))
    except (json.JSONDecodeError, TypeError) as e:
        logger.warning("Error parseando agentes: %s", e)
        return []

    tool_registry = (
        getattr(agent.tools, "_tools_registry", [])
        if agent is not None and agent.tools is not None
        else []
    )
    visible_tool_names = {
        tool["name"] for tool in get_tools_list(include_mcp=True) if tool.get("name")
    }
    non_mcp_tool_names = {
        tool["name"] for tool in get_tools_list(include_mcp=False) if tool.get("name")
    }
    available_agent_names = {
        item["name"] for item in data if isinstance(item.get("name"), str)
    }
    available_skill_names = {
        item["name"] for item in get_skills_list() if isinstance(item.get("name"), str)
    }
    available_template_names = {
        item["name"] for item in get_templates_list() if isinstance(item.get("name"), str)
    }
    from backend.agent.utils.rag_helpers import list_collections

    available_rag_names = set(list_collections())

    for item in data:
        agent_name = item.get("name")
        if not isinstance(agent_name, str):
            continue
        tool_permissions = _decode_agent_permissions(
            get_tool_permissions(agent_name),
            agent_name,
            "tool permissions",
        )
        skill_permissions = _decode_agent_permissions(
            get_skill_permissions(agent_name),
            agent_name,
            "skill permissions",
        )
        try:
            template_permissions = _decode_agent_permissions(
                get_template_permissions(agent_name),
                agent_name,
                "template permissions",
            )
        except ValueError:
            template_permissions = {}
        allowed_tool_specs = filter_tools(tool_registry, tool_permissions)
        allowed_tool_names = {
            spec.get("function", {}).get("name")
            for spec in allowed_tool_specs
            if isinstance(spec.get("function"), dict)
        }
        # MCP tools are all-or-nothing per server: they never appear in
        # ``tools`` (the UI shows them only as their server in ``mcp``),
        # but the server labels are derived from the full allowed set so
        # the runtime still grants every tool of the server.
        allowed_visible_tools = sorted(
            name
            for name in allowed_tool_names
            if isinstance(name, str)
            and name in visible_tool_names
            and name not in {"task", "rag", "skill", "reference", "script"}
        )
        item["resources"] = {
            "agentes": sorted(
                name
                for name in available_agent_names
                if is_tool_allowed(
                    tool_permissions,
                    "task",
                    {"agent_name": name},
                )
            ),
            "tools": [
                name for name in allowed_visible_tools if name in non_mcp_tool_names
            ],
            "skills": sorted(
                name
                for name in available_skill_names
                if evaluate(name, "*", dict_to_ruleset(skill_permissions)) == "allow"
            ),
            "rag": sorted(
                name
                for name in available_rag_names
                if is_tool_allowed(
                    tool_permissions,
                    "rag",
                    {"collection": name},
                )
            ),
            "templates": sorted(
                name
                for name in available_template_names
                if evaluate(name, "*", dict_to_ruleset(template_permissions)) == "allow"
            ),
        }
        item["resources"]["mcp"] = mcp_labels_for_tools(allowed_visible_tools)
    return data


def mcp_labels_for_tools(tool_names: list[str]) -> list[str]:
    """Map expanded tool names to their MCP server labels.

    A tool belongs to the server whose label prefixes its name
    (``<label>_<tool>``), the same convention the registry, the
    permissions and the UI picker use.

    Args:
        tool_names: Expanded tool names (as listed in ``resources``).

    Returns:
        Sorted server labels owning at least one of the tools.
    """
    try:
        from backend.agent.utils.config_dir import load_mcp_servers

        labels = [
            str(server.get("label"))
            for server in (load_mcp_servers() or [])
            if isinstance(server, dict) and server.get("label")
        ]
    except Exception as exc:
        logger.warning("No se pudieron leer los servidores MCP: %s", exc)
        return []
    names = [name for name in tool_names if isinstance(name, str) and name]
    return sorted(
        {label for label in labels for name in names if name.startswith(label + "_")}
    )


async def get_mcp_list() -> list[dict[str, str | int | None]]:
    """Check health of all configured MCP servers.

    Delegates to ``check_all_mcp_servers_health()`` which tests each
    server's connectivity and returns status (connected, failed, disabled).

    Returns:
        List of MCP server status dicts with ``label``, ``status``,
        and optionally ``error``.
    """
    return await check_all_mcp_servers_health(timeout=10.0)
