"""Allowlisted, deterministic route functions for workflow graphs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RouteFunctionSpec:
    """Describe a route function exposed to workflow definitions."""

    name: str
    description: str
    function: Callable[[dict[str, Any]], str]
    state_requirements: tuple[str, ...]
    labels: tuple[str, ...] | None = None


def route_on_truthiness(state: dict[str, Any]) -> str:
    """Select a path based on the current node's typed result.

    Args:
        state: Route state containing ``current_node`` and its result mapping.

    Returns:
        ``"true"`` for a truthy result, otherwise ``"false"``.

    Raises:
        KeyError: If the current node has no result.
        TypeError: If the state is malformed.
    """
    current_node = state.get("current_node")
    results = state.get("results")
    if not isinstance(current_node, str) or not isinstance(results, dict):
        raise TypeError("Route state requires current_node and results.")
    if current_node not in results:
        raise KeyError(f"No result is available for node '{current_node}'.")
    return "true" if bool(results[current_node]) else "false"


def route_on_status(state: dict[str, Any]) -> str:
    """Select a path from the current node result's string ``status`` field.

    Args:
        state: Route state containing ``current_node`` and its result mapping.

    Returns:
        The result object's ``status`` value.

    Raises:
        KeyError: If the current node has no result.
        TypeError: If the state, result, or status has the wrong type.
    """
    current_node = state.get("current_node")
    results = state.get("results")
    if not isinstance(current_node, str) or not isinstance(results, dict):
        raise TypeError("Route state requires current_node and results.")
    if current_node not in results:
        raise KeyError(f"No result is available for node '{current_node}'.")
    result = results[current_node]
    if not isinstance(result, dict):
        raise TypeError("route_on_status requires an object result.")
    status = result.get("status")
    if not isinstance(status, str) or not status:
        raise TypeError("route_on_status requires a non-empty string status.")
    return status


ROUTE_FUNCTIONS: dict[str, RouteFunctionSpec] = {
    "route_on_truthiness": RouteFunctionSpec(
        name="route_on_truthiness",
        description="Elige true o false según el valor JSON del nodo actual.",
        function=route_on_truthiness,
        state_requirements=("El resultado del nodo actual debe estar disponible.",),
        labels=("true", "false"),
    ),
    "route_on_status": RouteFunctionSpec(
        name="route_on_status",
        description="Elige la ruta cuyo label coincide con result.status.",
        function=route_on_status,
        state_requirements=("El resultado debe ser un objeto con status de tipo string.",),
    ),
}


def get_route_function(name: str) -> RouteFunctionSpec | None:
    """Return a registered route function by name.

    Args:
        name: Route function name.

    Returns:
        The registered specification, or ``None`` when it is not allowlisted.
    """
    return ROUTE_FUNCTIONS.get(name)


def list_route_functions() -> list[dict[str, Any]]:
    """Return prompt-safe descriptions without exposing callables.

    Returns:
        The registered names, descriptions, state requirements, and labels.
    """
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "state_requirements": list(spec.state_requirements),
            "labels": list(spec.labels or ()),
        }
        for spec in ROUTE_FUNCTIONS.values()
    ]
