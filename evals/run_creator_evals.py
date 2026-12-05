"""Run creator evaluation cases through the real browser interface."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

from playwright.async_api import (
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Request,
    Response,
    async_playwright,
)


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agent.agent import Agent
from backend.agent.utils.decision import DECISION_CLOSE_THRESHOLD
from backend.agent.utils.rate_limit_handler import classify_error_category
from evals.capture_sessions import record_creator_run
from evals.decisions_api import DecisionsApiError, get_decisions_model, request_decisions
from evals.google_llm import GoogleLlmError, generate_google_content
from evals.operation_delay import (
    DEFAULT_OPERATION_DELAY_SECONDS,
    ModelOperationDelay,
)
from evals.schema import (
    CREATOR_FOLDERS,
    CREATOR_KINDS,
    DATASET_COLUMNS,
    EVALS_ROOT,
    SIMULATOR_MODEL,
)


DEFAULT_TURN_TIMEOUT_SECONDS = 300.0
DEFAULT_CASE_TIMEOUT_SECONDS = 1800.0
DEFAULT_MAX_CREATOR_TURNS = 12
SIMULATED_USER_REPLY_THRESHOLD = DECISION_CLOSE_THRESHOLD

_PAGE_BY_FOLDER = {
    "agents": "agent.html",
    "skills": "skill.html",
    "tools": "tool.html",
    "workflows": "workflow.html",
}
_NAME_SELECTOR = {
    "agents": "#agent-name",
    "skills": "#name",
    "tools": "#tool-name",
    "workflows": "#workflow-name",
}
_DESCRIPTION_SELECTOR = {
    "agents": "#agent-descripcion",
    "skills": "#descripcion",
    "tools": "#tool-descripcion",
    "workflows": "#workflow-descripcion",
}
_RESOURCE_SELECTORS = {
    "agents": {
        "agents": "#agent-agentes",
        "tools": "#agent-tools",
        "skills": "#agent-skills",
        "rag": "#agent-rag",
    },
    "workflows": {
        "agents": "#workflow-agentes",
        "tools": "#workflow-tools",
        "rag": "#workflow-rag",
    },
}
_FIELD_TYPES = frozenset({"string", "number", "boolean", "object", "array"})
_ATTACHMENT_PATTERN = re.compile(r"fixtures/adjuntos/[A-Za-z0-9._/-]+")
_FORM_FIELD_LABELS = (
    "Sub-agentes para delegar",
    "Argumentos de tools",
    "Datos externos",
    "Programación",
    "Sub-agentes",
    "Parámetros",
    "Nombre",
    "Agentes",
    "Tools",
    "Skills",
    "RAG",
    "Color",
    "Adjuntos",
)
_FORM_FIELD_PATTERN = re.compile(
    r"(?<![\w-])("
    + "|".join(re.escape(label) for label in _FORM_FIELD_LABELS)
    + r"):\s*",
    re.IGNORECASE,
)
_TOOL_DECLARATION_PATTERN = re.compile(
    r"(?P<names>[a-zA-Z_][a-zA-Z0-9_-]*(?:\s*,\s*[a-zA-Z_][a-zA-Z0-9_-]*)*)"
    r"\s*\((?P<metadata>[^()]*)\)"
)


class EvaluationRunError(Exception):
    """A browser-driven creator evaluation could not continue."""


@dataclass
class CreatorRunState:
    """State collected while one case is being driven in the browser."""

    creator_id: str | None = None
    transcript: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    run_status: str = "failed"
    run_error: str = ""


def _read_cases(folder: str, selected_ids: list[str] | None) -> list[dict[str, str]]:
    """Read and validate the selected creator cases.

    Args:
        folder: Plural creator folder name.
        selected_ids: Optional case IDs to run, in the requested order.

    Returns:
        Dataset rows selected for this run.

    Raises:
        OSError: If the dataset cannot be read.
        csv.Error: If the dataset is malformed.
        ValueError: If required columns or requested case IDs are missing.
    """
    path = EVALS_ROOT / folder / "dataset.csv"
    with path.open("r", encoding="utf-8-sig", newline="") as dataset_file:
        reader = csv.DictReader(dataset_file)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: falta la fila de encabezados.")
        missing = set(DATASET_COLUMNS).difference(reader.fieldnames)
        if missing:
            raise ValueError(f"{path}: faltan columnas: {', '.join(sorted(missing))}.")
        rows = list(reader)

    if not selected_ids:
        return rows
    by_id = {row["case_id"]: row for row in rows}
    unknown = [case_id for case_id in selected_ids if case_id not in by_id]
    if unknown:
        raise ValueError(f"{path}: case_id desconocido: {', '.join(unknown)}.")
    return [by_id[case_id] for case_id in selected_ids]


def _extract_initial_message(user_request: str) -> str:
    """Extract the first user message already specified in the dataset.

    Args:
        user_request: Full multi-turn script from the dataset row.

    Returns:
        Exact message assigned to turn one.

    Raises:
        EvaluationRunError: If turn one or its quoted message is malformed.
    """
    first_turn = next(
        (line for line in user_request.splitlines() if line.startswith("TURNO 1")),
        None,
    )
    if first_turn is None:
        raise EvaluationRunError("El dataset no define TURNO 1 en user_request.")
    marker = re.match(r"TURNO\s+1\b[^:]*:\s*", first_turn)
    if marker is None:
        raise EvaluationRunError("No se pudo interpretar el encabezado de TURNO 1.")

    quoted_message = first_turn[marker.end():].lstrip()
    if not quoted_message:
        raise EvaluationRunError("TURNO 1 no contiene un mensaje.")
    quote_pairs = {
        "\u00ab": "\u00bb",
        "\u201c": "\u201d",
        "\u2018": "\u2019",
        '"': '"',
    }
    opening_quote = quoted_message[0]
    closing_quote = quote_pairs.get(opening_quote)
    if closing_quote is None:
        raise EvaluationRunError("El mensaje de TURNO 1 no tiene comillas reconocidas.")
    end = quoted_message.find(closing_quote, 1)
    if end < 0:
        raise EvaluationRunError("El mensaje de TURNO 1 no tiene comilla de cierre.")
    message = quoted_message[1:end].strip()
    if not message:
        raise EvaluationRunError("El mensaje de TURNO 1 está vacío.")
    return message


def _form_fields(preconditions: str) -> dict[str, str]:
    """Read the labelled FORMULARIO line from dataset preconditions.

    Args:
        preconditions: Preconditions text from the dataset row.

    Returns:
        Form field values keyed by their case-folded Spanish labels.

    Raises:
        EvaluationRunError: If the case has no labelled form specification.
    """
    form_line = next(
        (
            line.strip()
            for line in preconditions.splitlines()
            if line.strip().startswith("FORMULARIO:")
        ),
        None,
    )
    if form_line is None:
        raise EvaluationRunError("El dataset no contiene la línea FORMULARIO.")

    form_description = form_line.partition(":")[2]
    matches = list(_FORM_FIELD_PATTERN.finditer(form_description))
    fields: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(form_description)
        value = form_description[match.end():end].strip()
        if value.endswith("."):
            value = value[:-1].rstrip()
        fields[match.group(1).casefold()] = value
    if "nombre" not in fields:
        raise EvaluationRunError("La línea FORMULARIO no define el nombre.")
    return fields


def _parse_form_list(value: str | None) -> list[str]:
    """Parse a comma-separated form selection, mapping explicit none values to empty.

    Args:
        value: Dataset value for a resource selection.

    Returns:
        Selected resource names in their dataset order.
    """
    if value is None:
        return []
    normalized = value.strip().casefold()
    if (
        not normalized
        or normalized.startswith(("ningun", "ninguna", "no "))
        or normalized == "no"
    ):
        return []
    return [name.strip() for name in value.split(",") if name.strip()]


def _parse_declarations(value: str | None, external: bool = False) -> list[dict[str, Any]]:
    """Parse tool parameter or external-data declarations from the dataset.

    Args:
        value: Dataset value containing the declarations.
        external: Whether these are external data fields rather than call parameters.

    Returns:
        Form declarations in dataset order.

    Raises:
        EvaluationRunError: If a declaration names an unsupported field type.
    """
    if value is None or value.strip().casefold().startswith(("no indicado", "ningun", "ninguna")):
        return []

    declarations: list[dict[str, Any]] = []
    for match in _TOOL_DECLARATION_PATTERN.finditer(value):
        metadata = match.group("metadata").strip()
        type_match = re.search(
            r"\b(string|number|boolean|object|array)\b",
            metadata,
            re.IGNORECASE,
        )
        field_type = type_match.group(1).lower() if type_match else "string"
        if field_type not in _FIELD_TYPES:
            raise EvaluationRunError(f"Tipo de campo no admitido: {field_type}.")

        quoted_description = re.search(r'"([^"]*)"', metadata)
        if quoted_description:
            description = quoted_description.group(1).strip()
        else:
            description = metadata
            if type_match:
                description = description[:type_match.start()] + description[type_match.end():]
            description = re.sub(
                r"\brequerid[oa]s?\b|\bopcional\b",
                "",
                description,
                flags=re.IGNORECASE,
            ).strip(" ,;.")

        required = (
            not external
            and re.search(r"\brequerid[oa]s?\b", metadata, re.IGNORECASE) is not None
        )
        for field_name in match.group("names").split(","):
            declarations.append(
                {
                    "name": field_name.strip(),
                    "type": field_type,
                    "description": description,
                    "required": required,
                }
            )
    return declarations


def _parse_tool_arguments(value: str | None) -> dict[str, dict[str, Any]]:
    """Parse fixed tool arguments from a JSON object in the form specification.

    Args:
        value: Dataset value for fixed tool arguments.

    Returns:
        Tool argument mappings, or an empty mapping when none are specified.

    Raises:
        EvaluationRunError: If the declared arguments are not a JSON object.
    """
    if value is None or value.strip().casefold().startswith(("ningun", "ninguna", "no ")):
        return {}
    try:
        parsed, _ = json.JSONDecoder().raw_decode(value.lstrip())
    except json.JSONDecodeError as exc:
        raise EvaluationRunError(f"Argumentos de tools inválidos en FORMULARIO: {exc}") from exc
    if not isinstance(parsed, dict) or any(
        not isinstance(tool_name, str) or not isinstance(arguments, dict)
        for tool_name, arguments in parsed.items()
    ):
        raise EvaluationRunError("Los argumentos de tools deben mapear nombres a objetos.")
    return parsed


def _parse_form_setup(folder: str, preconditions: str) -> dict[str, Any]:
    """Build and validate creator form values directly from dataset preconditions.

    Args:
        folder: Plural creator folder name.
        preconditions: Preconditions text from the dataset row.

    Returns:
        Validated setup values for the creator page.

    Raises:
        EvaluationRunError: If the form specification is incomplete or invalid.
    """
    fields = _form_fields(preconditions)
    raw_name = fields["nombre"].strip()
    name = "" if raw_name.casefold().startswith("(vac") else raw_name.split()[0]
    if name.startswith("("):
        name = ""

    color: str | None = None
    color_value = fields.get("color", "").strip()
    if color_value and not color_value.casefold().startswith(("ningun", "ninguna", "no ")):
        color_match = re.search(r"#[0-9A-Fa-f]{6}", color_value)
        if color_match is None:
            raise EvaluationRunError(f"Color inválido en FORMULARIO: {color_value}")
        color = color_match.group(0)

    subagents = fields.get("sub-agentes para delegar", fields.get("sub-agentes"))
    resources = {
        "agents": _parse_form_list(subagents or fields.get("agentes")),
        "tools": _parse_form_list(fields.get("tools")),
        "skills": _parse_form_list(fields.get("skills")),
        "rag": _parse_form_list(fields.get("rag")),
    }

    schedule: dict[str, Any] | None = None
    schedule_value = fields.get("programación", "")
    if schedule_value and not schedule_value.casefold().startswith("no"):
        time_match = re.search(r"\b(\d{2}:\d{2})\b", schedule_value)
        days_match = re.search(r"\bdays\s+([0-6](?:\s*,\s*[0-6])*)", schedule_value)
        if time_match is None or days_match is None:
            raise EvaluationRunError(f"Programación inválida en FORMULARIO: {schedule_value}")
        schedule = {
            "time": time_match.group(1),
            "days": [int(day.strip()) for day in days_match.group(1).split(",")],
        }

    setup = {
        "name": name,
        "color": color,
        "resources": resources,
        "tool_args": _parse_tool_arguments(fields.get("argumentos de tools")),
        "tool_parameters": _parse_declarations(fields.get("parámetros")),
        "tool_data": _parse_declarations(fields.get("datos externos"), external=True),
        "schedule": schedule,
    }
    return _validate_setup(setup)


def _resolve_attachments(folder: str, preconditions: str) -> list[Path]:
    """Resolve real attachment fixtures named in a dataset case.

    Args:
        folder: Plural creator folder name.
        preconditions: Preconditions text from the case.

    Returns:
        Existing fixture paths in their listed order.

    Raises:
        FileNotFoundError: If a referenced fixture is unavailable.
        EvaluationRunError: If a fixture path escapes the repository.
    """
    attachment_names = list(
        dict.fromkeys(
            match.rstrip(".,;:")
            for match in _ATTACHMENT_PATTERN.findall(preconditions)
        )
    )
    paths: list[Path] = []
    case_root = EVALS_ROOT / folder

    for attachment_name in attachment_names:
        relative = Path(attachment_name)
        if relative.is_absolute() or ".." in relative.parts:
            raise EvaluationRunError(f"Ruta de adjunto fuera del repositorio: {attachment_name}")
        candidates = ((case_root / relative).resolve(), (ROOT / relative).resolve())
        fixture = next(
            (candidate for candidate in candidates if candidate.is_relative_to(ROOT) and candidate.is_file()),
            None,
        )
        if fixture is None:
            raise FileNotFoundError(
                f"Falta el adjunto requerido por el caso: {attachment_name}"
            )
        paths.append(fixture)
    return paths


def _validate_setup(value: Any) -> dict[str, Any]:
    """Validate form data parsed from the dataset preconditions.

    Args:
        value: Parsed form setup values.

    Returns:
        Validated setup fields for the creator page.

    Raises:
        EvaluationRunError: If the setup shape or one of its values is invalid.
    """
    if not isinstance(value, dict):
        raise EvaluationRunError("El setup del formulario debe ser un objeto.")
    name = value.get("name")
    color = value.get("color")
    if not isinstance(name, str):
        raise EvaluationRunError("El setup no contiene un nombre de formulario válido.")
    if color is not None and not isinstance(color, str):
        raise EvaluationRunError("El color del formulario debe ser texto o null.")
    if color is not None and re.fullmatch(r"#[0-9A-Fa-f]{6}", color) is None:
        raise EvaluationRunError("El color del formulario debe ser hexadecimal #RRGGBB.")

    resources = value.get("resources")
    if not isinstance(resources, dict):
        raise EvaluationRunError("El setup no define los recursos del formulario.")
    normalized_resources: dict[str, list[str]] = {}
    for resource_kind in ("agents", "tools", "skills", "rag"):
        names = resources.get(resource_kind)
        if not isinstance(names, list) or not all(isinstance(item, str) for item in names):
            raise EvaluationRunError(
                f"El setup no define una lista de nombres para {resource_kind}."
            )
        normalized_resources[resource_kind] = names
    tool_args = value.get("tool_args")
    if not isinstance(tool_args, dict) or any(
        not isinstance(tool_name, str) or not isinstance(arguments, dict)
        for tool_name, arguments in tool_args.items()
    ):
        raise EvaluationRunError("tool_args debe mapear nombres de tools a objetos de argumentos.")

    fields: dict[str, list[dict[str, Any]]] = {}
    for field_kind in ("tool_parameters", "tool_data"):
        declarations = value.get(field_kind)
        if not isinstance(declarations, list):
            raise EvaluationRunError(f"{field_kind} debe ser una lista.")
        fields[field_kind] = []
        for declaration in declarations:
            if not isinstance(declaration, dict):
                raise EvaluationRunError(f"Un elemento de {field_kind} no es un objeto.")
            field_name = declaration.get("name")
            field_type = declaration.get("type")
            description = declaration.get("description")
            required = declaration.get("required")
            if (
                not isinstance(field_name, str)
                or not field_name.strip()
                or not isinstance(field_type, str)
                or field_type not in _FIELD_TYPES
                or not isinstance(description, str)
                or not isinstance(required, bool)
            ):
                raise EvaluationRunError(f"Declaración inválida en {field_kind}.")
            fields[field_kind].append(
                {
                    "name": field_name,
                    "type": field_type,
                    "description": description,
                    "required": required,
                }
            )

    schedule = value.get("schedule")
    if schedule is not None:
        if not isinstance(schedule, dict):
            raise EvaluationRunError("La programación del workflow debe ser un objeto o null.")
        time_value = schedule.get("time")
        days = schedule.get("days")
        if (
            not isinstance(time_value, str)
            or re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", time_value) is None
            or not isinstance(days, list)
            or not days
            or any(
                isinstance(day, bool) or not isinstance(day, int) or day < 0 or day > 6
                for day in days
            )
        ):
            raise EvaluationRunError("La programación debe incluir hora y días válidos.")

    return {
        "name": name,
        "color": color,
        "resources": normalized_resources,
        "tool_args": tool_args,
        **fields,
        "schedule": schedule,
    }


def _parse_simulator_response(response: Any) -> str:
    """Validate and return a reply generated by the simulated-user model.

    Args:
        response: JSON text returned by Google GenAI.

    Returns:
        The user reply text.

    Raises:
        EvaluationRunError: If the provider response or JSON contract is invalid.
    """
    if not isinstance(response, str) or not response.strip():
        raise EvaluationRunError("Gemini no devolvió contenido de texto.")
    try:
        result = json.loads(response)
    except json.JSONDecodeError as exc:
        raise EvaluationRunError(f"Gemini devolvió JSON inválido: {exc}") from exc

    if not isinstance(result, dict):
        raise EvaluationRunError("La respuesta del simulador debe ser un objeto JSON.")
    message = result.get("message")
    if not isinstance(message, str) or not message.strip():
        raise EvaluationRunError("La respuesta del simulador no cumple su contrato.")
    return message.strip()


def _parse_decision_response(response: Any) -> bool:
    """Read the Noul confidence from a Gemini Decisions API response.

    Args:
        response: Parsed JSON object returned by the Decisions API.

    Returns:
        True when the decision confidence meets the app's confidence threshold.

    Raises:
        EvaluationRunError: If the API response lacks a valid Noul answer.
    """
    answers = response.get("answers") if isinstance(response, dict) else None
    reply_answer = answers.get("reply") if isinstance(answers, dict) else None
    confidence = reply_answer.get("noul") if isinstance(reply_answer, dict) else None
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
    ):
        raise EvaluationRunError(
            "Gemini Decisions no devolvió una confianza Noul válida para reply."
        )
    return confidence >= SIMULATED_USER_REPLY_THRESHOLD


def _rate_limit_code(message: str) -> str | None:
    """Map app-classified provider errors to the HTTP-style 413 or 429 label.

    Args:
        message: Provider or application error text.

    Returns:
        ``"413"`` for oversized requests, ``"429"`` for rate limits, or None.
    """
    normalized = message.casefold()
    if re.search(r"\b413\b", message) or "solicitud es demasiado grande" in normalized:
        return "413"
    if (
        re.search(r"\b429\b", message)
        or "límite de peticiones" in normalized
        or "límite de uso de google ai" in normalized
        or "límite de tokens por minuto" in normalized
    ):
        return "429"
    category = classify_error_category(RuntimeError(message))
    if category == "too_large":
        return "413"
    if category == "rate_limit":
        return "429"
    return None


async def _should_simulated_user_reply(
    agent: Agent,
    folder: str,
    case: dict[str, str],
    transcript: list[dict[str, str]],
    throttle: ModelOperationDelay,
    timeout_seconds: float,
    warnings: list[str],
) -> bool:
    """Use the Noul decision model to gate a simulated-user reply.

    Args:
        agent: Existing app Agent used to render the decision prompt.
        folder: Plural creator folder name.
        case: Dataset row for the current evaluation case.
        transcript: User and creator messages in conversation order.
        throttle: Shared delay between calls that use a model.
        timeout_seconds: Maximum wait for this decision operation.
        warnings: Mutable warnings list where recovered retries are recorded.

    Returns:
        True when the decision model says the user should respond now.

    Raises:
        EvaluationRunError: If the decision model is unavailable or invalid.
        TimeoutError: If the decision operation exceeds its timeout.
    """
    prompt = agent.prompt("decide_creator_user_reply")
    decision_state = {
        "creator_kind": CREATOR_KINDS[folder],
        "preconditions": case["preconditions"],
        "user_request": case["user_request"],
        "conversation": transcript,
    }
    await throttle.wait()
    try:
        response = await request_decisions(
            input_text=json.dumps(decision_state, ensure_ascii=False),
            questions={
                "reply": {
                    "type": "noul",
                    "instructions": prompt,
                    "criteria": {
                        "true_description": (
                            "La persona usuaria debe enviar ahora el siguiente "
                            "turno pendiente del guion."
                        ),
                        "false_description": (
                            "No corresponde una intervención de la persona "
                            "usuaria en este momento."
                        ),
                    },
                }
            },
            timeout_seconds=timeout_seconds,
            warnings=warnings,
        )
    except DecisionsApiError as exc:
        raise EvaluationRunError(str(exc)) from exc
    return _parse_decision_response(response)


async def _ask_simulated_user(
    agent: Agent,
    case: dict[str, str],
    transcript: list[dict[str, str]],
    throttle: ModelOperationDelay,
    timeout_seconds: float,
    warnings: list[str],
) -> str:
    """Generate the user's next scripted reply after a positive Noul decision.

    Args:
        agent: Existing app Agent used to render the simulator prompt.
        case: Dataset row for the current evaluation case.
        transcript: User and creator messages in conversation order.
        throttle: Shared delay between calls that use a model.
        timeout_seconds: Maximum wait for this Gemini operation.
        warnings: Mutable warnings list where recovered retries are recorded.

    Returns:
        The generated user reply.

    Raises:
        EvaluationRunError: If Gemini fails or returns an invalid contract.
        TimeoutError: If the Gemini operation exceeds its timeout.
    """
    prompt = agent.prompt(
        "simulate_creator_user",
        preconditions=case["preconditions"],
        user_request=case["user_request"],
        conversation_json=json.dumps(transcript, ensure_ascii=False),
    )
    try:
        response = await generate_google_content(
            model=SIMULATOR_MODEL,
            contents=prompt,
            throttle=throttle,
            timeout_seconds=timeout_seconds,
            operation_name=f"Gemini simulador {SIMULATOR_MODEL}",
            warnings=warnings,
            temperature=0,
            json_output=True,
        )
    except GoogleLlmError as exc:
        raise EvaluationRunError(str(exc)) from exc
    return _parse_simulator_response(response)


async def _fill_tool_declarations(
    page: Page,
    button_pattern: re.Pattern[str],
    declarations: list[dict[str, Any]],
    editor_index: int,
    field_offset: int,
) -> None:
    """Fill one tool-creator declaration editor through its visible controls.

    Args:
        page: Real tool creator page.
        button_pattern: Accessible name pattern of the editor toggle.
        declarations: Parameter or external-data definitions from the case.
        editor_index: Position of this editor's add button among open editors.
        field_offset: Number of declaration rows in earlier editors.

    Returns:
        None.
    """
    if not declarations:
        return
    await page.get_by_role("button", name=button_pattern).click()
    add_buttons = page.get_by_role("button", name="Agregar campo")
    for index, declaration in enumerate(declarations):
        await add_buttons.nth(editor_index).click()
        row = (
            page.locator('input[placeholder="nombre"]')
            .nth(field_offset + index)
            .locator("xpath=..")
        )
        await row.locator('input[placeholder="nombre"]').fill(declaration["name"])
        await row.locator("select").select_option(declaration["type"])
        await row.locator('input[placeholder="descripción"]').fill(declaration["description"])
        if declaration["required"]:
            await row.get_by_role("checkbox").check()


async def _fill_resources(
    page: Page,
    folder: str,
    resources: dict[str, list[str]],
) -> None:
    """Select the resources required by the case in the creator form.

    Args:
        page: Real creator page.
        folder: Plural creator folder name.
        resources: Requested resource names by resource kind.

    Returns:
        None.

    Raises:
        EvaluationRunError: If the page does not offer a requested resource kind.
    """
    selectors = _RESOURCE_SELECTORS.get(folder, {})
    for resource_kind, names in resources.items():
        if not names:
            continue
        selector = selectors.get(resource_kind)
        if selector is None:
            raise EvaluationRunError(
                f"El formulario {folder} no permite seleccionar {resource_kind}."
            )
        for name in names:
            await page.locator(selector).select_option(label=name)


async def _fill_tool_arguments(
    page: Page,
    resources: dict[str, list[str]],
    tool_args: dict[str, dict[str, Any]],
) -> None:
    """Fill fixed arguments for selected tools in the creator resource cards.

    Args:
        page: Real creator page.
        resources: Selected resources from the case setup.
        tool_args: Argument values keyed by selected tool name.

    Returns:
        None.

    Raises:
        EvaluationRunError: If arguments refer to a tool not selected in the form.
    """
    selected_tools = set(resources["tools"])
    for tool_name, arguments in tool_args.items():
        if tool_name not in selected_tools:
            raise EvaluationRunError(
                f"El caso define argumentos para la tool no seleccionada {tool_name}."
            )
        toggle = page.get_by_role(
            "button",
            name=re.compile(rf"^{re.escape(tool_name)}(?:\s|$)"),
        )
        await toggle.click()
        card = toggle.locator("xpath=../..")
        for argument_name, value in arguments.items():
            if not isinstance(argument_name, str):
                raise EvaluationRunError(f"Nombre de argumento inválido para {tool_name}.")
            argument = card.get_by_label(re.compile(rf"^{re.escape(argument_name)}\s"))
            tag_name = await argument.evaluate("(element) => element.tagName.toLowerCase()")
            if tag_name == "select":
                await argument.select_option(str(value).lower())
            else:
                argument_text = (
                    json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (dict, list))
                    else str(value)
                )
                await argument.fill(argument_text)


async def _fill_schedule(page: Page, schedule: dict[str, Any] | None) -> None:
    """Configure the workflow schedule using the visible schedule controls.

    Args:
        page: Real workflow creator page.
        schedule: Requested time and weekdays, or None for no schedule.

    Returns:
        None.

    Raises:
        EvaluationRunError: If the UI does not expose all seven weekday controls.
    """
    if schedule is None:
        return
    await page.locator("#workflow-schedule-enabled").check()
    await page.locator('input[type="time"]').first.fill(schedule["time"])
    day_buttons = page.locator('button[title="Día de la semana"]')
    if await day_buttons.count() != 7:
        raise EvaluationRunError("El formulario de workflow no expone los siete días.")
    desired_days = set(schedule["days"])
    for day in range(7):
        button = day_buttons.nth(day)
        background = await button.evaluate("(element) => element.style.backgroundColor")
        selected = background in {"#4f46e5", "rgb(79, 70, 229)"}
        if selected != (day in desired_days):
            await button.click()


async def _apply_setup(
    page: Page,
    folder: str,
    setup: dict[str, Any],
    first_message: str,
    attachments: list[Path],
) -> None:
    """Populate the real creator setup form from the case's preconditions.

    Args:
        page: Real creator page.
        folder: Plural creator folder name.
        setup: Validated setup fields parsed from the dataset.
        first_message: User message for the first creator turn.
        attachments: Existing fixture files to attach.

    Returns:
        None.

    Raises:
        EvaluationRunError: If the setup cannot be represented by the real form.
    """
    description_selector = _DESCRIPTION_SELECTOR[folder]
    await page.locator(description_selector).wait_for(state="visible")
    await page.locator(description_selector).fill(first_message)
    if folder == "skills" and not setup["name"]:
        raise EvaluationRunError("El formulario de skills requiere un nombre.")
    if setup["name"]:
        allowed_name = (
            r"[a-z0-9_-]+"
            if folder == "workflows"
            else r"[a-z0-9-]+"
        )
        if re.fullmatch(allowed_name, setup["name"]) is None:
            raise EvaluationRunError(
                f"El nombre {setup['name']!r} no cumple el formato de {folder}."
            )
        await page.locator(_NAME_SELECTOR[folder]).fill(setup["name"])

    if folder == "agents" and setup["color"]:
        await page.get_by_role("checkbox", name="Asignar color al agente").check()
        await page.locator("#agent-color").evaluate(
            """(element, value) => {
                const setter = Object.getOwnPropertyDescriptor(
                    HTMLInputElement.prototype, "value"
                ).set;
                setter.call(element, value);
                element.dispatchEvent(new Event("input", { bubbles: true }));
                element.dispatchEvent(new Event("change", { bubbles: true }));
            }""",
            setup["color"],
        )

    await _fill_resources(page, folder, setup["resources"])
    await _fill_tool_arguments(page, setup["resources"], setup["tool_args"])
    if folder == "tools":
        await _fill_tool_declarations(
            page,
            re.compile("Parámetros", re.IGNORECASE),
            setup["tool_parameters"],
            0,
            0,
        )
        await _fill_tool_declarations(
            page,
            re.compile("Datos externos", re.IGNORECASE),
            setup["tool_data"],
            1 if setup["tool_parameters"] else 0,
            len(setup["tool_parameters"]),
        )
    if folder == "workflows":
        await _fill_schedule(page, setup["schedule"])
    if attachments:
        await page.locator('input[type="file"]').first.set_input_files(
            [str(path) for path in attachments]
        )


def _creator_id_from_request(request: Request) -> str | None:
    """Extract the creator ID from the multipart request sent by the UI.

    Args:
        request: Observed browser request to the real creator endpoint.

    Returns:
        The submitted creator ID, or None when the request body has no field.
    """
    post_data = request.post_data or ""
    match = re.search(r'name="creator_id"\r?\n\r?\n([^\r\n]+)', post_data)
    return match.group(1).strip() if match else None


def _parse_sse(body: bytes) -> tuple[list[dict[str, Any]], bool]:
    """Parse JSON data events from one completed creator SSE response.

    Args:
        body: Complete response body returned by the real creator endpoint.

    Returns:
        Parsed event objects and whether the stream ended with ``[DONE]``.

    Raises:
        EvaluationRunError: If an SSE data event is not valid JSON.
    """
    text = body.decode("utf-8", errors="replace")
    events: list[dict[str, Any]] = []
    done = False
    for block in re.split(r"\r?\n\r?\n", text):
        data_lines = [
            line[6:]
            for line in block.splitlines()
            if line.startswith("data: ")
        ]
        if not data_lines:
            continue
        data = "\n".join(data_lines)
        if data == "[DONE]":
            done = True
            continue
        try:
            event = json.loads(data)
        except json.JSONDecodeError as exc:
            raise EvaluationRunError(f"El endpoint del creador devolvió SSE inválido: {exc}") from exc
        if not isinstance(event, dict):
            raise EvaluationRunError("El endpoint del creador devolvió un evento SSE no válido.")
        events.append(event)
    return events, done


def _event_content(event: dict[str, Any]) -> str:
    """Convert event content to the text shown to the simulated user.

    Args:
        event: One parsed creator SSE event.

    Returns:
        Text content, preserving structured result messages when available.
    """
    content = event.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        message = content.get("message")
        if isinstance(message, str):
            return message
    return ""


async def _send_creator_turn(
    page: Page,
    folder: str,
    message: str,
    first_turn: bool,
    state: CreatorRunState,
    throttle: ModelOperationDelay,
    timeout_seconds: float,
) -> str:
    """Submit one message through the real creator UI and read its SSE response.

    Args:
        page: Real creator page.
        folder: Plural creator folder name.
        message: User message to submit.
        first_turn: Whether the setup form's submit button sends this turn.
        state: Mutable state that stores the creator ID observed on the request.
        throttle: Shared delay between calls that use a model.
        timeout_seconds: Maximum wait for the endpoint response and stream.

    Returns:
        The creator's visible text response for this turn.

    Raises:
        EvaluationRunError: If the request fails, the SSE stream is invalid, or
            the creator returns an error event.
        TimeoutError: If the endpoint or streaming response exceeds its timeout.
    """
    if not first_turn:
        await page.get_by_placeholder("Escribí tu consulta...").fill(message)

    api_kind = CREATOR_KINDS[folder]
    request_ids: list[str] = []

    def observe_request(request: Request) -> None:
        """Store the creator ID as soon as the real UI request is observed.

        Args:
            request: Browser request emitted by the creator page.

        Returns:
            None.
        """
        request_path = urlparse(request.url).path
        if (
            request.method == "POST"
            and request_path.endswith(f"/api/create/{api_kind}")
        ):
            creator_id = _creator_id_from_request(request)
            if creator_id:
                request_ids.append(creator_id)
                if state.creator_id is None:
                    state.creator_id = creator_id

    page.on("request", observe_request)
    try:
        await throttle.wait()
        button = (
            page.get_by_role("button", name="Comenzar")
            if first_turn
            else page.get_by_role("button", name="Enviar mensaje")
        )
        async with page.expect_response(
            lambda response: (
                response.request.method == "POST"
                and urlparse(response.url).path.endswith(f"/api/create/{api_kind}")
            ),
            timeout=timeout_seconds * 1000,
        ) as response_info:
            await button.click(timeout=timeout_seconds * 1000)
        response: Response = await response_info.value
        observed_id = (
            request_ids[0]
            if request_ids
            else _creator_id_from_request(response.request)
        )
        if len(set(request_ids)) > 1:
            raise EvaluationRunError("La UI envió creator_id distintos en un mismo turno.")
        if observed_id:
            if state.creator_id and observed_id != state.creator_id:
                raise EvaluationRunError("La UI cambió el creator_id durante la conversación.")
            state.creator_id = observed_id

        if not response.ok:
            body_text = (await response.text())[:1000]
            status = response.status
            raise EvaluationRunError(
                f"HTTP {status} del endpoint del creador: {body_text or response.status_text}"
            )
        try:
            body = await asyncio.wait_for(response.body(), timeout=timeout_seconds)
        except TimeoutError as exc:
            raise TimeoutError(
                f"El streaming del creador excedió {timeout_seconds:g} segundos."
            ) from exc
    finally:
        page.remove_listener("request", observe_request)

    events, stream_done = _parse_sse(body)
    if not stream_done:
        raise EvaluationRunError("El stream del creador terminó sin el marcador [DONE].")

    text_parts: list[str] = []
    for event in events:
        event_type = event.get("type")
        content = _event_content(event)
        if event_type == "chunk":
            if content:
                text_parts.append(content)
            error_code = _rate_limit_code(content)
            if error_code:
                raise EvaluationRunError(
                    f"HTTP {error_code} reportado por el creador: {content}"
                )
        elif event_type == "retry":
            if _rate_limit_code(content) == "429":
                state.warnings.append(f"Reintento por 429 del proveedor: {content}")
            elif content:
                state.warnings.append(f"Reintento del creador: {content}")
        elif event_type == "error":
            error_code = _rate_limit_code(content)
            if error_code:
                raise EvaluationRunError(f"HTTP {error_code} reportado por el creador: {content}")
            raise EvaluationRunError(f"El creador devolvió un error: {content}")
        elif event_type in {
            "agent_result_final",
            "skill_result_final",
            "tool_result_final",
            "workflow_result_final",
        } and content:
            text_parts.append(content)

    creator_text = "\n".join(part for part in text_parts if part).strip()
    if not creator_text:
        raise EvaluationRunError("El creador terminó el turno sin una respuesta visible.")
    return creator_text


def _creator_url(
    base_url: str,
    folder: str,
    creator_provider: str | None,
    creator_model: str | None,
) -> str:
    """Build the real creator-page URL and optional inherited model selection.

    Args:
        base_url: Root URL of the running application.
        folder: Plural creator folder name.
        creator_provider: Optional provider for the creator model.
        creator_model: Optional model for the creator.

    Returns:
        Absolute creator page URL.
    """
    url = f"{base_url.rstrip('/')}/{_PAGE_BY_FOLDER[folder]}"
    if creator_provider and creator_model:
        url = f"{url}?{urlencode({'session_provider': creator_provider, 'session_model': creator_model})}"
    return url


async def _run_case(
    page: Page,
    agent: Agent,
    folder: str,
    case: dict[str, str],
    base_url: str,
    creator_provider: str | None,
    creator_model: str | None,
    throttle: ModelOperationDelay,
    turn_timeout_seconds: float,
    case_timeout_seconds: float,
    max_creator_turns: int,
    load_creator_page: bool,
) -> bool:
    """Run one dataset case through the real creator page and persist its trace.

    Args:
        page: Reused creator page controlled by Playwright.
        agent: App Agent used by the decision gate and simulated user.
        folder: Plural creator folder name.
        case: Dataset row to execute.
        base_url: Root URL of the running application.
        creator_provider: Optional provider override for the creator.
        creator_model: Optional model override for the creator.
        throttle: Shared delay between creator and simulator model operations.
        turn_timeout_seconds: Timeout for each creator or simulator response.
        case_timeout_seconds: Total timeout for this case.
        max_creator_turns: Maximum number of creator responses in the case.
        load_creator_page: Whether to navigate to this creator page instead of
            starting a new conversation in the currently open page.

    Returns:
        True when execution and trace capture both completed; otherwise False.
    """
    state = CreatorRunState()
    try:
        async with asyncio.timeout(case_timeout_seconds):
            initial_message = _extract_initial_message(case["user_request"])
            setup = _parse_form_setup(folder, case["preconditions"])
            attachments = _resolve_attachments(folder, case["preconditions"])
            if load_creator_page:
                await page.goto(
                    _creator_url(base_url, folder, creator_provider, creator_model),
                    wait_until="domcontentloaded",
                    timeout=turn_timeout_seconds * 1000,
                )
            else:
                await page.get_by_role(
                    "button",
                    name="Nueva conversación",
                ).click(timeout=turn_timeout_seconds * 1000)
            await _apply_setup(
                page,
                folder,
                setup,
                initial_message,
                attachments,
            )
            creator_text = await _send_creator_turn(
                page,
                folder,
                initial_message,
                True,
                state,
                throttle,
                turn_timeout_seconds,
            )
            state.transcript.extend(
                [
                    {"role": "user", "content": initial_message},
                    {"role": "assistant", "content": creator_text},
                ]
            )

            completed = False
            for follow_up_index in range(max_creator_turns):
                should_reply = await _should_simulated_user_reply(
                    agent,
                    folder,
                    case,
                    state.transcript,
                    throttle,
                    turn_timeout_seconds,
                    state.warnings,
                )
                if not should_reply:
                    completed = True
                    break
                if follow_up_index == max_creator_turns - 1:
                    raise EvaluationRunError(
                        f"El caso excedió el máximo de {max_creator_turns} turnos del creador."
                    )

                user_reply = await _ask_simulated_user(
                    agent,
                    case,
                    state.transcript,
                    throttle,
                    turn_timeout_seconds,
                    state.warnings,
                )
                state.transcript.append({"role": "user", "content": user_reply})
                creator_text = await _send_creator_turn(
                    page,
                    folder,
                    user_reply,
                    False,
                    state,
                    throttle,
                    turn_timeout_seconds,
                )
                state.transcript.append({"role": "assistant", "content": creator_text})

            if not completed:
                raise EvaluationRunError(
                    "El modelo de decisión no cerró la conversación dentro del límite."
                )
            state.run_status = "completed"
    except (EvaluationRunError, PlaywrightError, OSError, ValueError, TimeoutError) as exc:
        state.run_status = "failed"
        state.run_error = str(exc)

    try:
        result = await asyncio.to_thread(
            record_creator_run,
            folder,
            case,
            state.creator_id,
            state.run_status,
            state.run_error,
            "\n".join(state.warnings),
        )
    except (OSError, csv.Error, ValueError) as exc:
        print(f"ERROR: {folder}/{case['case_id']}: no se pudo guardar el resultado: {exc}", file=sys.stderr)
        return False

    if result["run_status"] == "completed":
        print(
            f"OK: {folder}/{case['case_id']} sesión {result['session_id']} "
            f"({len(state.transcript) // 2} turno(s))."
        )
        if result["run_warnings"]:
            print(f"AVISO: {result['run_warnings']}", file=sys.stderr)
        return True

    error = result["run_error"] or "la corrida no pudo completarse"
    print(f"ERROR: {folder}/{case['case_id']}: {error}", file=sys.stderr)
    return False


async def _run(args: argparse.Namespace) -> int:
    """Run selected cases sequentially through Playwright and real model APIs.

    Args:
        args: Parsed command-line options.

    Returns:
        Zero when all selected runs and trace captures completed; one otherwise.
    """
    agent = Agent()
    throttle = ModelOperationDelay(DEFAULT_OPERATION_DELAY_SECONDS)
    completed = 0
    failed = 0
    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=not args.headed)
        except PlaywrightError as exc:
            print(
                f"ERROR: no se pudo iniciar Chromium: {exc}. "
                "Instalalo con `python -m playwright install chromium`.",
                file=sys.stderr,
            )
            return 1

        context: BrowserContext | None = None
        try:
            context = await browser.new_context()
            page = await context.new_page()
        except PlaywrightError as exc:
            print(f"ERROR: no se pudo abrir la pestaña del navegador: {exc}", file=sys.stderr)
            if context is not None:
                await context.close()
            await browser.close()
            return 1

        try:
            folders = CREATOR_FOLDERS if args.creator == "all" else (args.creator,)
            for folder in folders:
                try:
                    cases = _read_cases(folder, args.case_id)
                except (OSError, csv.Error, ValueError) as exc:
                    print(f"ERROR: evals/{folder}/dataset.csv: {exc}", file=sys.stderr)
                    failed += 1
                    continue
                for case_index, case in enumerate(cases):
                    success = await _run_case(
                        page,
                        agent,
                        folder,
                        case,
                        args.base_url,
                        args.creator_provider,
                        args.creator_model,
                        throttle,
                        args.turn_timeout_seconds,
                        args.case_timeout_seconds,
                        args.max_creator_turns,
                        load_creator_page=case_index == 0,
                    )
                    if success:
                        completed += 1
                    else:
                        failed += 1
        finally:
            if context is not None:
                try:
                    await context.close()
                except PlaywrightError as exc:
                    print(
                        f"AVISO: no se pudo cerrar el contexto del navegador: {exc}",
                        file=sys.stderr,
                    )
            await browser.close()

    print(f"Total: {completed} corrida(s) completada(s), {failed} fallida(s).")
    return 1 if failed else 0


def main() -> int:
    """Run real browser-based creator evaluations from the command line.

    Returns:
        Process exit code.

    Raises:
        SystemExit: If command-line arguments are invalid.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Ejecuta casos de creadores en la UI real, usa Gemini como usuario "
            "simulado y guarda las trazas en results.csv."
        )
    )
    parser.add_argument(
        "-c",
        "--creator",
        choices=(*CREATOR_FOLDERS, "all"),
        default="all",
        help="Creador a ejecutar; por defecto procesa los cuatro.",
    )
    parser.add_argument(
        "-i",
        "--case-id",
        action="append",
        help="Case ID a ejecutar; puede repetirse. Sin esta opción se ejecutan todos.",
    )
    parser.add_argument(
        "--base-url",
        default="http://localhost:8080",
        help="URL de la aplicación en ejecución.",
    )
    parser.add_argument(
        "--creator-provider",
        help="Proveedor opcional del modelo del creador; distinto del modelo simulador.",
    )
    parser.add_argument(
        "--creator-model",
        help="Modelo opcional del creador; distinto del modelo simulador.",
    )
    parser.add_argument(
        "--turn-timeout-seconds",
        type=float,
        default=DEFAULT_TURN_TIMEOUT_SECONDS,
        help="Timeout por respuesta de Gemini o del creador.",
    )
    parser.add_argument(
        "--case-timeout-seconds",
        type=float,
        default=DEFAULT_CASE_TIMEOUT_SECONDS,
        help="Timeout total por caso.",
    )
    parser.add_argument(
        "--max-creator-turns",
        type=int,
        default=DEFAULT_MAX_CREATOR_TURNS,
        help="Máximo de respuestas del creador por caso.",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Mostrar la ventana real de Chromium mientras se ejecutan los casos.",
    )
    args = parser.parse_args()

    if bool(args.creator_provider) != bool(args.creator_model):
        parser.error("--creator-provider y --creator-model deben usarse juntos.")
    if args.turn_timeout_seconds <= 0 or args.case_timeout_seconds <= 0:
        parser.error("Los timeouts deben ser mayores que cero.")
    if args.max_creator_turns < 1:
        parser.error("--max-creator-turns debe ser mayor que cero.")
    if urlparse(args.base_url).scheme not in {"http", "https"}:
        parser.error("--base-url debe usar http o https.")

    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
