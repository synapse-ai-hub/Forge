"""First message of every creator: runtime must show the full setup form.

Runs the real ``POST /api/create/<kind>`` routes (real ``create_*_user``
jinja rendering, real ``CreatorSessionManager`` against an isolated SQLite
database) with only the LLM loop stubbed out. The stub persists the user
row exactly like ``AgentLoop.run`` does (``save_message`` with the rendered
``user_message`` and the setup), so the test can assert the three views of
the first message are the same text:

1. the ``user_message`` event streamed to the page (runtime),
2. the ``user_message`` handed to the loop (what gets persisted), and
3. the first message returned by ``GET /api/create/history/{id}`` (refresh).

Before the fix, (1) did not exist: the page only showed the raw description
optimistically and the full form only appeared after a reload.
"""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.agent.loop.agent_loop as agent_loop
import backend.agent.utils.db as dbmod
import backend.agent.utils.error_logger as error_logger
from backend.instances import session_manager as chat_session_manager
from backend.routes.create import agent as agent_route
from backend.routes.create import skill as skill_route
from backend.routes.create import template as template_route
from backend.routes.create import tool as tool_route
from backend.routes.create import workflow as workflow_route
from backend.routes.create import common
from backend.routes.create.common import router as create_router

# Importing the history module registers its routes on the shared router.
import backend.routes.create.history  # noqa: F401


class _CapturingLoop:
    """Stand-in for ``AgentLoop``: persists the user row like the real loop.

    Attributes:
        captured: Last ``run`` kwargs, shared with the test.
    """

    captured: dict[str, Any] = {}

    def __init__(self, _agent: Any, session_manager: Any) -> None:
        """Store the session manager the turn will persist through.

        Args:
            _agent: Stub agent instance (unused).
            session_manager: Creator session manager of the turn.
        """
        self._session_manager = session_manager

    async def run(self, **kwargs: Any) -> AsyncIterator[str]:
        """Persist the user message like ``AgentLoop.run`` and end the turn.

        Args:
            **kwargs: Arguments forwarded to ``AgentLoop.run``.

        Yields:
            End-of-stream marker.
        """
        type(self).captured = dict(kwargs)
        session_id = kwargs["session_id"]
        turn_number = self._session_manager.get_last_turn_number(session_id) + 1
        row_kwargs: dict[str, Any] = {}
        if kwargs.get("user_setup") is not None:
            row_kwargs["setup"] = kwargs["user_setup"]
        self._session_manager.save_message(
            session_id,
            "user",
            content=kwargs["user_message"],
            turn_number=turn_number,
            **row_kwargs,
        )
        yield "data: [DONE]\n\n"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Build a TestClient over the real creator routes with an isolated DB.

    Args:
        tmp_path: Temporary directory of the test.
        monkeypatch: Pytest monkeypatch fixture.

    Returns:
        Client wired to the real ``/api/create/*`` routes.
    """
    db_file = str(tmp_path / "agent.db")
    monkeypatch.setattr(dbmod, "DB_PATH", db_file)
    monkeypatch.setattr(error_logger, "_DB_PATH", db_file)
    monkeypatch.setattr(error_logger, "_conn", None)
    monkeypatch.setattr(chat_session_manager, "db_path", db_file)
    for route_module in (agent_route, skill_route, tool_route, workflow_route, template_route):
        monkeypatch.setattr(route_module.creator_sessions, "db_path", db_file)

    instances = sys.modules["backend.instances"]
    monkeypatch.setattr(
        instances,
        "agent",
        SimpleNamespace(tools=SimpleNamespace(tools_registry=lambda _permissions: [])),
    )
    monkeypatch.setattr(common, "find_created_item", lambda *_args: None)
    monkeypatch.setattr(agent_loop, "AgentLoop", _CapturingLoop)

    app = FastAPI()
    app.include_router(create_router, prefix="/api")
    return TestClient(app)


def _sse_events(response_text: str) -> list[dict[str, Any]]:
    """Parse the SSE events of a creator response.

    Args:
        response_text: Raw SSE body.

    Returns:
        Decoded events, without the ``[DONE]`` markers.
    """
    events: list[dict[str, Any]] = []
    for line in response_text.splitlines():
        if not line.startswith("data: "):
            continue
        payload = line[len("data: "):]
        if payload == "[DONE]":
            continue
        events.append(json.loads(payload))
    return events


def _history_first_user_content(client: TestClient, creator_id: str) -> str:
    """Return the first user message as the page sees it after a reload.

    Args:
        client: Client wired to the real creator routes.
        creator_id: Conversation to reopen.

    Returns:
        Content of the first user message in the stored conversation.
    """
    response = client.get(f"/api/create/history/{creator_id}")
    assert response.status_code == 200
    messages = response.json()["conversation"]["messages"]
    first_user = next(m for m in messages if m["type"] == "user")
    return str(first_user["content"])


_CASES: list[dict[str, Any]] = [
    {
        "kind": "agent",
        "creator_id": "first-msg-agent",
        "form": {
            "descripcion": "Un agente que revisa código.",
            "name": "revisor",
            "color": "#2F80ED",
            "agentes": json.dumps(["builder"]),
            "tools": json.dumps(["read"]),
            "skills": json.dumps(["python-pro"]),
            "rag": json.dumps(["docs"]),
            "templates": json.dumps(["synapse-general"]),
            "tool_args": json.dumps({"read": {"path": "x"}}),
        },
        "expected": [
            "Datos del formulario:",
            "- Nombre: revisor",
            "- Descripción: Un agente que revisa código.",
            "- Color hexadecimal: #2F80ED",
            "- Sub-agentes para delegar: builder",
            "- Tools: read",
            "- Skills: python-pro",
            "- Colecciones RAG: docs",
            "- Templates: synapse-general",
        ],
    },
    {
        "kind": "skill",
        "creator_id": "first-msg-skill",
        "form": {
            "descripcion": "Una skill para revisar código.",
            "name": "mi-skill",
        },
        "expected": [
            "Datos del formulario:",
            "- Nombre: mi-skill",
            "- Descripción: Una skill para revisar código.",
        ],
    },
    {
        "kind": "tool",
        "creator_id": "first-msg-tool",
        "form": {
            "descripcion": "Una tool para leer archivos.",
            "name": "mi-tool",
            "parametros": json.dumps([{"name": "ruta", "type": "str", "description": "La ruta"}]),
            "datos": json.dumps([{"name": "api", "description": "Datos externos"}]),
        },
        "expected": [
            "Datos del formulario:",
            "- Nombre: mi-tool",
            "- Descripción: Una tool para leer archivos.",
            "- Parámetros:",
            "ruta (str): La ruta",
            "- Datos externos:",
            "api: Datos externos",
        ],
    },
    {
        "kind": "workflow",
        "creator_id": "first-msg-workflow",
        "form": {
            "descripcion": "Un workflow que revisa y reporta.",
            "name": "mi-workflow",
            "agentes": json.dumps(["revisor"]),
            "tools": json.dumps(["read"]),
            "rag": json.dumps(["docs"]),
            "schedule": json.dumps({"enabled": True, "slots": [{"time": "09:30", "days": [1, 3, 5]}]}),
        },
        "expected": [
            "Datos del formulario:",
            "- Nombre: mi-workflow",
            "- Descripción: Un workflow que revisa y reporta.",
            "- Agentes: revisor",
            "- Tools: read",
            "- Colecciones RAG: docs",
            "- Es una tarea programada: sí",
            "- Horario: 09:30 (días: 1, 3, 5)",
        ],
    },
    {
        "kind": "template",
        "creator_id": "first-msg-template",
        "form": {
            "descripcion": "Necesito un template para documentos generales.",
            "name": "synapse-general",
            "header": "https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png",
            "footer": "synapse.ai",
            "header_height": "50",
            "sections": json.dumps([
                {"tipo": "h1", "titulo": "Título", "descripcion": "Título general centrado"},
                {"tipo": "h2", "titulo": "Sección", "descripcion": ""},
            ]),
        },
        "expected": [
            "Datos del formulario:",
            "- Nombre: synapse-general",
            "- Descripción: Necesito un template para documentos generales.",
            "- Header: https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png",
            "- Footer: synapse.ai",
            "- Alto del header (mm): 50",
            '- tipo=h1 titulo="Título" descripcion="Título general centrado"',
            '- tipo=h2 titulo="Sección"',
        ],
    },
]


@pytest.mark.parametrize("case", _CASES, ids=[c["kind"] for c in _CASES])
def test_first_turn_streams_the_full_setup_form(client: TestClient, case: dict[str, Any]) -> None:
    """Runtime first message equals the persisted one, with every form field.

    Args:
        client: Client wired to the real creator routes.
        case: Creator kind, form fields and expected substrings.
    """
    form = {**case["form"], "creator_id": case["creator_id"]}
    response = client.post(f"/api/create/{case['kind']}", data=form)
    assert response.status_code == 200

    events = _sse_events(response.text)
    assert events, "the creator stream emitted no events"
    assert events[0]["type"] == "user_message", "first event must carry the rendered setup form"

    streamed = str(events[0]["content"])
    persisted = str(_CapturingLoop.captured["user_message"])
    reloaded = _history_first_user_content(client, case["creator_id"])

    # The system prompt must arrive rendered: a literal ``{{ carpeta }}`` /
    # ``{{ archivo }}`` means rendering failed (StrictUndefined) and the
    # creator saw the raw jinja instead of the absolute output path.
    system_prompt = str(_CapturingLoop.captured["system_prompt"])
    assert "{{ carpeta }}" not in system_prompt
    assert "{{ archivo }}" not in system_prompt
    if case["kind"] == "template":
        assert "synapse-general.jinja" in system_prompt

    assert streamed == persisted == reloaded
    assert streamed != case["form"]["descripcion"]
    # Only the form data: the description must not be repeated at the end
    # as a "Mensaje del usuario:" section.
    assert "Mensaje del usuario:" not in streamed
    for expected in case["expected"]:
        assert expected in streamed, f"missing in first message: {expected!r}"


def test_creator_prompts_compile_under_strict_undefined() -> None:
    """Every creator prompt compiles with the app's StrictUndefined env.

    A syntax error (e.g. an unescaped ``{{ descripcion_<slug> }}``) makes
    ``agent.prompt`` fall back to the raw file text, so the creator never
    sees the rendered output path and invents one.
    """
    from jinja2 import Environment, FileSystemLoader, StrictUndefined

    prompts_dir = Path(__file__).resolve().parents[2] / "backend" / "agent" / "prompts"
    env = Environment(loader=FileSystemLoader(str(prompts_dir)), undefined=StrictUndefined)
    for kind in ("agents", "skills", "tools", "workflows", "templates"):
        for template in sorted((prompts_dir / kind).glob("create_*.jinja")):
            env.get_template(f"{kind}/{template.name}")


def test_template_description_label_is_not_duplicated(client: TestClient) -> None:
    """A pasted "Descripción:" label must not be rendered twice.

    The user prompt template already adds the label; when the pasted
    description carries it too, the first message showed
    "Descripción: Descripción: ...".
    """
    creator_id = uuid.uuid4().hex
    response = client.post(
        "/api/create/template",
        data={
            "descripcion": "Descripción: Template general con logo centrado.",
            "name": "synapse-general",
            "creator_id": creator_id,
        },
    )
    assert response.status_code == 200
    events = [e for e in _sse_events(response.text) if e.get("type") == "user_message"]
    assert len(events) == 1
    streamed = str(events[0]["content"])
    assert "- Descripción: Template general con logo centrado." in streamed
    assert "Descripción: Descripción:" not in streamed
    assert "Mensaje del usuario:" not in streamed


@pytest.mark.parametrize("case", _CASES, ids=[c["kind"] for c in _CASES])
def test_follow_up_turns_do_not_stream_a_user_message(client: TestClient, case: dict[str, Any]) -> None:
    """Follow-up turns keep the plain message: no ``user_message`` event.

    Args:
        client: Client wired to the real creator routes.
        case: Creator kind, form fields and expected substrings.
    """
    form = {**case["form"], "creator_id": case["creator_id"]}
    first = client.post(f"/api/create/{case['kind']}", data=form)
    assert first.status_code == 200

    follow_up = client.post(
        f"/api/create/{case['kind']}",
        data={"descripcion": "seguí con esto", "creator_id": case["creator_id"]},
    )
    assert follow_up.status_code == 200

    events = _sse_events(follow_up.text)
    assert all(event["type"] != "user_message" for event in events)
    assert _CapturingLoop.captured["user_message"] == "seguí con esto"
    assert _CapturingLoop.captured["user_setup"] is None
