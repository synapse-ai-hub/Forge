"""YAML schema validation for deterministic workflows (DAGs).

User-friendly source of truth. Same ``step`` means parallel with barrier,
different ``step`` means sequential. No LangGraph dependency.

A workflow may carry a ``schedule`` block (a scheduled task): ``enabled`` and a
list of ``slots``, each with a ``time`` (``HH:MM``) and the ``days`` it runs
(0 = Sunday .. 6 = Saturday). The first slot is the main one; the others are
repetitions.
"""

from __future__ import annotations

import os
import re
from typing import Any

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_PROMPT_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_NODE_TYPES = ("agent", "tool", "rag", "run")
_GRAPH_NODE_TYPES = (*_NODE_TYPES, "for_each")
_ON_FAILURE = ("continue", "abort")
_RUN_TIMEOUT_MIN_MS = 1000
_RUN_TIMEOUT_MAX_MS = 300000
_RUN_TIMEOUT_DEFAULT_MS = 30000
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def normalize_schedule(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Validate and normalize the ``schedule`` block of a workflow.

    Args:
        raw: The ``schedule`` value read from the YAML (``None`` when absent).

    Returns:
        ``(schedule, None)`` with ``{"enabled": bool, "slots": [{"time", "days"}]}``
        (or ``None`` when there is no schedule), or ``(None, message)`` when it is invalid.
    """
    if raw is None:
        return None, None
    if not isinstance(raw, dict):
        return None, "Campo 'schedule' inválido: debe ser un objeto con 'enabled' y 'slots'."
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        return None, "Campo 'schedule.enabled' debe ser true o false."
    slots_raw = raw.get("slots")
    if not isinstance(slots_raw, list) or not slots_raw:
        return None, "Campo 'schedule.slots' debe ser una lista con al menos un horario."
    slots: list[dict[str, Any]] = []
    for i, slot in enumerate(slots_raw):
        if not isinstance(slot, dict):
            return None, f"Horario {i} de 'schedule.slots' inválido: debe ser un objeto con 'time' y 'days'."
        time_value = slot.get("time")
        if not isinstance(time_value, str) or not _TIME_RE.match(time_value):
            return None, f"Horario {i} de 'schedule.slots' con 'time' inválido (formato HH:MM)."
        days = slot.get("days")
        if (
            not isinstance(days, list)
            or not days
            or any(isinstance(d, bool) or not isinstance(d, int) or d < 0 or d > 6 for d in days)
        ):
            return None, f"Horario {i} de 'schedule.slots' con 'days' inválido (lista de 0 a 6, 0 = domingo)."
        slots.append({"time": time_value, "days": sorted(set(days))})
    return {"enabled": enabled, "slots": slots}, None


def _valid_run_workdir(workdir: str) -> bool:
    """Check a run node workdir stays inside the process working directory.

    Rejects absolute paths (posix, Windows drive letters, ``~``) and
    traversal, then verifies with ``realpath`` containment.

    Args:
        workdir: Relative working directory from the YAML.

    Returns:
        ``True`` when it resolves inside the working directory.
    """
    try:
        if not isinstance(workdir, str) or not workdir.strip():
            return False
        clean = workdir.strip().replace("\\", "/")
        if not clean or clean.startswith("/") or clean.startswith("~"):
            return False
        if re.match(r"^[a-zA-Z]:", clean):
            return False
        if ".." in clean.split("/"):
            return False
        base = os.path.realpath(os.getcwd())
        full = os.path.realpath(os.path.join(base, clean))
        return os.path.commonpath([base, full]) == base
    except Exception:
        return False


def validate_workflow(data: dict[str, Any]) -> dict[str, Any]:
    """Validate a parsed workflow YAML dict.

    Args:
        data: Parsed YAML of the workflow.

    Returns:
        Contract dict ``{status, message, data, usage}``. On success,
        ``data`` holds the normalized workflow.
    """
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "total_time": 0}
    if not isinstance(data, dict):
        return {"status": "error", "message": "El workflow debe ser un objeto YAML.", "data": None, "usage": usage}
    nodes = data.get("nodes")
    is_graph = (
        "edges" in data
        or "schema_version" in data
        or (
            isinstance(nodes, list)
            and any(isinstance(node, dict) and node.get("type") == "for_each" for node in nodes)
        )
    )
    if is_graph:
        return _validate_graph_workflow(data)

    return _validate_legacy_workflow(data)


def _validate_legacy_workflow(data: dict[str, Any]) -> dict[str, Any]:
    """Validate a sequential workflow definition.

    Args:
        data: Parsed workflow definition.

    Returns:
        Standard workflow validation response with normalized data on success.
    """
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "total_time": 0}
    if not isinstance(data, dict):
        return {"status": "error", "message": "El workflow debe ser un objeto YAML.", "data": None, "usage": usage}

    name = str(data.get("name", "")).strip()
    if not _NAME_RE.match(name):
        return {"status": "error", "message": "Campo 'name' inválido. Usá minúsculas, números, guiones.", "data": None, "usage": usage}

    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return {"status": "error", "message": "El workflow debe tener al menos un nodo en 'nodes'.", "data": None, "usage": usage}

    retries_default = data.get("retries", 2)
    if not isinstance(retries_default, int) or retries_default < 0 or retries_default > 10:
        return {"status": "error", "message": "Campo 'retries' debe ser entero entre 0 y 10.", "data": None, "usage": usage}

    on_failure = str(data.get("on_failure", "continue")).strip()
    if on_failure not in _ON_FAILURE:
        return {"status": "error", "message": "Campo 'on_failure' debe ser 'continue' o 'abort'.", "data": None, "usage": usage}

    raw_inputs = data.get("inputs", [])
    if not isinstance(raw_inputs, list):
        return {"status": "error", "message": "Campo 'inputs' debe ser una lista de nombres de argumentos obligatorios.", "data": None, "usage": usage}
    inputs: list[str] = []
    reserved_state_keys = {"input", "results", "errors", "workflow", "route_results", "on_failure"}
    for argument in raw_inputs:
        if not isinstance(argument, str) or not _REF_RE.fullmatch(argument):
            return {"status": "error", "message": "Cada elemento de 'inputs' debe ser un nombre válido.", "data": None, "usage": usage}
        if argument in reserved_state_keys:
            return {"status": "error", "message": f"El argumento '{argument}' está reservado por el estado del workflow.", "data": None, "usage": usage}
        if argument in inputs:
            return {"status": "error", "message": f"El argumento '{argument}' está duplicado en 'inputs'.", "data": None, "usage": usage}
        inputs.append(argument)

    schedule, schedule_error = normalize_schedule(data.get("schedule"))
    if schedule_error:
        return {"status": "error", "message": schedule_error, "data": None, "usage": usage}
    if schedule and schedule["enabled"] and inputs:
        return {"status": "error", "message": "Un workflow programado no puede requerir argumentos de entrada.", "data": None, "usage": usage}

    seen_ids: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            return {"status": "error", "message": f"Nodo {i} inválido: debe ser un objeto.", "data": None, "usage": usage}
        nid = str(node.get("id", "")).strip()
        if not nid or nid in seen_ids:
            return {"status": "error", "message": f"Nodo {i} con 'id' vacío o duplicado.", "data": None, "usage": usage}
        seen_ids.add(nid)
        ntype = str(node.get("type", "")).strip()
        if ntype not in _NODE_TYPES:
            return {"status": "error", "message": f"Nodo '{nid}' con 'type' inválido. Usá agent, tool, rag o run.", "data": None, "usage": usage}
        step = node.get("step")
        if not isinstance(step, int) or step < 1:
            return {"status": "error", "message": f"Nodo '{nid}' con 'step' inválido. Debe ser entero desde 1.", "data": None, "usage": usage}
        nretries = node.get("retries", retries_default)
        if not isinstance(nretries, int) or nretries < 0 or nretries > 10:
            return {"status": "error", "message": f"Nodo '{nid}' con 'retries' inválido.", "data": None, "usage": usage}
        if ntype == "agent" and not _REF_RE.match(str(node.get("agent_name", "")).strip()):
            return {"status": "error", "message": f"Nodo '{nid}' tipo agent requiere 'agent_name' válido.", "data": None, "usage": usage}
        if ntype == "tool" and not _REF_RE.match(str(node.get("tool", "")).strip()):
            return {"status": "error", "message": f"Nodo '{nid}' tipo tool requiere 'tool' válido.", "data": None, "usage": usage}
        if ntype == "rag" and not _REF_RE.match(str(node.get("collection", "")).strip()):
            return {"status": "error", "message": f"Nodo '{nid}' tipo rag requiere 'collection' válida.", "data": None, "usage": usage}
        prompt_file = str(node.get("prompt_file", "") or "").strip() if ntype == "agent" else ""
        if prompt_file and not _PROMPT_FILE_RE.match(prompt_file):
            return {"status": "error", "message": f"Nodo '{nid}' con 'prompt_file' inválido. Usá el nombre del archivo jinja, sin extensión ni rutas.", "data": None, "usage": usage}
        run_raw = node.get("run", "")
        run_cmd = run_raw.strip() if isinstance(run_raw, str) else ""
        if ntype == "run" and not run_cmd:
            return {"status": "error", "message": f"Nodo '{nid}' tipo run requiere 'run' con el comando.", "data": None, "usage": usage}
        run_timeout = node.get("timeout", _RUN_TIMEOUT_DEFAULT_MS)
        if ntype == "run":
            if isinstance(run_timeout, bool) or not isinstance(run_timeout, int):
                return {"status": "error", "message": f"Nodo '{nid}' con 'timeout' inválido. Entero en ms.", "data": None, "usage": usage}
            if run_timeout < _RUN_TIMEOUT_MIN_MS or run_timeout > _RUN_TIMEOUT_MAX_MS:
                return {"status": "error", "message": f"Nodo '{nid}' con 'timeout' fuera de rango (1000-300000 ms).", "data": None, "usage": usage}
        else:
            run_timeout = _RUN_TIMEOUT_DEFAULT_MS
        run_workdir = str(node.get("workdir", "") or "").strip()
        if ntype == "run" and run_workdir and not _valid_run_workdir(run_workdir):
            return {"status": "error", "message": f"Nodo '{nid}' con 'workdir' inválido. Relativo sin '..'.", "data": None, "usage": usage}
        if ntype != "run":
            run_workdir = ""
            run_cmd = ""
        normalized.append({
            "id": nid,
            "type": ntype,
            "step": step,
            "retries": nretries,
            "agent_name": str(node.get("agent_name", "")).strip(),
            "prompt": str(node.get("prompt", "")),
            "prompt_file": prompt_file,
            "tool": str(node.get("tool", "")).strip(),
            "args": node.get("args") if isinstance(node.get("args"), dict) else {},
            "collection": str(node.get("collection", "")).strip(),
            "query": str(node.get("query", "")),
            "run": run_cmd,
            "timeout": run_timeout,
            "workdir": run_workdir,
        })

    normalized.sort(key=lambda n: (n["step"], n["id"]))
    steps = sorted({n["step"] for n in normalized})
    if steps != list(range(1, len(steps) + 1)):
        return {"status": "error", "message": "Los 'step' deben ser contiguos desde 1 sin huecos.", "data": None, "usage": usage}
    return {
        "status": "success",
        "message": "Workflow válido.",
        "data": {
            "name": name,
            "description": str(data.get("description", "")),
            "version": str(data.get("version", "1")),
            "retries": retries_default,
            "on_failure": on_failure,
            "inputs": inputs,
            "schedule": schedule,
            "nodes": normalized,
        },
        "usage": usage,
    }


def _validate_graph_workflow(data: dict[str, Any]) -> dict[str, Any]:
    """Validate an explicit graph and normalize its execution layers.

    Args:
        data: Workflow definition with nodes and explicit edges.

    Returns:
        The standard workflow validation contract with normalized graph data.
    """
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "total_time": 0}
    if "schema_version" in data and (
        isinstance(data.get("schema_version"), bool)
        or not isinstance(data.get("schema_version"), int)
        or data.get("schema_version") != 2
    ):
        return {
            "status": "error",
            "message": "El formato de grafo no es válido.",
            "data": None,
            "usage": usage,
        }
    raw_nodes = data.get("nodes")
    raw_edges = data.get("edges", [])
    if not isinstance(raw_nodes, list) or not raw_nodes:
        return {"status": "error", "message": "El workflow debe tener al menos un nodo en 'nodes'.", "data": None, "usage": usage}
    if any(not isinstance(node, dict) or "step" in node for node in raw_nodes):
        return {"status": "error", "message": "Los nodos de un grafo no pueden declarar 'step'.", "data": None, "usage": usage}
    if not isinstance(raw_edges, list):
        return {"status": "error", "message": "El campo 'edges' debe ser una lista.", "data": None, "usage": usage}

    node_ids = [str(node.get("id", "")).strip() for node in raw_nodes]
    if any(not node_id for node_id in node_ids) or len(set(node_ids)) != len(node_ids):
        return {"status": "error", "message": "Los nodos deben tener ids únicos y no vacíos.", "data": None, "usage": usage}
    known_ids = set(node_ids)
    outgoing: dict[str, int] = {}
    incoming: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
    edges: list[dict[str, Any]] = []

    from backend.agent.utils.workflow_routes import get_route_function

    for index, edge in enumerate(raw_edges):
        if not isinstance(edge, dict):
            return {"status": "error", "message": f"Arista {index} inválida.", "data": None, "usage": usage}
        source = edge.get("from")
        target = edge.get("to")
        route = edge.get("route")
        if not isinstance(source, str) or source not in known_ids:
            return {"status": "error", "message": f"Arista {index} referencia un nodo de origen inexistente.", "data": None, "usage": usage}
        if (target is None) == (route is None):
            return {"status": "error", "message": f"Arista {index} debe tener 'to' o 'route', pero no ambos.", "data": None, "usage": usage}
        if target is not None:
            if not isinstance(target, str) or target not in known_ids or target == source:
                return {"status": "error", "message": f"Arista {index} referencia un destino inválido.", "data": None, "usage": usage}
            normalized_edge = {"from": source, "to": target}
            incoming[target].add(source)
        else:
            if outgoing.get(source, 0):
                return {"status": "error", "message": f"El nodo '{source}' no puede tener más de una arista condicional.", "data": None, "usage": usage}
            if not isinstance(route, dict):
                return {"status": "error", "message": f"Arista condicional {index} inválida.", "data": None, "usage": usage}
            function_name = route.get("function")
            spec = get_route_function(function_name) if isinstance(function_name, str) else None
            paths = route.get("paths")
            if spec is None:
                return {"status": "error", "message": f"Función condicional no permitida en arista {index}.", "data": None, "usage": usage}
            if not isinstance(paths, dict) or not paths or any(
                not isinstance(label, str) or not label or not isinstance(destination, str) or destination not in known_ids
                for label, destination in paths.items()
            ):
                return {"status": "error", "message": f"Rutas inválidas en arista condicional {index}.", "data": None, "usage": usage}
            if spec.labels is not None and set(paths) != set(spec.labels):
                return {"status": "error", "message": f"La función '{function_name}' requiere las rutas {', '.join(spec.labels)}.", "data": None, "usage": usage}
            normalized_edge = {
                "from": source,
                "route": {"function": spec.name, "paths": dict(paths)},
            }
            for destination in paths.values():
                if destination == source:
                    return {"status": "error", "message": f"La ruta de '{source}' no puede apuntar al mismo nodo.", "data": None, "usage": usage}
                incoming[destination].add(source)
        outgoing[source] = outgoing.get(source, 0) + 1
        edges.append(normalized_edge)

    for source, count in outgoing.items():
        if count > 1 and any(edge["from"] == source and "route" in edge for edge in edges):
            return {"status": "error", "message": f"El nodo '{source}' no puede mezclar aristas normales y condicionales.", "data": None, "usage": usage}

    raw_by_id = dict(zip(node_ids, raw_nodes))
    for node_id, parents in incoming.items():
        node = raw_by_id[node_id]
        join = node.get("join")
        if len(parents) > 1 and join != "all_active":
            return {"status": "error", "message": f"El nodo '{node_id}' con varias entradas requiere join: all_active.", "data": None, "usage": usage}
        if join is not None and join != "all_active":
            return {"status": "error", "message": f"Join inválido en nodo '{node_id}'.", "data": None, "usage": usage}

    indegree = {node_id: len(parents) for node_id, parents in incoming.items()}
    layers = {node_id: 1 for node_id, degree in indegree.items() if degree == 0}
    queue = [node_id for node_id in node_ids if indegree[node_id] == 0]
    cursor = 0
    while cursor < len(queue):
        source = queue[cursor]
        cursor += 1
        for edge in edges:
            if edge["from"] != source:
                continue
            destinations = (
                [edge["to"]]
                if "to" in edge
                else list(edge["route"]["paths"].values())
            )
            for target in dict.fromkeys(destinations):
                layers[target] = max(layers.get(target, 1), layers[source] + 1)
                indegree[target] -= 1
                if indegree[target] == 0:
                    queue.append(target)
    if len(layers) != len(raw_nodes):
        return {"status": "error", "message": "El grafo contiene un ciclo.", "data": None, "usage": usage}

    legacy_nodes: list[dict[str, Any]] = []
    for raw_node, node_id in zip(raw_nodes, node_ids):
        node_type = raw_node.get("type")
        if node_type not in _GRAPH_NODE_TYPES:
            return {"status": "error", "message": f"Nodo '{node_id}' con 'type' inválido.", "data": None, "usage": usage}
        if node_type == "for_each":
            error = _validate_for_each_node(raw_node, known_ids, incoming[node_id])
            if error:
                return {"status": "error", "message": error, "data": None, "usage": usage}
            legacy_nodes.append({
                **raw_node, "type": "run", "run": "for_each", "step": layers[node_id],
            })
        else:
            legacy_nodes.append({**raw_node, "step": layers[node_id]})

    legacy = _validate_legacy_workflow({**data, "nodes": legacy_nodes, "edges": []})
    if legacy.get("status") != "success":
        return {**legacy, "usage": usage}
    normalized_by_id = {node["id"]: node for node in legacy["data"]["nodes"]}
    normalized_nodes: list[dict[str, Any]] = []
    for raw_node, node_id in zip(raw_nodes, node_ids):
        normalized = normalized_by_id[node_id]
        node_type = raw_node["type"]
        normalized["type"] = node_type
        if node_type == "for_each":
            normalized["run"] = ""
            normalized["items_from"] = dict(raw_node["items_from"])
            normalized["item_name"] = raw_node["item_name"]
            normalized["max_items"] = raw_node["max_items"]
            normalized["concurrency"] = raw_node.get("concurrency", 1)
            normalized["body"] = _normalize_for_each_body(raw_node["body"])
        if raw_node.get("join") is not None:
            normalized["join"] = raw_node["join"]
        normalized_nodes.append(normalized)

    normalized_nodes.sort(key=lambda node: (node["step"], node["id"]))
    result = legacy["data"]
    result["nodes"] = normalized_nodes
    result["edges"] = edges
    return {"status": "success", "message": "Workflow válido.", "data": result, "usage": usage}


def _validate_for_each_node(
    node: dict[str, Any],
    known_ids: set[str],
    parents: set[str],
) -> str | None:
    """Validate a bounded loop node and its item references.

    Args:
        node: Raw loop node.
        known_ids: All node ids in the graph.
        parents: Nodes with edges into this loop.

    Returns:
        A validation message, or ``None`` when valid.
    """
    node_id = str(node.get("id", ""))
    items_from = node.get("items_from")
    if not isinstance(items_from, dict):
        return f"Nodo '{node_id}' requiere items_from con node y path."
    source = items_from.get("node")
    path = items_from.get("path")
    if not isinstance(source, str) or source not in known_ids or source not in parents:
        return f"Nodo '{node_id}' debe recibir una arista desde el nodo de items."
    if not isinstance(path, str) or not path.strip():
        return f"Nodo '{node_id}' requiere una ruta items_from.path."
    item_name = node.get("item_name")
    if not isinstance(item_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", item_name):
        return f"Nodo '{node_id}' tiene item_name inválido."
    max_items = node.get("max_items")
    if isinstance(max_items, bool) or not isinstance(max_items, int) or not 1 <= max_items <= 100:
        return f"Nodo '{node_id}' requiere max_items entre 1 y 100."
    concurrency = node.get("concurrency", 1)
    if isinstance(concurrency, bool) or not isinstance(concurrency, int) or not 1 <= concurrency <= 4:
        return f"Nodo '{node_id}' tiene concurrency inválida (1-4)."
    body = node.get("body")
    if not isinstance(body, list) or not body:
        return f"Nodo '{node_id}' requiere un body con al menos un nodo."
    seen: set[str] = set()
    for body_node in body:
        if (
            not isinstance(body_node, dict)
            or body_node.get("type") not in _NODE_TYPES
            or "step" in body_node
        ):
            return f"Nodo '{node_id}' contiene un nodo de body inválido."
        body_id = str(body_node.get("id", "")).strip()
        if not body_id or body_id in seen:
            return f"Nodo '{node_id}' contiene ids de body vacíos o duplicados."
        seen.add(body_id)
        error = _validate_item_references(body_node.get("args", {}), item_name, node_id)
        if error:
            return error
    body_result = _validate_legacy_workflow({
        "name": "loop-body",
        "nodes": [{**body_node, "step": index + 1} for index, body_node in enumerate(body)],
    })
    if body_result.get("status") != "success":
        return f"Nodo '{node_id}' contiene un body inválido: {body_result['message']}"
    return None


def _validate_item_references(value: Any, item_name: str, node_id: str) -> str | None:
    """Validate scoped references inside a loop body.

    Args:
        value: Value to inspect recursively.
        item_name: Name exposed for the current loop item.
        node_id: Parent loop node id.

    Returns:
        A validation message, or ``None`` when all references are valid.
    """
    if isinstance(value, dict):
        if "$workflow_ref" in value:
            ref = value["$workflow_ref"]
            path = ref.get("path") if isinstance(ref, dict) else None
            if (
                not isinstance(ref, dict)
                or ref.get("scope") != "item"
                or not isinstance(path, str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", path)
                or not path.startswith(item_name)
                or (path != item_name and not path.startswith(f"{item_name}."))
            ):
                return f"Nodo '{node_id}' contiene una referencia de item inválida."
        for child in value.values():
            error = _validate_item_references(child, item_name, node_id)
            if error:
                return error
    elif isinstance(value, list):
        for child in value:
            error = _validate_item_references(child, item_name, node_id)
            if error:
                return error
    return None


def _normalize_for_each_body(body: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize body nodes through the standard legacy node validator.

    Args:
        body: Validated loop body nodes.

    Returns:
        Normalized body nodes in their declared order.
    """
    workflow = _validate_legacy_workflow({
        "name": "loop-body",
        "nodes": [{**node, "step": index + 1} for index, node in enumerate(body)],
    })
    if workflow.get("status") != "success":
        return []
    return workflow["data"]["nodes"]
