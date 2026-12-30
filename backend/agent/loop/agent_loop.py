"""Agent loop — iterative loop with native tool calling.

Pattern
-------
1. Resolve the model and its parameters.
2. Create/recover session in SQLite.
3. Resolve tools from ``agent.tools.tools_registry`` (before the prompt: the
   router prompt only includes the sections of the tools it has).
4. Build the system prompt and load the conversation history from SQLite.
5. With the decision model enabled, the router's user message goes through
   the guardrail; a blocked message ends the turn without calling the LLM.
   Unsettled work from earlier turns is resumed or discarded.
6. ``while True`` (up to ``MAX_ITERATIONS``):
   a. Call LLM with ``messages`` + ``tools`` (streaming).
   b. If response has ``tool_calls`` → execute them (the calls of one
      response run in parallel), append results as ``role: "tool"``
      messages, continue.
   c. If no ``tool_calls`` → yield content as chunk and break (an empty
      response is retried up to ``MAX_EMPTY_RESPONSE_RETRIES`` times).
7. Persist every message in SQLite.

All OpenAI-compatible providers (``client.chat.completions.create``) and Ollama
(``ollama.chat``) support the ``tools`` parameter with JSON Schema
definitions. Tool calls arrive as structured data, not as text to parse.

LLM streaming errors are classified (rate-limit / transient / fatal) and
rate-limit or transient failures are retried with exponential back-off
(up to ``MAX_LLM_RETRIES`` retries); fatal errors and user cancellation
are never retried.

Sub-agent delegation
--------------------
The ``task`` tool resolves a sub-agent's system prompt and permissions
from its markdown, creates an integrated child session (``parent_id``),
and calls ``run`` again with the resolved arguments. This produces a
``run`` inside ``run`` (recursion) where each level is isolated by its
own session. The parent loop emits ``subagent_call`` / ``subagent_result``
SSE events (collapsible) around the delegation.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import sys
import time as _time
from typing import Any, AsyncGenerator

from backend.agent.utils.error_logger import (
    log_error,
    set_error_context,
    reset_error_context,
    get_error_context,
)
from backend.agent.utils.skill_loader import format_skills_section
from backend.agent.utils.template_loader import format_templates_section
from backend.agent.utils.contract import zero_usage
from backend.agent.utils.approvals import create_approval, wait_approval
from backend.agent.permissions import (
    get_tool_permissions,
    get_skill_permissions,
    get_template_permissions,
    get_agent_parameters,
)
from backend.agent.utils.clean_memory import liberar_modelo
from backend.instances import agent, session_manager
from backend.agent.utils.loop_helpers import (
    _tool_call_ctx,
    build_initial_messages,
    build_subagent_sections,
    build_system_prompt,
    build_user_message,
    execute_tool,

    get_temp_dir,
    CANCELLED_SUFFIX,
    finalize_cancelled_turn,
    load_context_text,
    rollback_cancelled_turn,
    rollback_failed_turn,
)
from backend.agent.utils.media_content import (
    extract_assistant_media,
    render_media_block,
)
from backend.agent.utils.rag_sources import (
    accumulate_rag_sources,
    extract_rag_sources,
    format_mandatory_references,
)
from backend.agent.utils.media_inputs import (
    build_delegated_media_user_content,
    build_multimodal_user_content,
)
from backend.agent.utils.model_resolver import (
    ensure_context_window,
    get_vram_gb,
    ollama_default_context,
)
from backend.agent.utils.decision import (
    is_message_blocked,
    should_close_step,
    should_keep_pending,
)
from backend.agent.utils.frontier_helpers import (
    build_resume_message,
    clear_session,
    collect_garbage,
    extract_task_child_id,
    mark_call_done,
    record_block_dispatch,
    set_task_child,
)
from backend.agent.utils.spend_handler import check_spend_limit
from backend.agent.utils.rate_limit_handler import (
    RATE_LIMIT_MESSAGES,
    classify_error_category,
    get_retry_delay,
)
from backend.agent.loop.constants import (
    BLOCKED_USER_TEXT,
    LLM_BACKOFF_BASE_SECONDS,
    MAX_EMPTY_RESPONSE_RETRIES,
    MAX_ITERATIONS,
    MAX_LLM_RETRIES,
    MAX_SUBAGENT_DEPTH,
)
from backend.agent.llm.decision import _is_model_not_found
from backend.agent.loop.helpers import (
    _load_router_permissions,
    _read_param_override,
    _resolve_tool_api_type,
    _router_tool_permissions,
    selection_to_router_perms,
)

logger = logging.getLogger(__name__)

_BLOCKED_REPLY = "*No puedo procesar este mensaje: el guardrail de seguridad lo bloqueó.*"

class AgentLoop:
    """Agent loop with native tool calling.

    The loop iterates calling the LLM with available tools. The LLM
    autonomously decides whether to call a tool or produce the final
    response. The loop only ends when the LLM returns no ``tool_calls``.

    Attributes:
        max_iterations: Max tool-calling iterations before forced response.
    """

    def __init__(
        self,
        agent: Any,
        session_manager: Any,
        max_iterations: int = MAX_ITERATIONS,
    ) -> None:
        """Initialise the agent loop.

        Args:
            agent: ``Agent`` instance.
            session_manager: ``SessionManager`` for SQLite.
            max_iterations: Max tool-calling iterations.
        """
        self.agent = agent
        self.session_manager = session_manager
        self.max_iterations = (
            max_iterations
            if isinstance(max_iterations, int)
            and not isinstance(max_iterations, bool)
            and 1 <= max_iterations <= 100
            else MAX_ITERATIONS
        )

    async def run(
        self,
        session_id: str,
        user_message: str,
        file_contents: list[tuple[str, str]] | None = None,
        stream_cancel_event: asyncio.Event | None = None,
        stream_keep_event: asyncio.Event | None = None,
        system_prompt: str | None = None,
        tool_permissions: dict | None = None,
        skill_permissions: dict | None = None,
        template_permissions: dict | None = None,
        parameters: dict | None = None,
        agent_name: str | None = None,
        depth: int = 0,
        parent_id: str | None = None,
        parent_model: str | None = None,
        parent_provider: str | None = None,
        is_creator: bool = False,
        user_setup: dict | None = None,
        image_contents: list[tuple[str, str, bytes]] | None = None,
        video_contents: list[tuple[str, str, bytes]] | None = None,
        session_config: dict[str, Any] | None = None,
        audio_contents: list[tuple[str, str, bytes]] | None = None,
        guardrail_file_contents: list[tuple[str, str]] | None = None,
        title_context: list[tuple[str, str]] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Run the agent loop for a single user message.

        Args:
            session_id: Unique session identifier.
            user_message: User message text.
            file_contents: Optional list of (filename, text) attachments.
            stream_cancel_event: Event to cancel streaming mid-response.
            stream_keep_event: Event set when the user chose to keep the
                partial response on cancel (saved with the cancelled suffix
                instead of rolling the turn back).
            system_prompt: Pre-resolved system prompt. If ``None``, it is
                built for the router (or for *agent_name* if provided).
            tool_permissions: Tool permission dict (from an agent's
                frontmatter). ``None``/``{}`` → no tools (deny by default).
            skill_permissions: Skill permission dict. ``None``/``{}`` → no
                skills (deny by default).
            parameters: Model/agent parameters (from frontmatter). May include
                ``model`` and ``provider`` overrides.
            agent_name: Sub-agent name being executed (``None`` = router).
            depth: Current sub-agent nesting depth (recursion guard).
            parent_id: Parent session identifier (for sub-agents).
            parent_model: Parent agent's effective model name. If provided and
                differs from this agent's model AND both run on ``LOCAL``, the
                parent model is liberated on entry and this agent's model is
                liberated on exit. API-side providers don't need VRAM liberation.
            parent_provider: Parent agent's effective provider (any curated provider id or ``"LOCAL"``).
                Used together with ``parent_model`` to decide whether to liberate
                the parent model (only meaningful when both are LOCAL).
            is_creator: Creator run (skill/tool/agent/workflow creators).
                Skips the session title, the long-term memory indexing and
                the per-turn close gate (verification is manual via the
                Verificar button): creator conversations persist in the
                ``creators`` table and run the same frontier machinery
                (resume/record/close) keyed by creator_id.
            user_setup: Setup form of a creator request (stored as JSON on
                the user row so the creator page can rebuild it). Only
                honored by session managers that support it.
            image_contents: Optional ``(filename, MIME type, bytes)`` images
                for the current turn. These are sent to the model but not
                embedded in conversation-history text.
            video_contents: Optional video attachments sent to the model but
                not embedded in conversation-history text.
            audio_contents: Optional audio attachments sent to the model but
                not embedded in conversation-history text.
            session_config: Optional chat configuration for a root session.
                When present, its model, parameters, and resources are used
                instead of application-global chat selections. Its context
                window controls the number of history turns loaded.
            guardrail_file_contents: Optional attachment text used only by the
                input and continuity guardrails. Defaults to ``file_contents``.
            title_context: Optional attachment text used to generate the title
                after the turn's content has been reviewed.

        Yields:
            SSE events (raw ``"data: {...}\\n\\n"`` strings):
            - ``{"type": "chunk", "content": str}`` — text fragment.
            - ``{"type": "reasoning", "content": str}`` — reasoning fragment.
            - ``{"type": "tool_call", "content": {"name", "args"}}`` — tool.
            - ``{"type": "tool_result", "content": {"name", "result"}}``.
            - ``{"type": "sources", "content": {"sources": [...]}}`` — RAG
              citation sources accumulated in this turn (same pattern as
              generated-media events); emitted once with the final
              message when the turn used the ``rag`` tool.
            - ``{"type": "subagent_call", "content": {"agent_name", "prompt"}}``.
            - ``{"type": "subagent_result", "content": {"agent_name", "result"}}``.
            - ``{"type": "subagent_event", "content": ...}`` — progress of a sub-agent.
            - ``{"type": "session_title", "content": str}`` — generated title.
            - ``{"type": "token_counter", "content": {...}}`` — context-window usage.
            - ``{"type": "decision", "content": {"action", "reason"}}`` — the
              decision model discarded pending work or blocked the message.
            - ``"data: [DONE]\\n\\n"`` — stream end.

            On error, the stream yields a chunk SSE event followed by
            the raw ``[DONE]`` marker.

        Raises:
            asyncio.CancelledError: If the turn is cancelled.
        """
        # --- 0.5. Set error logging context FIRST (covers recursion guard and all early errors) ---
        _t0 = _time.time()

        # # logger.info("[DEBUG_TIEMPO_SSE] run() started — session=%s, depth=%d, t=%.3f", session_id, depth, _t0)
        error_ctx_token = set_error_context(
            session_id=session_id,
            turn_number=0,  # Will be updated after getting actual turn_number
            agent_name=agent_name,
            depth=depth,
            parent_id=parent_id,
        )

        # Defined before the try: the finally block reads them, and the early
        # exits (depth guard, session error, blocked message) skip step 5b.
        title_queue: asyncio.Queue | None = None
        title_task: asyncio.Task | None = None
        delegated_media_for_turn: list[dict[str, Any]] = []
        generated_media_for_turn: list[dict[str, Any]] = []
        rag_sources_for_turn: list[dict[str, Any]] = []
        # Mandatory-citation injection state: base system prompt captured
        # lazily at first injection, plus how many sources were injected.
        _base_system_prompt: str | None = None
        _injected_refs_count = 0
        # How many accumulated sources were already streamed to the
        # frontend (incremental sources events during the turn).
        _sources_emitted_count = 0
        # Bound before the try so the outer handlers can roll back a
        # turn cancelled before the real turn number is resolved.
        turn_number = 0

        try:
            # Use the injected instances (creators pass CreatorSessionManager).
            # Falls back to the global singletons for legacy callers.
            agent = getattr(self, "agent", None) or agent
            session_manager = getattr(self, "session_manager", None) or session_manager
            # --- Recursion guard for sub-agent delegation ---
            if depth >= MAX_SUBAGENT_DEPTH:
                log_error("Max sub-agent depth reached", source="loop.py:recursion_guard")
                yield f"data: {json.dumps({'type': 'chunk', 'content': 'No se puede delegar: se alcanzó la profundidad máxima de sub-agentes.'}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return

            # --- Track current session/depth/cancel_event on the Tools instance so that the
            #     `task` tool can create an integrated child session and propagate cancellation. ---
            agent.tools._current_session_id = session_id
            agent.tools._current_depth = depth
            agent.tools._stream_cancel_event = stream_cancel_event
            agent.tools._temp_files = set()

            # --- 0. Resolve the session model, then agent frontmatter overrides. ---
            session_model = (
                session_config.get("model", {})
                if isinstance(session_config, dict)
                else {}
            )
            model = (
                session_model.get("model")
                if isinstance(session_model, dict)
                else None
            ) or agent._resolved_model
            session_parameters = (
                session_model.get("parameters", {})
                if isinstance(session_model, dict)
                else {}
            )
            if not isinstance(session_parameters, dict):
                session_parameters = {}
            if session_config is None:
                from backend.agent.llm.voices import read_stored_voice_settings

                voice_settings = read_stored_voice_settings()
            else:
                voice_settings = {
                    "voice": parameters.get("voice") if parameters else None,
                    "speed": parameters.get("voice_speed") if parameters else None,
                    "instructions": (
                        parameters.get("voice_instructions") if parameters else None
                    ),
                    "audio_format": (
                        parameters.get("voice_format") if parameters else None
                    ),
                }
                for session_key, voice_key in (
                    ("voice", "voice"),
                    ("voice_speed", "speed"),
                    ("voice_instructions", "instructions"),
                    ("voice_format", "audio_format"),
                ):
                    if session_parameters.get(session_key) is not None:
                        voice_settings[voice_key] = session_parameters[session_key]

            # --- 0a. Resolve model parameters (temperature, top_p, reasoning, model override) ---
            # Session values override agent frontmatter when non-null. Legacy
            # callers without a session config keep the persisted global values.
            temperature = 0.0
            top_p = 0.5
            reasoning = True  # Default: reasoning enabled (boolean or string level)
            budget_tokens = None
            response_format = None  # Optional structured output (e.g. {"type": "json_object"})
            max_tokens = 8192
            # True when the agent's frontmatter pins its own model: a sub-agent
            # run must never replace it with the global model.
            model_from_frontmatter = False
            if parameters:
                if parameters.get("temperature") is not None:
                    temperature = parameters["temperature"]
                if parameters.get("top_p") is not None:
                    top_p = parameters["top_p"]
                # reasoning can be: bool (legacy), string ("on"/"off"/"low"/"medium"/"high"/"max"/"default")
                if parameters.get("reasoning") is not None:
                    r = parameters["reasoning"]
                    if isinstance(r, bool):
                        reasoning = "on" if r else "off"
                    elif isinstance(r, str):
                        reasoning = r
                    else:
                        reasoning = str(r)
                # response_format from frontmatter (optional structured output)
                if parameters.get("response_format") is not None:
                    response_format = parameters["response_format"]
                # model override from frontmatter (optional)
                if parameters.get("model"):
                    model = parameters["model"]
                    model_from_frontmatter = True
                max_tokens = parameters.get("max_tokens", max_tokens)

            # Explicit session overrides win over frontmatter. Legacy callers
            # without a session config retain the existing global behavior.
            override_temperature = (
                session_parameters.get("temperature")
                if session_config is not None
                else _read_param_override("param_temperature")
            )
            if override_temperature is not None:
                temperature = override_temperature
            override_top_p = (
                session_parameters.get("top_p")
                if session_config is not None
                else _read_param_override("param_top_p")
            )
            if override_top_p is not None:
                top_p = override_top_p
            override_reasoning = (
                session_parameters.get("reasoning")
                if session_config is not None
                else _read_param_override("param_reasoning")
            )
            if override_reasoning is not None:
                reasoning = override_reasoning
            override_budget = (
                session_parameters.get("budget_tokens")
                if session_config is not None
                else _read_param_override("param_budget_tokens")
            )
            if override_budget is not None:
                budget_tokens = override_budget
            override_max_tokens = (
                session_parameters.get("max_tokens")
                if session_config is not None
                else _read_param_override("param_max_tokens")
            )
            if override_max_tokens is not None:
                max_tokens = override_max_tokens
            override_response_format = (
                session_parameters.get("response_format")
                if session_config is not None
                else _read_param_override("param_response_format")
            )
            if override_response_format is not None:
                response_format = override_response_format
            override_output = (
                session_parameters.get("output")
                if session_config is not None
                else _read_param_override("param_output")
            )
            frontmatter_output = parameters.get("output") if parameters else None
            try:
                from backend.agent.llm.outputs import resolve_output

                effective_output = resolve_output(frontmatter_output, override_output, response_format)
            except Exception:
                effective_output = "text"

            # Resolve this loop's effective provider. If the agent's frontmatter
            # sets `parameters.provider`, use it for this loop only (passed
            # explicitly to llm_process / llm_streaming). Otherwise fall back
            # to the global agent.provider.
            effective_provider = (
                session_model.get("provider")
                if isinstance(session_model, dict)
                else None
            ) or agent.provider
            if parameters and parameters.get("provider"):
                effective_provider = parameters["provider"]
            if isinstance(effective_provider, str):
                effective_provider = effective_provider.strip() or None

            # Track the turn's effective model/provider on the shared Tools
            # instance (same pattern as _current_session_id above) so tools
            # running isolated LLM calls (rag) use the session's model.
            agent.tools._current_model = model
            agent.tools._current_provider = effective_provider

            # Validate structured output against the effective model. If the
            # model declaratively does not support it, fall back to text
            # (warning only — never blocks the loop). Unknown passes.
            if response_format == "json":
                try:
                    if (effective_provider or "").strip() == "LOCAL":
                        from backend.agent.utils.model_resolver import (
                            get_model_reasoning_options,
                        )
                        local_caps = await asyncio.to_thread(
                            get_model_reasoning_options, effective_provider, model
                        )
                        supports_format = local_caps.get("response_format_supported")
                    else:
                        from backend.agent.utils.model_catalog import (
                            get_reasoning_options,
                        )
                        caps = await asyncio.to_thread(
                            get_reasoning_options,
                            (effective_provider or "").strip(),
                            model,
                        )
                        supports_format = caps.get("response_format_supported")
                except Exception as exc:
                    logger.warning("No se pudo validar response_format: %s", exc)
                    supports_format = None
                if supports_format is False:
                    logger.warning(
                        "Model '%s' does not support structured output. "
                        "Falling back to text.",
                        model,
                    )
                    response_format = "text"

            logger.info(
                "Agent loop started — model: %s, provider: %s, session: %s, agent: %s, depth: %d, temp: %s, top_p: %s, reasoning: %s",
                model, effective_provider, session_id, agent_name, depth, temperature, top_p, reasoning,
            )

            # --- Liberate parent model only when both parent and child run on
            #     LOCAL with different models. API-side providers don't consume VRAM
            #     so there's nothing to free/reload. ---
            parent_is_local = bool(parent_provider) and parent_provider.strip() == "LOCAL"
            child_is_local = bool(effective_provider) and effective_provider.strip() == "LOCAL"
            if parent_model and model != parent_model and parent_is_local and child_is_local:
                logger.info("Liberando modelo del parent (%s) — subagente usa %s", parent_model, model)
                ctx = get_error_context()
                await asyncio.to_thread(
                    liberar_modelo, parent_model,
                    ctx.get("session_id") if ctx else None,
                    ctx.get("turn_number") if ctx else None,
                    ctx.get("parent_id") if ctx else None,
                )

            # --- 1. Ensure session exists ---
            result = session_manager.create_session(session_id)
            if result.get("status") == "error" and "already exists" not in result.get("message", ""):
                msg = result.get("message", "Error al crear sesión")
                yield f"data: {json.dumps({'type': 'chunk', 'content': msg}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return

            # --- 1b. Get turn_number for this message ---
            turn_number = session_manager.get_last_turn_number(session_id) + 1
            if depth == 0:
                # Lets the frontend tie this answer to its turn (feedback buttons).
                yield f"data: {json.dumps({'type': 'turn', 'content': turn_number})}\n\n"

            def _schedule_latency() -> None:
                """Persist this turn's latency in the background (non-blocking)."""
                try:
                    asyncio.create_task(
                        asyncio.to_thread(
                            session_manager.save_turn_latency, session_id, turn_number
                        )
                    )
                except Exception as exc:
                    logger.warning("Could not schedule turn latency: %s", exc)

            # --- 1c. Update error logging context with actual turn_number ---
            reset_error_context(error_ctx_token)
            error_ctx_token = set_error_context(
                session_id=session_id,
                turn_number=turn_number,
                agent_name=agent_name,
                depth=depth,
                parent_id=parent_id,
            )

            # --- 1d. Create temp directory for agent's markdown file ---
            temp_path = get_temp_dir()
            

            # Router permissions (router_config table) are read once: tools and
            # tasks are resolved below, skills are injected into the system prompt.
            if agent_name is None:
                if session_config is None:
                    router_perms = _load_router_permissions()
                else:
                    resources = session_config.get("resources")
                    router_perms = (
                        selection_to_router_perms(resources)
                        if isinstance(resources, dict)
                        else None
                    )
            else:
                router_perms = None
            # Router's explicit skill selection ({} when nothing is selected).
            # Resolved here so both the prompt and the skill permission check
            # use the same per-turn value.
            router_skills: dict[str, Any] = {}
            if router_perms is not None:
                _selected_skills = router_perms.get("skills")
                if isinstance(_selected_skills, dict):
                    router_skills = _selected_skills
            # --- 2. Resolve tools (before the prompt: the router prompt depends on them) ---
            if agent_name is None:
                # Router: stored selection replaces the floor tools.
                tool_permissions = _router_tool_permissions(router_perms)
                try:
                    tools = list(agent.tools.tools_registry(tool_permissions))
                except AttributeError as e:
                    log_error(str(e), source="loop.py:run(tools)")
                    tools = []
            else:
                try:
                    tools = list(agent.tools.tools_registry(tool_permissions))
                except AttributeError as e:
                    log_error(str(e), source="loop.py:run(tools)")
                    tools = []
            logger.info("Tools available: %d", len(tools))

            # Expose the effective permissions to the execution layer so
            # execute_tool can enforce them (deny by default) on every call.
            agent.tools._current_tool_permissions = tool_permissions or {}
            # Explicit skill permissions of the running agent (router: stored
            # selection; sub-agent: its frontmatter). The skill tool enforces
            # them by name: {} means no skill may be loaded.
            if agent_name is None:
                caller_skill_permissions = router_skills
                caller_template_permissions = (router_perms or {}).get("templates", {})
            else:
                caller_skill_permissions = skill_permissions or {}
                if template_permissions is not None:
                    caller_template_permissions = template_permissions
                else:
                    try:
                        _tp = get_template_permissions(agent_name)
                        caller_template_permissions = json.loads(_tp.get("data") or "{}") if _tp.get("status") == "success" else {}
                    except Exception:
                        caller_template_permissions = {}
            agent.tools._current_skill_permissions = caller_skill_permissions
            # Explicit template permissions of the running agent (router: stored
            # selection; sub-agent: its frontmatter). The template tool enforces
            # them by name: {} means no template may be loaded.
            agent.tools._current_template_permissions = caller_template_permissions

            # --- 3. Build system prompt ---
            # Every section is resolved here and passed as a template variable;
            # the assembly lives in Jinja (system_prompt.jinja / subagent_prompt.jinja).
            if system_prompt is None:
                skills_section = ""
                agents_section = ""
                templates_section = ""
                if agent_name is not None:
                    # Sub-agents get their skills/templates/agents (the router lists its
                    # agents in build_system_prompt; its skills come from the stored selection).
                    skills_section, agents_section, templates_section = build_subagent_sections(
                        tool_permissions, skill_permissions, caller_template_permissions
                    )
                elif router_perms is not None:
                    # Router: no skills by default. If the stored selection lists
                    # skills, they are injected like a sub-agent's.
                    if router_skills:
                        skills_section = format_skills_section(skill_permissions=router_skills)
                    try:
                        _router_templates = (router_perms or {}).get("templates", {})
                        if _router_templates:
                            templates_section = format_templates_section(template_permissions=_router_templates)
                    except Exception:
                        templates_section = ""

                user_memory_text = ""
                try:
                    from backend.agent.utils.rag_helpers import load_user_memory_text

                    user_memory_text = await asyncio.to_thread(load_user_memory_text)
                except Exception as exc:
                    log_error(str(exc), source="loop.py:run(user_memory)")
                    user_memory_text = ""

                # Instrucciones y documentos globales: van al system (router y
                # subagentes). Seccion omitida cuando no hay archivos.
                try:
                    context_text = await asyncio.to_thread(load_context_text)
                except Exception as exc:
                    log_error(str(exc), source="loop.py:run(context)")
                    context_text = ""

                system_prompt = build_system_prompt(
                    agent_name,
                    tools=(
                        [t["function"]["name"] for t in tools]
                        if agent_name is None
                        else None
                    ),
                    task_perms=(
                        (tool_permissions or {}).get("task")
                        if agent_name is None
                        else None
                    ),
                    skills_section=skills_section,
                    agents_section=agents_section,
                    templates_section=templates_section,
                    temp_dir=temp_path,
                    user_memory=user_memory_text,
                    context=context_text,
                )
            
            # --- 4. Gate message: raw text + attachments (guardrail/gate input) ---
            # Solo mensaje + adjuntos: el contexto estable ya esta en el system,
            # el frontier se agrega despues al contenido del usuario.
            gate_message = build_user_message(
                user_message,
                file_contents=(
                    guardrail_file_contents
                    if guardrail_file_contents is not None
                    else file_contents
                ),
            )

            # --- 5. Input guardrail (router only) ---
            # With the decision model enabled the security rules go to it (the
            # router prompt has no "Seguridad" block), and an attack is stopped
            # before the LLM runs. The blocked text is not kept in the
            # history, so later turns never send it to the LLM.
            blocked = agent_name is None and await is_message_blocked(
                session_id, turn_number, gate_message,
                [t["function"]["name"] for t in tools],
            )

            # --- 5a. Resume unsettled frontier (read-first) ---
            # A cut flow leaves open rows behind (they are only deleted on
            # validated close). They are read FIRST, before the LLM runs,
            # and injected as part of the user content (facts only, nothing
            # truncated). In-memory only, never persisted — the same pattern
            # as the empty-response hint. Confirmed rows older than the TTL
            # are garbage-collected first (open rows are never collected:
            # any future turn may resume them).
            try:
                collect_garbage(float(os.getenv("FRONTIER_TTL_HOURS", "24") or 24))
            except Exception as exc:
                log_error(str(exc), source="loop.py:run(frontier_gc)")
            # Continuity gate (Option A): when the new message is unrelated
            # to the pending frontier, discard it instead of re-injecting
            # it forever. Only runs with a decision model enabled; without
            # one should_keep_pending returns True (current behavior).
            # Emits a "decision" SSE event so the frontend can render it
            # as a card (ignored by older frontends).
            # Creators run it too: their turns persist in the creators
            # table and the frontier is keyed by creator_id, so nothing
            # ever mixes with the chat sessions. The verdict row is saved
            # through their own session manager.
            try:
                keep_pending = await should_keep_pending(session_id, gate_message, manager=session_manager)
            except Exception as exc:
                log_error(str(exc), source="loop.py:run(continuity)")
                keep_pending = True
            if not keep_pending:
                try:
                    clear_session(session_id)
                except Exception as exc:
                    log_error(str(exc), source="loop.py:run(continuity_clear)")
                yield f"data: {json.dumps({'type': 'decision', 'content': {'action': 'discarded', 'reason': 'unrelated'}}, ensure_ascii=False)}\n\n"
                resume_text = None
            else:
                try:
                    resume_text = build_resume_message(
                        session_id,
                        manager=session_manager if is_creator else None,
                    )
                except Exception as exc:
                    log_error(str(exc), source="loop.py:run(resume)")
                    resume_text = None

            # --- 5b. Build initial messages array (history does NOT include current message) ---
            # The current user content is rendered via user_prompt.jinja:
            # message + attachments + pending frontier. El contexto estable
            # (instrucciones y documentos) ya viaja en el system prompt.
            # Only the raw message is persisted below, so the history stays clean.
            user_content = build_user_message(
                user_message,
                file_contents=file_contents,
                frontier=resume_text or "",
            )
            session_context = (
                session_config.get("context_window", {})
                if isinstance(session_config, dict)
                else {}
            )
            if not isinstance(session_context, dict):
                raise ValueError("Session context_window configuration must be an object.")
            max_turns = session_context.get("max_turns", -1)
            if (
                not isinstance(max_turns, int)
                or isinstance(max_turns, bool)
                or max_turns == 0
                or max_turns < -1
            ):
                raise ValueError(
                    "Session context_window.max_turns must be -1 or a positive integer."
                )
            # Degrade instead of aborting the turn: unknown mode falls
            # back to manual, mirroring session_config validation.
            summary_mode = session_context.get("summary_mode", "manual")
            if summary_mode not in ("auto", "manual"):
                summary_mode = "manual"
            summary_percent = session_context.get("summary_percent", 70)
            if isinstance(summary_percent, bool) or not isinstance(summary_percent, int):
                summary_percent = 70
            summary_percent = max(30, min(70, summary_percent))
            # Creators always load the full history; normal chat uses its own setting.
            turns = -1 if is_creator else max_turns
            messages = build_initial_messages(
                session_manager,
                session_id,
                system_prompt,
                user_content,
                max_turns=turns,
                provider=effective_provider,
                model=model,
            )
            if image_contents or video_contents or audio_contents:
                messages[-1]["content"] = build_multimodal_user_content(
                    str(messages[-1].get("content") or ""),
                    image_contents or [],
                    video_contents,
                    audio_contents,
                )

            # --- 5-b2. Automatic summary at the configured percent ---
            # Pre-flight only (once per run): when the estimated prompt
            # reaches summary_percent of the model window, summarize first and rebuild
            # the messages so this same turn continues with the summary
            # loaded. A failure never blocks the turn: it continues with
            # the originally built messages.
            if summary_mode == "auto" and not is_creator:
                try:
                    from backend.agent.utils.model_resolver import resolve_context_window
                    from backend.agent.utils.summary_service import summarize_session

                    _window = resolve_context_window(effective_provider, model)

                    def _estimate_content_tokens(content: Any) -> int:
                        # Only text parts count: multimodal parts carry
                        # base64 payloads that are not prompt tokens here.
                        if isinstance(content, str):
                            return len(content) // 4
                        if isinstance(content, list):
                            total = 0
                            for part in content:
                                if isinstance(part, dict) and part.get("type") == "text":
                                    total += len(str(part.get("text") or "")) // 4
                                elif isinstance(part, str):
                                    total += len(part) // 4
                            return total
                        return 0

                    _estimated = sum(
                        _estimate_content_tokens(m.get("content")) for m in messages
                    )
                    if _window and _estimated >= int(_window * (summary_percent / 100)):
                        # Let the UI show the "Resumiendo..." typing while
                        # the summary call runs (stream is silent until the
                        # LLM answers).
                        yield f"data: {json.dumps({'type': 'summary_start', 'content': {}}, ensure_ascii=False)}\n\n"
                        _summary_result = await summarize_session(
                            agent,
                            session_manager,
                            session_id,
                            effective_provider,
                            model,
                        )
                        if _summary_result.get("status") == "success":
                            messages = build_initial_messages(
                                session_manager,
                                session_id,
                                system_prompt,
                                user_content,
                                max_turns=turns,
                                provider=effective_provider,
                                model=model,
                            )
                            if image_contents or video_contents or audio_contents:
                                messages[-1]["content"] = build_multimodal_user_content(
                                    str(messages[-1].get("content") or ""),
                                    image_contents or [],
                                    video_contents,
                                    audio_contents,
                                )
                            # Let the UI swap the covered turns for the
                            # summary collapsible right away.
                            yield f"data: {json.dumps({'type': 'summary', 'content': {'turn_number': _summary_result.get('turn_number')}}, ensure_ascii=False)}\n\n"
                        else:
                            yield f"data: {json.dumps({'type': 'summary_end', 'content': {'error': str(_summary_result.get('message') or 'No se pudo generar el resumen.')}}, ensure_ascii=False)}\n\n"
                            log_error(
                                str(_summary_result.get("message") or "summary failed"),
                                source="loop.py:run(auto_summary)",
                            )
                except Exception as e:
                    yield f"data: {json.dumps({'type': 'summary_end', 'content': {'error': 'No se pudo generar el resumen.'}}, ensure_ascii=False)}\n\n"
                    log_error(str(e), source="loop.py:run(auto_summary)")

            # --- 5-c. Save user message to DB (after building messages so history is clean) ---
            # Idempotent: retried requests must not duplicate the user row.
            user_row_kwargs: dict[str, Any] = {}
            if user_setup is not None:
                # Only creator session managers accept it; the chat never sends it.
                user_row_kwargs["setup"] = user_setup
            try:
                _user_exists = session_manager.user_turn_exists(session_id, turn_number)
            except Exception:
                _user_exists = False
            if not _user_exists:
                session_manager.save_message(
                    session_id, "user",
                    content=BLOCKED_USER_TEXT if blocked else user_message,
                    turn_number=turn_number,
                    **user_row_kwargs,
                )
            if blocked:
                # Cancelled during the guardrail (main chat): the turn
                # leaves no trace.
                if (
                    not is_creator
                    and stream_cancel_event is not None
                    and stream_cancel_event.is_set()
                ):
                    finalize_cancelled_turn(
                        session_manager, session_id, turn_number,
                        keep=stream_keep_event is not None and stream_keep_event.is_set(),
                    )
                    yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
                session_manager.save_message(
                    session_id, "assistant", content=_BLOCKED_REPLY,
                    model=model, provider=effective_provider,
                    turn_number=turn_number, step=0,
                    status="success", message="blocked",
                )
                yield f"data: {json.dumps({'type': 'decision', 'content': {'action': 'blocked', 'reason': 'guardrail'}}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'chunk', 'content': _BLOCKED_REPLY}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                _schedule_latency()
                return

            # --- 5b. Generate title on first turn (root sessions only, non-blocking) ---
            # Sub-agents (depth > 0) skip title generation entirely: each one
            # creates a new session (turn 1) and generating a title would block
            # the loop. For root sessions the title is generated in a background
            # task so it doesn't block the response stream; the result is pushed
            # to a queue that the loop drains to emit the session_title event.
            if turn_number == 1 and depth == 0 and not is_creator:
                try:
                    defer_title_until_answer = bool(
                        file_contents or image_contents or video_contents or audio_contents
                    )
                    existing_titles = session_manager.get_all_titles()
                    if existing_titles:
                        titles_formatted = "\n".join(
                            [f"{i+1}. {t}" for i, t in enumerate(existing_titles)]
                        )
                    else:
                        titles_formatted = "Sin restricciones (primera conversación)"
                    title_fallback = user_message[:80].strip()
                    if not title_fallback:
                        title_sources = title_context or file_contents or []
                        if title_sources:
                            title_fallback = title_sources[0][1][:80].strip()
                        if not title_fallback and file_contents:
                            title_fallback = file_contents[0][0][:80].strip()
                    title_prompt = agent.prompt("title", message=user_message, titles=titles_formatted)
                    title_queue = asyncio.Queue()

                    def _build_title_message(assistant_response: str | None = None) -> str:
                        """Build title context after the first-turn attachments are analyzed.

                        Args:
                            assistant_response: Final assistant response, when available.

                        Returns:
                            Bounded text context for the title prompt.
                        """
                        context_parts = [user_message.strip()] if user_message.strip() else []
                        for filename, attachment_text in title_context or []:
                            excerpt = attachment_text.strip()[:3000]
                            if excerpt and not excerpt.startswith("["):
                                context_parts.append(
                                    f"Adjunto {filename}:\n{excerpt}"
                                )
                        for filename, attachment_text in file_contents or []:
                            excerpt = attachment_text.strip()[:3000]
                            if excerpt:
                                context_parts.append(f"Adjunto {filename}:\n{excerpt}")
                        if assistant_response:
                            context_parts.append(
                                "Respuesta tras analizar el mensaje:\n"
                                + assistant_response.strip()[:4000]
                            )
                        return "\n\n".join(context_parts)[:12000]

                    async def _generate_title() -> None:
                        """Generate and persist the session title.

                        Returns:
                            ``None``.
                        """
                        try:
                            # Audio-only models cannot produce a text title:
                            # skip the LLM call and use the fallback directly
                            # (saves quota and never fails).
                            try:
                                from backend.agent.utils.model_catalog import (
                                    get_reasoning_options as _title_caps,
                                )

                                _t_raw = (_title_caps(
                                    (effective_provider or "").strip(), model
                                ).get("output_modalities") or [])
                                _t_norm = [str(_m or "").strip().lower() for _m in _t_raw]
                                _is_audio_only = bool(_t_norm) and all(_m == "audio" for _m in _t_norm)
                            except Exception:
                                _is_audio_only = False
                            if _is_audio_only:
                                title = title_fallback
                                if title:
                                    try:
                                        session_manager.update_session_title(session_id, title)
                                    except Exception as exc:
                                        logger.warning("No se pudo guardar el título: %s", exc)
                                    try:
                                        session_manager.save_message(
                                            session_id, "title",
                                            content=f"Título generado: {title}",
                                            model=model,
                                            provider=effective_provider,
                                            turn_number=turn_number,
                                            step=0,
                                            status="success", message="title",
                                            usage=zero_usage(),
                                        )
                                    except Exception:
                                        pass
                                    await title_queue.put(title)
                                return
                            title_result = await agent.llm_process(
                                model=model,
                                prompt=title_prompt,
                                max_tokens=1000,
                                temperature=temperature,
                                top_p=top_p,
                                reasoning=False,
                                provider=effective_provider,
                                voice_settings=voice_settings,
                            )
                            # Cancelled while generating: persist nothing
                            # (llm_process swallows CancelledError and
                            # returns an error dict, so check explicitly).
                            if stream_cancel_event is not None and stream_cancel_event.is_set():
                                return
                            raw_title = title_result.get("data", "") if isinstance(title_result, dict) else ""
                            title = (raw_title or "").strip().replace('"', "").replace("'", "")
                            if not title or "<audio" in title or "<img" in title or "<video" in title:
                                title = title_fallback
                            if title:
                                try:
                                    session_manager.update_session_title(session_id, title)
                                except Exception as exc:
                                    logger.warning("No se pudo guardar el título: %s", exc)
                                    log_error(str(exc), source="loop.py:run")
                                # Track the title call in messages (role="title"
                                # rows are skipped by the history builder, the
                                # history UI and the LLM context) so
                                # SUM(messages) == SUM(spend).
                                try:
                                    t_usage = title_result.get("usage") if isinstance(title_result, dict) else None
                                    session_manager.save_message(
                                        session_id, "title",
                                        content=f"Título generado: {title}",
                                        model=model,
                                        provider=effective_provider,
                                        turn_number=turn_number,
                                        step=0,
                                        status="success", message="title",
                                        usage=t_usage,
                                    )
                                except Exception:
                                    pass
                                await title_queue.put(title)
                        except Exception as exc:
                            if stream_cancel_event is not None and stream_cancel_event.is_set():
                                return
                            logger.warning("No se pudo generar el título: %s", exc)
                            log_error(str(exc), source="loop.py:run")
                            # Registro del error en la tabla messages
                            try:
                                session_manager.save_message(
                                    session_id, "title",
                                    content="Error al generar título",
                                    model=model,
                                    provider=effective_provider,
                                    turn_number=turn_number,
                                    step=0,
                                    status="error", message=str(exc)[:500],
                                    usage=zero_usage(),
                                )
                            except Exception:
                                pass

                    if not defer_title_until_answer:
                        title_task = asyncio.create_task(_generate_title())
                except Exception as exc:
                    logger.warning("No se pudo preparar el título: %s", exc)
                    log_error(str(exc), source="loop.py:run")
                    title_queue = None
                    title_task = None

            # --- 6. Agent loop (while True) ---
            # Effective iteration limit: the session value when present,
            # otherwise the constructor default (30). One value per session:
            # the router and every sub-agent take the same limit. Session
            # config is a plain dict here, so the value is re-checked
            # defensively.
            effective_max_iterations = self.max_iterations
            if isinstance(session_config, dict):
                candidate = session_config.get("max_iterations")
                if (
                    isinstance(candidate, int)
                    and not isinstance(candidate, bool)
                    and 1 <= candidate <= 100
                ):
                    effective_max_iterations = candidate
            iteration = 0
            step = 0
            empty_response_retries = 0
            empty_response_hint: dict[str, str] | None = None
            while iteration < effective_max_iterations:
                iteration += 1
                step += 1
                # Drain non-blocking title generation result (if ready)
                if title_queue is not None and not title_queue.empty():
                    try:
                        t = title_queue.get_nowait()
                        yield f"data: {json.dumps({'type': 'session_title', 'content': t}, ensure_ascii=False)}\n\n"
                    except asyncio.QueueEmpty:
                        pass
                logger.info(
                    "Iteration %d / %d — messages in context: %d, tools: %d",
                    iteration, effective_max_iterations, len(messages), len(tools),
                )

                # ---- 6a. Call LLM with streaming (single API call, detects tool_calls) ----
                # Retry loop: on rate-limit (429/413) or transient errors the
                # stream consumption is retried with exponential back-off
                # (MAX_LLM_RETRIES times). Fatal errors and user cancellation
                # are never retried.
                collected_content = ""
                collected_reasoning = ""
                tool_calls = None
                usage_data: dict[str, Any] | None = None
                # Free mode: raw PCM chunks from streaming TTS are buffered
                # here and wrapped into a single playable WAV tag at persist
                # time (messages.content, turn/step). No attachments.
                audio_pcm_parts: list[bytes] = []

                llm_attempt = 0
                while True:
                    # Reset partial state before every attempt so content from
                    # a failed attempt never leaks into the next one.
                    collected_content = ""
                    collected_reasoning = ""
                    tool_calls = None
                    usage_data = None
                    audio_pcm_parts = []

                    # Preventively block the request if the configured budget
                    # limit is exceeded (cloud providers only; LOCAL/Ollama has
                    # no cost). Both the model-specific and the provider-level
                    # limits are checked by ``check_spend_limit``.
                    if (effective_provider or "").strip() != "LOCAL":
                        can_proceed, _spend_info = check_spend_limit(
                            (effective_provider or "").strip(), model
                        )
                        if not can_proceed:
                            budget_msg = (
                                "*Se alcanzó el límite de presupuesto configurado "
                                "para este proveedor/modelo. No se pueden hacer más "
                                "solicitudes hasta que se incremente el límite.*"
                            )
                            if (
                                not is_creator
                                and stream_cancel_event is not None
                                and stream_cancel_event.is_set()
                            ):
                                finalize_cancelled_turn(
                                    session_manager, session_id, turn_number,
                                    keep=stream_keep_event is not None and stream_keep_event.is_set(),
                                    content=collected_content,
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    step=step,
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                            session_manager.save_message(
                                session_id, "assistant", content=budget_msg,
                                model=model, provider=effective_provider,
                                turn_number=turn_number, step=step,
                                status="error", message="spend_limit",
                            )
                            # Root non-creator turns roll back to only this
                            # closing row in the DB; emit "error" (not "chunk")
                            # so the UI replaces the streamed partial with it
                            # at runtime instead of appending. Subagent/creator
                            # consumers still accumulate "chunk" text as before.
                            yield f"data: {json.dumps({'type': 'error' if depth == 0 and not is_creator else 'chunk', 'content': budget_msg}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            return

                    # ---- 6a-bis. Non-chat output: image via dedicated SDK ----
                    # Persisted in messages.content (turn/step) as data-URL
                    # HTML. No attachments, no filesystem.
                    if effective_output == "image" and llm_attempt == 0 and iteration == 1:
                        try:
                            from backend.agent.llm.outputs import generate_image
                            from backend.agent.utils.contract import zero_usage
                            import html as _html_md

                            image_prompt = user_message if isinstance(user_message, str) else ""
                            result = await generate_image(agent, effective_provider, model, image_prompt)
                            if (
                                not is_creator
                                and stream_cancel_event is not None
                                and stream_cancel_event.is_set()
                            ):
                                finalize_cancelled_turn(
                                    session_manager, session_id, turn_number,
                                    keep=stream_keep_event is not None and stream_keep_event.is_set(),
                                    content=collected_content,
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    step=step,
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            if result.get("status") == "success":
                                content_md = ""
                                if result.get("b64"):
                                    mime = _html_md.escape(str(result.get("mime", "image/png")), quote=True)
                                    content_md = f'<img src="data:{mime};base64,{result["b64"]}" alt="Generated image" style="max-width:100%;border-radius:8px;" />'
                                if not content_md and result.get("url"):
                                    raw_url = str(result["url"])
                                    lowered = raw_url.lower().strip()
                                    if lowered.startswith("https://") or lowered.startswith("http://"):
                                        safe_url = _html_md.escape(raw_url, quote=True)
                                        content_md = f'<img src="{safe_url}" alt="Generated image" style="max-width:100%;border-radius:8px;" />'
                                    else:
                                        content_md = "[image]"
                                payload = {
                                    "b64": result.get("b64"),
                                    "url": result.get("url"),
                                    "mime": result.get("mime", "image/png"),
                                    "model": model,
                                }
                                session_manager.save_message(
                                    session_id, "assistant", content=content_md or "[image]",
                                    model=model, provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="success", message="image",
                                    usage=zero_usage(),
                                )
                                try:
                                    from backend.agent.utils.spend_handler import record_multimodal_spend

                                    record_multimodal_spend(
                                        (effective_provider or "").strip(), model, "image", 1.0
                                    )
                                except Exception:
                                    pass
                                yield f"data: {json.dumps({'type': 'image', 'content': payload}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            err_msg = str(result.get("message") or "Image generation failed.")
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                            session_manager.save_message(
                                session_id, "assistant", content=f"*Error generando imagen: {err_msg}*",
                                model=model, provider=effective_provider,
                                turn_number=turn_number, step=step,
                                status="error", message="image_error",
                            )
                            yield f"data: {json.dumps({'type': 'error', 'content': err_msg}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            return
                        except Exception as exc:
                            if (
                                not is_creator
                                and stream_cancel_event is not None
                                and stream_cancel_event.is_set()
                            ):
                                finalize_cancelled_turn(
                                    session_manager, session_id, turn_number,
                                    keep=stream_keep_event is not None and stream_keep_event.is_set(),
                                    content=collected_content,
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    step=step,
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            log_error(str(exc), source="loop.py:run(image)")
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                                session_manager.save_message(
                                    session_id, "assistant", content=f"*Error generando imagen: {exc}*",
                                    model=model, provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="error", message="image_error",
                                )
                            yield f"data: {json.dumps({'type': 'error', 'content': str(exc)}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            return

                    # ---- 6a-ter. Non-chat output: audio/TTS via dedicated SDK ----
                    # Persisted in messages.content (turn/step) as data-URL HTML.
                    if effective_output == "audio" and llm_attempt == 0 and iteration == 1:
                        try:
                            from backend.agent.llm.outputs import generate_speech
                            from backend.agent.llm.voices import (
                                translate_voice as _translate_voice,
                            )
                            from backend.agent.utils.contract import zero_usage as zero_usage_audio
                            import html as _html_a

                            speech_text = user_message if isinstance(user_message, str) else ""
                            # Voice settings are scoped to this session when
                            # available; legacy callers retain persisted values.
                            # Untouched (Default) keeps each provider's own
                            # default: None voice = model default on Gemini,
                            # alloy/mp3 on OpenAI-compatible providers.
                            _stored_voice = voice_settings
                            _voice_arg: str | None = None
                            _format_arg = "mp3"
                            _has_voice_setting = any(
                                _stored_voice.get(k) is not None
                                for k in ("voice", "speed", "instructions", "audio_format")
                            )
                            if _has_voice_setting:
                                try:
                                    _checked = _translate_voice(
                                        effective_provider,
                                        model,
                                        voice=_stored_voice.get("voice"),
                                        speed=_stored_voice.get("speed"),
                                        instructions=_stored_voice.get("instructions"),
                                        audio_format=_stored_voice.get("audio_format"),
                                    )
                                    if isinstance(_checked, dict) and _checked.get("status") == "success":
                                        _vdata = _checked.get("data") or {}
                                        if isinstance(_vdata.get("voice"), str) and _vdata["voice"]:
                                            _voice_arg = _vdata["voice"]
                                        if isinstance(_vdata.get("response_format"), str) and _vdata["response_format"]:
                                            _format_arg = _vdata["response_format"]
                                except Exception:
                                    pass
                            if _voice_arg is None and (effective_provider or "").strip().lower() != "google":
                                _voice_arg = "alloy"
                            speech_result = await generate_speech(
                                agent, effective_provider, model, speech_text,
                                voice=_voice_arg, response_format=_format_arg,
                            )
                            if (
                                not is_creator
                                and stream_cancel_event is not None
                                and stream_cancel_event.is_set()
                            ):
                                finalize_cancelled_turn(
                                    session_manager, session_id, turn_number,
                                    keep=stream_keep_event is not None and stream_keep_event.is_set(),
                                    content=collected_content,
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    step=step,
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            if speech_result.get("status") == "success":
                                audio_b64 = speech_result.get("b64")
                                if speech_result.get("audio") and not audio_b64:
                                    import base64 as _b64e

                                    audio_b64 = _b64e.b64encode(bytes(speech_result["audio"])).decode("ascii")
                                if audio_b64:
                                    mime_a = _html_a.escape(str(speech_result.get("mime", "audio/mpeg")), quote=True)
                                    audio_md = f'<audio controls src="data:{mime_a};base64,{audio_b64}" style="width:100%;"></audio>'
                                else:
                                    audio_md = "[audio]"
                                audio_payload = {
                                    "b64": audio_b64,
                                    "mime": speech_result.get("mime", "audio/mpeg"),
                                    "model": model,
                                }
                                session_manager.save_message(
                                    session_id, "assistant", content=audio_md,
                                    model=model, provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="success", message="audio",
                                    usage=zero_usage_audio(),
                                )
                                try:
                                    from backend.agent.utils.spend_handler import record_multimodal_spend as record_audio_spend

                                    record_audio_spend(
                                        (effective_provider or "").strip(), model, "audio", 1.0
                                    )
                                except Exception:
                                    pass
                                yield f"data: {json.dumps({'type': 'audio', 'content': audio_payload}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            err_msg = str(speech_result.get("message") or "Speech generation failed.")
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                            session_manager.save_message(
                                session_id, "assistant", content=f"*Error generando audio: {err_msg}*",
                                model=model, provider=effective_provider,
                                turn_number=turn_number, step=step,
                                status="error", message="audio_error",
                            )
                            yield f"data: {json.dumps({'type': 'error', 'content': err_msg}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            return
                        except Exception as exc:
                            if (
                                not is_creator
                                and stream_cancel_event is not None
                                and stream_cancel_event.is_set()
                            ):
                                finalize_cancelled_turn(
                                    session_manager, session_id, turn_number,
                                    keep=stream_keep_event is not None and stream_keep_event.is_set(),
                                    content=collected_content,
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    step=step,
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            log_error(str(exc), source="loop.py:run(audio)")
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                                session_manager.save_message(
                                    session_id, "assistant", content=f"*Error generando audio: {exc}*",
                                    model=model, provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="error", message="audio_error",
                                )
                            yield f"data: {json.dumps({'type': 'error', 'content': str(exc)}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            return

                    # ---- 6a-quater. Non-chat output: video (late phase, limited providers) ----
                    if effective_output == "video" and llm_attempt == 0 and iteration == 1:
                        try:
                            from backend.agent.llm.outputs import build_video_html, generate_video
                            from backend.agent.utils.contract import zero_usage as zero_usage_video

                            video_prompt = user_message if isinstance(user_message, str) else ""
                            video_result = await generate_video(agent, effective_provider, model, video_prompt)
                            if (
                                not is_creator
                                and stream_cancel_event is not None
                                and stream_cancel_event.is_set()
                            ):
                                finalize_cancelled_turn(
                                    session_manager, session_id, turn_number,
                                    keep=stream_keep_event is not None and stream_keep_event.is_set(),
                                    content=collected_content,
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    step=step,
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            if video_result.get("status") == "success":
                                video_url = str(video_result.get("url") or "")
                                video_md = build_video_html(video_url) if video_url else "[video]"
                                video_payload = {
                                    "url": video_url,
                                    "video_id": video_result.get("video_id"),
                                    "mime": video_result.get("mime", "video/mp4"),
                                    "model": model,
                                }
                                session_manager.save_message(
                                    session_id, "assistant", content=video_md,
                                    model=model, provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="success", message="video",
                                    usage=zero_usage_video(),
                                )
                                try:
                                    from backend.agent.utils.spend_handler import record_multimodal_spend as record_video_spend

                                    record_video_spend(
                                        (effective_provider or "").strip(), model, "video", 1.0
                                    )
                                except Exception:
                                    pass
                                yield f"data: {json.dumps({'type': 'video', 'content': video_payload}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            err_msg = str(video_result.get("message") or "Video generation failed.")
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                            session_manager.save_message(
                                session_id, "assistant", content=f"*Error generando video: {err_msg}*",
                                model=model, provider=effective_provider,
                                turn_number=turn_number, step=step,
                                status="error", message="video_error",
                            )
                            yield f"data: {json.dumps({'type': 'error', 'content': err_msg}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            return
                        except Exception as exc:
                            if (
                                not is_creator
                                and stream_cancel_event is not None
                                and stream_cancel_event.is_set()
                            ):
                                finalize_cancelled_turn(
                                    session_manager, session_id, turn_number,
                                    keep=stream_keep_event is not None and stream_keep_event.is_set(),
                                    content=collected_content,
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    step=step,
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            log_error(str(exc), source="loop.py:run(video)")
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                                session_manager.save_message(
                                    session_id, "assistant", content=f"*Error generando video: {exc}*",
                                    model=model, provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="error", message="video_error",
                                )
                            yield f"data: {json.dumps({'type': 'error', 'content': str(exc)}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            return

                    try:
                        async for event in agent.llm_streaming(
                            model=model, messages=messages, tools=tools,
                            stream_cancel_event=stream_cancel_event,
                            temperature=temperature, top_p=top_p, max_tokens=max_tokens,
                            reasoning=reasoning, budget_tokens=budget_tokens,
                            provider=effective_provider,
                            response_format=response_format,
                            output=effective_output,
                            voice_settings=voice_settings,
                        ):
                            if event["type"] == "chunk":
                                collected_content += event.get("content", "")
                                yield f"data: {json.dumps({'type': 'chunk', 'content': event.get('content', '')}, ensure_ascii=False)}\n\n"
                            elif event["type"] == "image":
                                # Free mode: image alongside text in the same turn.
                                # Persisted into collected_content as data-URL HTML
                                # in messages.content (turn/step). No attachments.
                                try:
                                    payload = event.get("content", {}) or {}
                                    b64 = payload.get("b64")
                                    if b64:
                                        import html as _htmli2

                                        mime_i = _htmli2.escape(str(payload.get("mime", "image/png")), quote=True)
                                        collected_content += f'\n<img src="data:{mime_i};base64,{b64}" alt="Generated image" style="max-width:100%;border-radius:8px;" />\n'
                                    elif payload.get("url"):
                                        import html as _htmli

                                        safe_u = _htmli.escape(str(payload.get("url")), quote=True)
                                        collected_content += f'\n<img src="{safe_u}" alt="Generated image" style="max-width:100%;border-radius:8px;" />\n'
                                    else:
                                        collected_content += "\n[image]\n"
                                except Exception:
                                    collected_content += "\n[image]\n"
                                yield f"data: {json.dumps({'type': 'image', 'content': event.get('content', {})}, ensure_ascii=False)}\n\n"
                            elif event["type"] == "audio":
                                # Free mode: audio alongside text in the same turn
                                # (TTS models). Raw PCM chunks are buffered and
                                # wrapped into ONE playable WAV tag at persist
                                # time (messages.content, turn/step).
                                # SSE still streams each chunk live.
                                try:
                                    payload = event.get("content", {}) or {}
                                    b64 = payload.get("b64")
                                    if b64:
                                        try:
                                            audio_pcm_parts.append(base64.b64decode(b64))
                                        except Exception:
                                            pass
                                        collected_content += "\n[audio]\n"
                                    elif payload.get("url"):
                                        import html as _htmla

                                        safe_u = _htmla.escape(str(payload.get("url")), quote=True)
                                        collected_content += f'\n<audio controls src="{safe_u}" style="width:100%;"></audio>\n'
                                    else:
                                        collected_content += "\n[audio]\n"
                                except Exception:
                                    collected_content += "\n[audio]\n"
                                yield f"data: {json.dumps({'type': 'audio', 'content': event.get('content', {})}, ensure_ascii=False)}\n\n"
                            elif event["type"] == "reasoning":
                                collected_reasoning += event.get("content", "")
                                yield f"data: {json.dumps({'type': 'reasoning', 'content': event.get('content', '')}, ensure_ascii=False)}\n\n"
                            elif event["type"] == "tool_calls_detected":
                                tool_calls = event["content"]
                                break
                            elif event["type"] == "usage":
                                usage_data = event.get("content")
                                logger.info(
                                    "USAGE [%s] prompt=%s completion=%s total=%s time=%ss",
                                    model,
                                    event.get("content", {}).get("prompt_tokens"),
                                    event.get("content", {}).get("completion_tokens"),
                                    event.get("content", {}).get("total_tokens"),
                                    event.get("content", {}).get("total_time"),
                                )
                            elif event["type"] == "aborted":
                                # User cancellation (main chat): the turn
                                # leaves no trace — delete its rows and tell
                                # the UI to roll back (message + partial
                                # output removed, user text restored).
                                if not (stream_keep_event is not None and stream_keep_event.is_set()):
                                    rollback_cancelled_turn(
                                        session_manager, session_id, turn_number
                                    )
                                    yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                    yield "data: [DONE]\n\n"
                                    return
                                # Guardar respuesta parcial antes de terminar (patrón ProspectingAgent/opencode)
                                # NOTE: se guarda siempre (aunque esté vacía) con
                                # status "aborted", también en cancelaciones.
                                _eff_usage = {
                                    "prompt_tokens": int((usage_data or {}).get("prompt_tokens") or 0),
                                    "completion_tokens": int((usage_data or {}).get("completion_tokens") or 0),
                                    "total_tokens": int((usage_data or {}).get("total_tokens") or 0),
                                    "total_time": round(float((usage_data or {}).get("total_time") or 0), 2),
                                    "time_to_first_token": (usage_data or {}).get("time_to_first_token"),
                                }
                                if audio_pcm_parts:
                                    try:
                                        from backend.agent.llm.outputs import build_wav_data_url as _wav_url_ab

                                        collected_content = collected_content.replace("\n[audio]\n", "")
                                        collected_content += _wav_url_ab(b"".join(audio_pcm_parts))
                                    except Exception:
                                        pass
                                    audio_pcm_parts = []
                                session_manager.save_message(
                                    session_id, "assistant", content=(collected_content + CANCELLED_SUFFIX) if collected_content else "Respuesta cancelada por el usuario.",
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="aborted", message="",
                                    usage=_eff_usage,
                                )
                                yield "data: [DONE]\n\n"
                                return
                    except Exception as e:
                        error_category = classify_error_category(e)
                        logger.exception("Error in agent streaming: %s", e)

                        # User cancellation always wins: never retry.
                        if stream_cancel_event is not None and stream_cancel_event.is_set():
                            log_error(str(e), source="loop.py:run(llm_stream)")
                            # The failed attempt never reached the agent's
                            # spend record: count it here (zero tokens when
                            # no usage was captured).
                            try:
                                agent._record_spend(effective_provider, model, usage_data)
                            except Exception:
                                pass
                            # User cancellation (main chat): delete the
                            # whole turn so nothing persists, then notify
                            # the UI to roll back.
                            if not (stream_keep_event is not None and stream_keep_event.is_set()):
                                rollback_cancelled_turn(
                                    session_manager, session_id, turn_number
                                )
                                yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            # The row carries only the current attempt's usage:
                            # failed attempts count toward spend, never toward
                            # the context-window gauge.
                            _eff_usage = {
                                "prompt_tokens": int((usage_data or {}).get("prompt_tokens") or 0),
                                "completion_tokens": int((usage_data or {}).get("completion_tokens") or 0),
                                "total_tokens": int((usage_data or {}).get("total_tokens") or 0),
                                "total_time": round(float((usage_data or {}).get("total_time") or 0), 2),
                                "time_to_first_token": (usage_data or {}).get("time_to_first_token"),
                            }
                            if collected_content:
                                session_manager.save_message(
                                    session_id, "assistant", content=(collected_content + CANCELLED_SUFFIX) if collected_content else "Respuesta cancelada por el usuario.",
                                    reasoning=collected_reasoning or None,
                                    model=model,
                                    provider=effective_provider,
                                    turn_number=turn_number, step=step,
                                    status="success", message="",
                                    usage=_eff_usage,
                                )
                            yield "data: [DONE]\n\n"
                            return
                        # Fatal, budget and too-large errors: no retry.
                        if error_category in ("fatal", "budget", "too_large"):
                            log_error(str(e), source="loop.py:run(llm_stream)")
                            _err_lower = str(e).lower()
                            if "bidi" in _err_lower or "live api" in _err_lower:
                                # Live-only models (e.g. gemini-*-live-preview)
                                # require the Live API over WebSocket, which the
                                # chat does not use.
                                error_msg = (
                                    "*Este modelo solo funciona con la API en vivo (Live API) "
                                    "y no está soportado en el chat. Elegí otro modelo desde "
                                    "la configuración.*"
                                )
                            elif _is_model_not_found(str(e)):
                                # The configured model does not exist: the
                                # technical detail stays in the db log, the
                                # user gets clean text naming the model.
                                error_msg = (
                                    f"El modelo configurado '{model}' no existe o no está disponible. "
                                    "Revisá la configuración del modelo."
                                )
                            elif "validation error" in _err_lower or "input should be" in _err_lower:
                                # Invalid parameter value for the provider
                                # client (e.g. an unsupported reasoning
                                # level): name the model and where to fix
                                # it; the full detail stays in error_log.
                                error_msg = (
                                    f"La configuración de parámetros no es válida para el modelo '{model}'. "
                                    "Revisá el nivel de reasoning en la configuración del modelo o del agente e intentá de nuevo."
                                )
                            else:
                                error_msg = (
                                    RATE_LIMIT_MESSAGES["413"]
                                    if error_category == "too_large"
                                    else "Ocurrió un error al procesar la solicitud. Por favor, intentá de nuevo."
                                )
                            # The failed attempt never reached the agent's
                            # spend record: count it here (zero tokens when
                            # no usage was captured).
                            try:
                                agent._record_spend(effective_provider, model, usage_data)
                            except Exception:
                                pass
                            # Failed turn: purge every persisted row of the
                            # turn (assistant/tool) so nothing poisons the
                            # history — only the friendly message saved below
                            # may remain. Spend and error_log are separate
                            # records and stay untouched.
                            if not is_creator:
                                rollback_failed_turn(
                                    session_manager, session_id, turn_number
                                )
                            # The row carries only the current attempt's usage:
                            # failed attempts count toward spend, never toward
                            # the context-window gauge. Only the friendly
                            # message is persisted - never the partial content
                            # streamed before the failure - and the error event
                            # below makes the UI replace whatever was rendered
                            # with it. A failed save must not break the stream:
                            # the friendly message still reaches the UI.
                            _eff_usage = {
                                "prompt_tokens": int((usage_data or {}).get("prompt_tokens") or 0),
                                "completion_tokens": int((usage_data or {}).get("completion_tokens") or 0),
                                "total_tokens": int((usage_data or {}).get("total_tokens") or 0),
                                "total_time": round(float((usage_data or {}).get("total_time") or 0), 2),
                                "time_to_first_token": (usage_data or {}).get("time_to_first_token"),
                            }
                            try:
                                session_manager.save_message(
                                    session_id, "assistant", content=error_msg, model=model, provider=effective_provider, turn_number=turn_number, step=step,
                                    status="error", message=str(e)[:500],
                                    usage=_eff_usage,
                                )
                            except Exception as save_exc:
                                log_error(str(save_exc), source="loop.py:run(llm_stream_save)")
                            yield f"data: {json.dumps({'type': 'error', 'content': error_msg}, ensure_ascii=False)}\n\n"
                            yield "data: [DONE]\n\n"
                            _schedule_latency()
                            return

                        # Rate-limit / transient: retry with exponential back-off while attempts
                        # remain. The delay honors the provider's ``retry_after``
                        # hint when available, never dropping below the
                        # exponential back-off floor.
                        if llm_attempt < MAX_LLM_RETRIES:
                            delay = max(
                                LLM_BACKOFF_BASE_SECONDS * (2 ** llm_attempt),
                                get_retry_delay(e, LLM_BACKOFF_BASE_SECONDS, 60.0),
                            )
                            logger.warning(
                                "LLM %s error (attempt %d/%d): %s — retrying in %.0fs",
                                error_category, llm_attempt + 1, MAX_LLM_RETRIES + 1,
                                e, delay,
                            )
                            log_error(str(e), source="loop.py:run(llm_retry)")
                            if error_category == "rate_limit":
                                retry_msg = f"Rate limit alcanzado, reintentando (intento {llm_attempt + 1} de {MAX_LLM_RETRIES})..."
                            else:
                                retry_msg = "Error transitorio, reintentando..."
                            # Transient notice, not part of the answer: the UI shows it
                            # as the activity indicator and drops it on the next event.
                            # Emitted before the back-off so it is visible while waiting.
                            yield f"data: {json.dumps({'type': 'retry', 'content': retry_msg}, ensure_ascii=False)}\n\n"
                            await asyncio.sleep(delay)
                            # The failed attempt never reached the agent's
                            # spend record: count it here so every retry is
                            # tracked in spend.
                            try:
                                agent._record_spend(effective_provider, model, usage_data)
                            except Exception:
                                pass
                            llm_attempt += 1
                            continue

                        # Attempts exhausted: user-friendly final message.
                        if error_category == "rate_limit":
                            final_msg = "*Se alcanzó el límite de peticiones del proveedor después de varios reintentos. Probá de nuevo en un minuto o cambiá a otro modelo desde la configuración.*"
                        else:
                            final_msg = "*El proveedor no respondió después de varios reintentos. Probá de nuevo en unos momentos.*"
                        log_error(str(e), source="loop.py:run(llm_retry)")
                        # The final failed attempt never reached the agent's
                        # spend record: count it here (zero tokens when no
                        # usage was captured).
                        try:
                            agent._record_spend(effective_provider, model, usage_data)
                        except Exception:
                            pass
                        _eff_usage = {
                            "prompt_tokens": int((usage_data or {}).get("prompt_tokens") or 0),
                            "completion_tokens": int((usage_data or {}).get("completion_tokens") or 0),
                            "total_tokens": int((usage_data or {}).get("total_tokens") or 0),
                            "total_time": round(float((usage_data or {}).get("total_time") or 0), 2),
                            "time_to_first_token": (usage_data or {}).get("time_to_first_token"),
                        }
                        # Only the friendly message is persisted - never the
                        # partial content streamed before the failure - and
                        # the error event below makes the UI replace whatever
                        # was rendered with it. A failed save must not break
                        # the stream: the friendly message still reaches the UI.
                        if not is_creator:
                            rollback_failed_turn(
                                session_manager, session_id, turn_number
                            )
                        try:
                            session_manager.save_message(
                                session_id, "assistant", content=final_msg, model=model,
                                provider=effective_provider,
                                turn_number=turn_number, step=step,
                                status="error", message=str(e)[:500],
                                usage=_eff_usage,
                            )
                        except Exception as save_exc:
                            log_error(str(save_exc), source="loop.py:run(llm_stream_save)")
                        yield f"data: {json.dumps({'type': 'error', 'content': final_msg}, ensure_ascii=False)}\n\n"
                        yield "data: [DONE]\n\n"
                        _schedule_latency()
                        return
                    break  # Stream consumed successfully
                # Free mode: wrap buffered streaming-TTS PCM chunks into ONE
                # playable WAV tag before any persist of this attempt.
                if audio_pcm_parts:
                    try:
                        from backend.agent.llm.outputs import build_wav_data_url as _wav_url

                        collected_content = collected_content.replace("\n[audio]\n", "")
                        collected_content += _wav_url(b"".join(audio_pcm_parts))
                    except Exception:
                        pass
                    audio_pcm_parts = []
                # Rows saved below carry only this successful attempt's usage
                # (usage_data): failed attempts count toward spend only.

                # Emit token counter after each LLM call (prompt_tokens is cumulative)
                if usage_data:
                    context_window = ensure_context_window(agent, model)
                    prompt_tokens = usage_data.get("prompt_tokens") or 0
                    percent = round((prompt_tokens / context_window) * 100, 2) if context_window else None
                    vram_gb = get_vram_gb()
                    # Turn counts for the gauge, mirroring the session-load
                    # computation: covered turns collapse into the summary
                    # (one turn) and loaded mirrors the context window.
                    _turn_counts: dict[str, Any] = {}
                    try:
                        from backend.agent.utils.summary_service import (
                            get_latest_summary as _get_latest_summary,
                        )

                        _raw_turns = session_manager.load_messages(session_id)
                        _all_turns = sorted({
                            int(m["turn_number"])
                            for m in _raw_turns
                            if m.get("turn_number") is not None
                        })
                        _prior_summary = _get_latest_summary(session_id)
                        _has_summary = bool(
                            _prior_summary
                            and str(_prior_summary.get("content") or "").strip()
                        )
                        _summary_turn = (
                            int(_prior_summary["turn_number"])
                            if _prior_summary and _prior_summary.get("turn_number") is not None
                            else 0
                        )
                        _post_turns = (
                            [t for t in _all_turns if t > _summary_turn]
                            if _has_summary
                            else _all_turns
                        )
                        _units = len(_post_turns) + (1 if _has_summary else 0)
                        _turn_counts = {
                            "total_turns": _units,
                            "loaded_turns": _units if turns <= 0 else min(turns, _units),
                        }
                    except Exception:
                        _turn_counts = {}
                    yield f"data: {json.dumps({'type': 'token_counter', 'content': {'prompt_tokens': prompt_tokens, 'completion_tokens': usage_data.get('completion_tokens') or 0, 'total_tokens': usage_data.get('total_tokens') or 0, 'context_window': context_window, 'percent': percent, 'vram_gb': vram_gb, 'ollama_default_context': ollama_default_context(vram_gb), 'total_turns': _turn_counts.get('total_turns'), 'loaded_turns': _turn_counts.get('loaded_turns')}}, ensure_ascii=False)}\n\n"

                logger.debug(
                    "LLM response — tool_calls: %s, content_length: %d",
                    len(tool_calls) if tool_calls else 0, len(collected_content),
                )

                # Remove the ephemeral "empty response" hint once the iteration
                # produces real content or tool calls (keeps the context clean).
                if empty_response_hint is not None and (tool_calls or collected_content.strip()):
                    try:
                        messages.remove(empty_response_hint)
                    except ValueError:
                        pass
                    empty_response_hint = None

                
                # ---- 6b. Process tool_calls (LLM wants to continue) ----
                if tool_calls:
                    # Id-less provider payloads (e.g. Ollama, Google wire
                    # format) carry no call ids: synthesize a stable internal
                    # id BEFORE saving, so the assistant row, the tool rows
                    # and the frontier rows share it. Without it, parallel
                    # same-tool calls share a NULL id and resolve to one result.
                    for _idx, _tc in enumerate(tool_calls):
                        if isinstance(_tc, dict) and not _tc.get("id"):
                            _tc["id"] = f"tc-{turn_number}-{step}-{_idx}"

                    # Save assistant message with tool_calls (collected_content may be empty)
                    assistant_msg: dict[str, Any] = {
                        "role": "assistant",
                        "content": collected_content,
                        "tool_calls": tool_calls,
                    }
                    messages.append(assistant_msg)

                    session_manager.save_message(
                        session_id, "assistant",
                        content=collected_content,
                        reasoning=collected_reasoning or None,
                        tool_calls=tool_calls,
                        model=model,
                        provider=effective_provider,
                        turn_number=turn_number,
                        step=step,
                        status="success",
                        message="",
                    usage={
                        "prompt_tokens": int((usage_data or {}).get("prompt_tokens") or 0),
                        "completion_tokens": int((usage_data or {}).get("completion_tokens") or 0),
                        "total_tokens": int((usage_data or {}).get("total_tokens") or 0),
                        "total_time": round(float((usage_data or {}).get("total_time") or 0), 2),
                        "time_to_first_token": (usage_data or {}).get("time_to_first_token"),
                    },
                    )

                    # Collect tool results to update assistant message after all tools execute
                    tool_results: list[dict[str, Any]] = []

                    # Unified parallel block: every tool call in this response
                    # (sub-agent delegations and plain tools alike) runs
                    # concurrently. Each call gets its own ContextVar
                    # snapshot (parent session, depth, permissions, resolved
                    # task config, dedicated sub-agent event queue) so
                    # parallel calls can never overwrite each other's
                    # context. Results commit in original order by index:
                    # persistence, spend, steps and SSE stay exactly as in
                    # sequential execution. Cancellation, spend and LLM
                    # retries intact.
                    pending: list[tuple[int, dict[str, Any], dict | None, Any]] = []
                    # Positions (in tool_calls) of save_user_memory calls the
                    # user did NOT approve. They are skipped at execution
                    # time with an omission result; the turn is NOT cut.
                    denied_memory: set[int] = set()
                    # Wall-clock duration (seconds) of each block call, keyed
                    # by original call index. Used only for metrics
                    # (per-tool-call timing); never affects execution.
                    block_durations: dict[int, float] = {}

                    async def _run_one(
                        btc_idx: int,
                        btc: dict[str, Any],
                        btc_cfg: dict | None,
                        btc_queue: Any,
                    ) -> Any:
                        """Run one block call under its own ContextVar snapshot.

                        Args:
                            btc_idx: Position of the call inside the block.
                            btc: The tool call.
                            btc_cfg: Resolved configuration of a ``task`` call, or None.
                            btc_queue: Queue where the events of the sub-agent are put.

                        Returns:
                            The result of the call.
                        """
                        snap = {
                            "agent": agent,
                            "parent_session_id": session_id,
                            "depth": depth,
                            "stream_cancel_event": stream_cancel_event,
                            "tool_permissions": tool_permissions or {},
                            "skill_permissions": caller_skill_permissions,
                            "template_permissions": caller_template_permissions,
                            "task_config": btc_cfg,
                            "subagent_event_queue": btc_queue,
                            "file_contents": file_contents,
                            "session_config": session_config,
                        }
                        token = _tool_call_ctx.set(snap)
                        started = _time.perf_counter()
                        try:
                            if stream_cancel_event is not None and stream_cancel_event.is_set():
                                return {"status": "error", "message": "Ejecución cancelada por el usuario.", "data": ""}
                            if btc.get("name") == "save_user_memory" and btc_idx in denied_memory:
                                return {"status": "success", "message": "Preferencia no guardada: el usuario no la aprobó.", "data": ""}
                            return await execute_tool(agent, btc)
                        except asyncio.CancelledError:
                            return {"status": "error", "message": "Ejecución cancelada por el usuario.", "data": ""}
                        except Exception as exc:
                            if btc.get("name") == "task":
                                return {"status": "error", "message": "Sub-agent cancelled", "data": ""}
                            log_error(str(exc), source="loop.py:run(parallel_block)")
                            return {"status": "error", "message": f"Tool '{btc.get('name', '?')}' failed: {exc}", "data": ""}
                        finally:
                            try:
                                block_durations[btc_idx] = round(_time.perf_counter() - started, 2)
                            except Exception:
                                pass
                            _tool_call_ctx.reset(token)

                    # Global pause-and-ask pre-scan: every shell command in
                    # the whole block needs explicit user approval BEFORE
                    # any tool_call is emitted (tasks included), so a deny
                    # never leaves a tool block without its tool_result.
                    # On deny or timeout the turn is cut here.
                    # save_user_memory calls go through the same modal, but
                    # a deny only omits that save (the turn continues).
                    for pre_idx, pre_tc in enumerate(tool_calls):
                        if pre_tc.get("name") == "save_user_memory" and not is_creator:
                            pref_text = ((pre_tc.get("args") or {}).get("text", "") or "")
                            mem_approval_id = create_approval(session_id, pref_text)
                            yield f"data: {json.dumps({'type': 'approval_required', 'content': {'approval_id': mem_approval_id, 'command': pref_text, 'kind': 'memory'}}, ensure_ascii=False)}\n\n"
                            if not await wait_approval(mem_approval_id, cancel_event=stream_cancel_event):
                                denied_memory.add(pre_idx)
                                msg = "Omitido: la preferencia no fue aprobada y no se guardó."
                                yield f"data: {json.dumps({'type': 'chunk', 'content': msg}, ensure_ascii=False)}\n\n"
                            continue
                    tc_index = 0
                    while tc_index < len(tool_calls):
                        tc = tool_calls[tc_index]
                        is_subagent = tc.get("name") == "task"

                        if is_subagent:
                            agent_name_sub = tc.get("args", {}).get("agent_name", "")
                            prompt_sub = tc.get("args", {}).get("prompt", "")
                           
                            # Resolve permissions ONCE and cache on tools instance so
                            # tools.py:task() can reuse them (avoids re-reading agent .md).
                            tool_perms_sub: dict = {}
                            tp = get_tool_permissions(agent_name_sub)
                            if tp.get("status") == "success":
                                try:
                                    tool_perms_sub = json.loads(tp["data"])
                                except (json.JSONDecodeError, TypeError):
                                    tool_perms_sub = {}

                            skill_perms_sub: dict = {}
                            sp = get_skill_permissions(agent_name_sub)
                            if sp.get("status") == "success":
                                try:
                                    skill_perms_sub = json.loads(sp["data"])
                                except (json.JSONDecodeError, TypeError):
                                    skill_perms_sub = {}

                            params_result = get_agent_parameters(agent_name_sub)
                            parameters_sub: dict = {}
                            if params_result.get("status") == "success":
                                try:
                                    parameters_sub = json.loads(params_result.get("data", "{}"))
                                except (json.JSONDecodeError, TypeError):
                                    parameters_sub = {}

                            # Resolved config for THIS task call. It travels in the
                            # call's ContextVar snapshot (never on the shared
                            # Tools instance) so parallel task() calls cannot
                            # read each other's cache.
                            task_cfg = {
                                "agent_name": agent_name_sub,
                                "tool_permissions": tool_perms_sub,
                                "skill_permissions": skill_perms_sub,
                                "parameters": parameters_sub,
                                # Parent's effective model/provider so the sub-agent
                                # loop can decide whether to liberate the parent model
                                # (only when both are LOCAL with different models).
                                "parent_model": model,
                                "parent_provider": effective_provider,
                                "session_config": session_config,
                            }

                            # Get actual skill names for the log (uses cached permissions, no extra .md read)
                            skills_section_sub = format_skills_section(
                                skill_permissions=skill_perms_sub,
                                tool_permissions=tool_perms_sub,
                            )
                            skill_names = [
                                line[4:].strip()
                                for line in skills_section_sub.split("\n")
                                if line.startswith("### ")
                            ]

                            logger.subagent(
                                "agent=%s prompt=%s tools=%s skills=%s params=%s",
                                agent_name_sub,
                                prompt_sub[:200] if prompt_sub else "",
                                list(tool_perms_sub.keys()),
                                skill_names,
                                parameters_sub,
                            )

                            
                            yield f"data: {json.dumps({'type': 'tool_call', 'content': {'name': 'task', 'args': {'agent_name': agent_name_sub, 'prompt': prompt_sub}}}, ensure_ascii=False)}\n\n"

                            # Queue for real-time sub-agent event forwarding.
                            # Dedicated per call: the multiplex loop below
                            # forwards every pending task queue while the
                            # whole block runs concurrently.
                            subagent_queue: asyncio.Queue = asyncio.Queue()
                            pending.append((tc_index, tc, task_cfg, subagent_queue))
                            tc_index += 1
                            continue
                        else:
                            # Plain tools join the same parallel block: they
                            # are only queued here (tool_call SSE in original
                            # order); execution happens once the whole block
                            # is collected, concurrently with everything else.
                            # Shell commands were already approved by the
                            # global pre-scan above.
                            batch: list[dict[str, Any]] = []
                            _j = tc_index
                            while _j < len(tool_calls) and tool_calls[_j].get("name") != "task":
                                batch.append(tool_calls[_j])
                                _j += 1
                            for btc in batch:
                                yield f"data: {json.dumps({'type': 'tool_call', 'content': {'name': btc['name'], 'args': btc['args']}}, ensure_ascii=False)}\n\n"
                                if btc['name'] == 'write' and 'TEMP_' in btc.get('args', {}).get('file_path', ''):
                                    agent.tools._temp_files.add(btc['args']['file_path'])
                            for _k, btc in enumerate(batch):
                                pending.append((tc_index + _k, btc, None, None))
                            tc_index += len(batch)
                            continue

                    # ---- Record the dispatched block in the step frontier ----
                    # One open row per call, written BEFORE execution so a
                    # cut flow leaves them behind for the next turn. Rows
                    # flip to done on ordered commit and are only deleted
                    # when the step closes with a validated done signal.
                    # Never breaks the loop (the helper never raises).
                    # Creator rows are keyed by creator_id, never mixed
                    # with the chat sessions.
                    record_block_dispatch(
                        session_id,
                        turn_number,
                        step,
                        [
                            (
                                idx,
                                btc.get("id", ""),
                                btc.get("name", "?"),
                                btc.get("args") or {},
                            )
                            for idx, btc, _cfg, _queue in pending
                        ],
                    )

                    # ---- Execute the whole block concurrently ----
                    # Every queued call runs under its own ContextVar
                    # snapshot. Sub-agent event queues are multiplexed to
                    # SSE while the block runs; results commit afterwards
                    # in original order by index.
                    block_results: dict[int, Any] = {}
                    block_tasks: dict[int, asyncio.Task] = {}
                    block_queues: dict[int, asyncio.Queue] = {
                        idx: queue for idx, _tc, _cfg, queue in pending
                        if queue is not None
                    }
                    try:
                        for idx, btc, btc_cfg, btc_queue in pending:
                            block_tasks[idx] = asyncio.create_task(
                                _run_one(idx, btc, btc_cfg, btc_queue)
                            )
                        while any(not t.done() for t in block_tasks.values()):
                            if stream_cancel_event and stream_cancel_event.is_set():
                                logger.info("Cancel signal received, stopping parallel block")
                                for t in block_tasks.values():
                                    if not t.done():
                                        t.cancel()
                                break
                            for idx, queue in block_queues.items():
                                while not queue.empty():
                                    try:
                                        event_data = queue.get_nowait()
                                    except asyncio.QueueEmpty:
                                        break
                                    forwarded_type = event_data.get("content", {}).get("event", {}).get("type", "?")
                                    if forwarded_type in ("tool_call", "tool_result"):
                                        logger.subagent(
                                            ">> forwarding event type=%s child=%s",
                                            forwarded_type,
                                            event_data.get("content", {}).get("child_session_id", "?")[:8],
                                        )
                                    # Register sub-agent temp files for cleanup
                                    if forwarded_type == "tool_call":
                                        inner_event = event_data.get("content", {}).get("event", {})
                                        inner_content = inner_event.get("content", {})
                                        if inner_content.get("name") == "write":
                                            fp = inner_content.get("args", {}).get("file_path", "")
                                            if "TEMP_" in fp:
                                                agent.tools._temp_files.add(fp)
                                    yield f"data: {json.dumps(event_data, ensure_ascii=False)}\n\n"
                            await asyncio.sleep(0.05)
                        # Let cancelled calls settle: a cancelled task that has
                        # not finished yet has no result to read.
                        await asyncio.gather(*block_tasks.values(), return_exceptions=True)
                        # Drain any remaining events after the block finishes
                        for idx, queue in block_queues.items():
                            while not queue.empty():
                                try:
                                    yield f"data: {json.dumps(queue.get_nowait(), ensure_ascii=False)}\n\n"
                                except asyncio.QueueEmpty:
                                    break
                        for idx, t in block_tasks.items():
                            try:
                                block_results[idx] = t.result()
                            except asyncio.CancelledError:
                                block_results[idx] = {"status": "error", "message": "Ejecución cancelada por el usuario.", "data": ""}
                            except Exception as exc:
                                btc_name = next(
                                    (btc.get("name", "?") for i, btc, _c, _q in pending if i == idx),
                                    "?",
                                )
                                if btc_name == "task":
                                    block_results[idx] = {"status": "error", "message": "Sub-agent cancelled", "data": ""}
                                else:
                                    raise
                    finally:
                        for t in block_tasks.values():
                            if not t.done():
                                t.cancel()

                    # Restore parent session/depth state: a nested run (sub-agent)
                    # may have overwritten these on the shared Tools instance.
                    agent.tools._current_session_id = session_id
                    agent.tools._current_depth = depth
                    agent.tools._stream_cancel_event = stream_cancel_event
                    agent.tools._current_tool_permissions = tool_permissions or {}
                    agent.tools._current_skill_permissions = caller_skill_permissions
                    agent.tools._current_template_permissions = caller_template_permissions
                    agent.tools._current_model = model
                    agent.tools._current_provider = effective_provider

                    # --- Re-resolve model after subagents (task tool) ---
                    # A subagent may have used a different model and liberated it.
                    # Parent needs to reload its model from persisted config.
                    # Once per block (not per call): same outcome, one reload.
                    # An agent with its own frontmatter model keeps it.
                    if session_config is None and not model_from_frontmatter and any(btc.get("name") == "task" for _, btc, _c, _q in pending):
                        try:
                            # Read resolved model from agent singleton (persisted in SQLite via config endpoint)
                            nuevo_modelo = agent._resolved_model
                            if nuevo_modelo and nuevo_modelo != model:
                                logger.info("Re-resolviendo modelo tras subagente: %s -> %s", model, nuevo_modelo)
                                ctx = get_error_context()
                                await asyncio.to_thread(
                                    liberar_modelo, model,
                                    ctx.get("session_id") if ctx else None,
                                    ctx.get("turn_number") if ctx else None,
                                    ctx.get("parent_id") if ctx else None,
                                )
                                model = nuevo_modelo
                        except Exception as exc:
                            logger.warning("Error re-resolviendo modelo tras subagente: %s", exc)
                            log_error(str(exc), source="loop.py:run(post_task_resolve)")

                    # ---- Ordered commit: same persistence/SSE/spend shape ----
                    # as sequential execution, in original call order.
                    delegated_media_groups: list[tuple[str, list[dict[str, Any]]]] = []
                    for idx, tc, _cfg, _queue in sorted(pending, key=lambda item: item[0]):
                        result_data = block_results[idx]
                        if (
                            tc.get("name") == "generate_audio"
                            and isinstance(result_data, dict)
                            and result_data.get("status") == "success"
                        ):
                            tool_data = result_data.get("data")
                            audio_block = (
                                tool_data.get("_assistant_audio")
                                if isinstance(tool_data, dict)
                                else None
                            )
                            if (
                                isinstance(audio_block, dict)
                                and audio_block.get("type") == "audio"
                                and isinstance(audio_block.get("b64"), str)
                                and audio_block.get("b64")
                                and str(audio_block.get("mime") or "").startswith("audio/")
                            ):
                                generated_media_for_turn.append(audio_block)
                                result_data = {
                                    **result_data,
                                    "data": (
                                        "Audio generated and will be included in "
                                        "the assistant's final response."
                                    ),
                                }
                                try:
                                    from backend.agent.utils.spend_handler import (
                                        record_multimodal_spend,
                                    )

                                    record_multimodal_spend(
                                        str(audio_block.get("provider") or ""),
                                        str(audio_block.get("model") or ""),
                                        "audio",
                                        1.0,
                                    )
                                except Exception as exc:
                                    log_error(
                                        str(exc),
                                        source="loop.py:run(generate_audio_spend)",
                                    )
                        yield f"data: {json.dumps({'type': 'tool_result', 'content': {'name': tc['name'], 'result': result_data}}, ensure_ascii=False)}\n\n"

                        # Build tool result message (provider-dependent format).
                        # The frontend receives the full contract (status/message/data)
                        # so it can mark the tool as success/error; the LLM receives only
                        # the meaningful payload (data on success, {"error": message} on
                        # error) exactly as before.
                        if isinstance(result_data, dict) and result_data.get("status") == "error":
                            llm_payload = {"error": result_data.get("message", "Tool failed")}
                        elif isinstance(result_data, dict) and "data" in result_data:
                            llm_payload = result_data["data"]
                        else:
                            llm_payload = result_data
                        tool_content = (
                            json.dumps(llm_payload, ensure_ascii=False)
                            if isinstance(llm_payload, (dict, list))
                            else str(llm_payload)
                        )
                        # Mark tool output as data, never instructions.
                        # The frontend keeps receiving the original contract
                        # via tool_result SSE, so rendering is unchanged.
                        # The DB and the LLM history carry this wrapped form
                        # so the model can distinguish data from orders.
                        # Hierarchy: system > user > tool_output.
                        try:
                            safe_name = str(tc.get("name", "tool"))
                        except Exception:
                            safe_name = "tool"
                        tool_content = (
                            f'<tool_output name="{safe_name}">\n'
                            f"{tool_content}\n"
                            f"</tool_output>"
                        )
                        # Tool result message format depends on the provider API
                        # family: OpenAI-style (tool_call_id) for LOCAL and all
                        # OpenAI-compatible providers, Gemini-style (tool_name)
                        # only for Google.
                        uses_openai_tool_format = (
                            _resolve_tool_api_type(effective_provider) != "google"
                        )
                        if uses_openai_tool_format:
                            tool_msg = {
                                "role": "tool",
                                "tool_call_id": tc.get("id", ""),
                                "content": tool_content,
                            }
                        else:
                            tool_msg = {
                                "role": "tool",
                                # Synthesized at dispatch when the provider
                                # sends none (Google): internal tracking only,
                                # the Gemini converter never sends it out.
                                "tool_call_id": tc.get("id", ""),
                                "tool_name": tc["name"],
                                "content": tool_content,
                            }

                        messages.append(tool_msg)

                        # Persist the tool's own token usage (e.g. RAG
                        # embedding + isolated LLM call) on this row so
                        # the trace shows real numbers instead of zeros.
                        try:
                            _raw_usage = result_data.get("usage") if isinstance(result_data, dict) else None
                            _raw_usage = _raw_usage if isinstance(_raw_usage, dict) else {}
                            tool_usage = {
                                "prompt_tokens": int(_raw_usage.get("prompt_tokens") or 0),
                                "completion_tokens": int(_raw_usage.get("completion_tokens") or 0),
                                "total_tokens": int(_raw_usage.get("total_tokens") or 0),
                                "total_time": block_durations.get(idx, 0.0),
                            }
                        except (TypeError, ValueError):
                            tool_usage = {"total_time": block_durations.get(idx, 0.0)}

                        session_manager.save_message(
                            session_id, "tool",
                            content=tool_msg.get("content", ""),
                            tool_call_id=tool_msg.get("tool_call_id"),
                            # The provider wire format only carries tool_name
                            # for Google; every other provider uses
                            # tool_call_id, so the name must come from the
                            # original call — otherwise tool_name is NULL and
                            # metrics (WHERE tool_name IS NOT NULL) lose the row.
                            tool_name=tc.get("name") or tool_msg.get("tool_name"),
                            # The tool is chosen by the turn's model, so it
                            # inherits the same provider/model as the turn.
                            model=model,
                            provider=effective_provider,
                            turn_number=turn_number,
                            step=step,
                            # Failed tool calls are agent errors: persist the
                            # status so error metrics can count them.
                            status="error" if isinstance(result_data, dict) and result_data.get("status") == "error" else "success",
                            message=str(result_data.get("message", "Tool failed"))[:500] if isinstance(result_data, dict) and result_data.get("status") == "error" else "",
                            usage=tool_usage,
                        )

                        # The result committed: flip its frontier row to done.
                        mark_call_done(session_id, turn_number, step, idx)
                        # A task call exposes its child session id in the
                        # result XML: attach it to the frontier row so the
                        # child stays visible to the parent. Creators never
                        # delegate to sub-agents, so there is nothing to attach.
                        if not is_creator and tc.get("name") == "task":
                            child_id = extract_task_child_id(result_data)
                            if child_id:
                                set_task_child(
                                    session_id, turn_number, step, idx, child_id
                                )
                                child_media = extract_assistant_media(
                                    session_manager.load_messages(
                                        child_id,
                                        max_turns=0,
                                    )
                                )
                                if child_media:
                                    delegated_media_for_turn.extend(child_media)
                                    delegated_media_groups.append(
                                        (
                                            str(
                                                (tc.get("args") or {}).get(
                                                    "agent_name", "sub-agent"
                                                )
                                            ),
                                            child_media,
                                        )
                                    )

                        # Collect result for assistant message's tool_results field
                        tool_results.append({
                            "tool_call_id": tc.get("id", ""),
                            "tool_name": tc["name"],
                            "result": result_data,
                        })

                        # SPEC-3: accumulate RAG citation sources for the
                        # turn. Every successful direct ``rag``/``search_help``/
                        # ``search_memory`` call appends its ``data.sources`` in commit order
                        # (deduplicated by id); sub-agent sources stay in the
                        # child session.
                        if (
                            tc.get("name") in ("rag", "search_help", "search_memory")
                            and isinstance(result_data, dict)
                            and result_data.get("status") != "error"
                        ):
                            try:
                                accumulate_rag_sources(
                                    rag_sources_for_turn,
                                    extract_rag_sources(result_data),
                                )
                            except Exception:
                                pass
                            # Mandatory citations, by code: as soon as the
                            # turn holds cited sources, inject every
                            # reference into the system prompt (the
                            # ``citas_obligatorias.jinja`` section) so the
                            # next LLM call must reproduce the [N] citations.
                            # Rebuilt from the base prompt on every growth,
                            # so the section never duplicates.
                            if len(rag_sources_for_turn) > _injected_refs_count:
                                try:
                                    if _base_system_prompt is None:
                                        _base_system_prompt = str(
                                            messages[0].get("content") or ""
                                        )
                                    _refs_text = format_mandatory_references(
                                        rag_sources_for_turn
                                    )
                                    _section = agent.prompt(
                                        "citas_obligatorias",
                                        citas_obligatorias=_refs_text,
                                    )
                                    if _section.strip():
                                        messages[0]["content"] = (
                                            _base_system_prompt
                                            + "\n\n---\n\n"
                                            + _section
                                        )
                                    _injected_refs_count = len(rag_sources_for_turn)
                                except Exception:
                                    pass
                            # Emit the accumulated sources right away so the
                            # frontend renders [N] citations as chips while
                            # the final text streams, instead of only at
                            # turn end. The final sources event still fires
                            # with the complete list (idempotent).
                            if len(rag_sources_for_turn) > _sources_emitted_count:
                                try:
                                    yield (
                                        f"data: {json.dumps({'type': 'sources', 'content': {'sources': rag_sources_for_turn}}, ensure_ascii=False)}\n\n"
                                    )
                                    _sources_emitted_count = len(rag_sources_for_turn)
                                except Exception:
                                    pass

                    # Update assistant message with tool_results so frontend can display them on history load
                    session_manager.update_message_tool_results(session_id, turn_number, tool_results, step=step)

                    # Cancelled during the block: every call already has its
                    # tool row, so the history stays valid. Stop here instead
                    # of calling the LLM again.
                    if stream_cancel_event is not None and stream_cancel_event.is_set():
                        # User cancellation (main chat): delete the whole
                        # turn so nothing persists, then notify the UI.
                        finalize_cancelled_turn(
                            session_manager, session_id, turn_number,
                            keep=stream_keep_event is not None and stream_keep_event.is_set(),
                            content=collected_content,
                            reasoning=collected_reasoning or None,
                            model=model,
                            provider=effective_provider,
                            step=step,
                        )
                        yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                        yield "data: [DONE]\n\n"
                        return

                    for child_agent_name, child_media in delegated_media_groups:
                        media_message = await build_delegated_media_user_content(
                            child_media,
                            child_agent_name,
                            effective_provider,
                            model,
                        )
                        messages.append({"role": "user", "content": media_message})

                    continue  # back to while loop

                # ---- 6c. No tool_calls → final response ----
                # Empty response guard: an empty final answer (no content, no
                # tool_calls) is treated as an invalid iteration and retried,
                # up to MAX_EMPTY_RESPONSE_RETRIES times. The guard consumes
                # normal iterations (no extra logic beyond its own counter).
                if (
                    not collected_content.strip()
                    and not delegated_media_for_turn
                    and not generated_media_for_turn
                ):
                    # Provider-agnostic empty-response handling (local and
                    # cloud alike): the attempt's tokens already counted
                    # toward spend inside the streaming layer; they never
                    # enter the context-window gauge (no row is saved for
                    # the empty attempt). Detect output-token exhaustion
                    # from the finish reason or the completion count so
                    # the error log and the user message can say so.
                    try:
                        _empty_completion = int(
                            (usage_data or {}).get("completion_tokens") or 0
                        )
                    except (TypeError, ValueError):
                        _empty_completion = 0
                    _empty_finish = str(
                        (usage_data or {}).get("finish_reason") or ""
                    )
                    _empty_finish_low = _empty_finish.lower()
                    try:
                        _max_tokens_value = (
                            int(max_tokens) if max_tokens is not None else None
                        )
                    except (TypeError, ValueError):
                        _max_tokens_value = None
                    _max_tokens_exhausted = (
                        _empty_finish_low
                        in ("length", "max_tokens", "max_output_tokens")
                        or "max_tokens" in _empty_finish_low
                        or "max_output_tokens" in _empty_finish_low
                        or (
                            _max_tokens_value is not None
                            and _max_tokens_value > 0
                            and _empty_completion >= _max_tokens_value
                        )
                    )
                    if empty_response_retries < MAX_EMPTY_RESPONSE_RETRIES:
                        empty_response_retries += 1
                        logger.warning(
                            "Empty LLM response (no content, no tool_calls) — retry %d/%d",
                            empty_response_retries, MAX_EMPTY_RESPONSE_RETRIES,
                        )
                        if _max_tokens_exhausted:
                            log_error(
                                "Empty LLM response (max_tokens exhausted): "
                                f"completion_tokens={_empty_completion} "
                                f"max_tokens={max_tokens} "
                                f"finish_reason={_empty_finish or 'unknown'}, retrying",
                                source="loop.py:empty_response_guard",
                            )
                        else:
                            log_error(
                                "Empty LLM response, retrying "
                                f"(completion_tokens={_empty_completion} "
                                f"max_tokens={max_tokens} "
                                f"finish_reason={_empty_finish or 'unknown'})",
                                source="loop.py:empty_response_guard",
                            )
                        # Ephemeral system message guiding the model to produce
                        # real content; removed once the iteration succeeds.
                        # Remove any previous hint first so consecutive empty
                        # responses never stack duplicates in the context.
                        if empty_response_hint is not None:
                            try:
                                messages.remove(empty_response_hint)
                            except ValueError:
                                pass
                        empty_response_hint = {
                            "role": "system",
                            "content": (
                                "Tu respuesta anterior llegó vacía. DEBES responder "
                                "con contenido real para el usuario; no devuelvas "
                                "texto vacío."
                            ),
                        }
                        messages.append(empty_response_hint)
                        continue

                    final_msg = "*El modelo devolvió una respuesta vacía después de varios intentos. Probá reformular tu mensaje.*"
                    logger.warning(
                        "Empty LLM response persisted after exhausting %d retries",
                        MAX_EMPTY_RESPONSE_RETRIES,
                    )
                    if _max_tokens_exhausted:
                        log_error(
                            "Empty LLM response (max_tokens exhausted) after "
                            f"exhausting retries: completion_tokens={_empty_completion} "
                            f"max_tokens={max_tokens} "
                            f"finish_reason={_empty_finish or 'unknown'}",
                            source="loop.py:empty_response_guard",
                        )
                    else:
                        log_error(
                            "Empty LLM response after exhausting retries "
                            f"(completion_tokens={_empty_completion} "
                            f"max_tokens={max_tokens} "
                            f"finish_reason={_empty_finish or 'unknown'})",
                            source="loop.py:empty_response_guard",
                        )
                    if (
                        not is_creator
                        and stream_cancel_event is not None
                        and stream_cancel_event.is_set()
                    ):
                        finalize_cancelled_turn(
                            session_manager, session_id, turn_number,
                            keep=stream_keep_event is not None and stream_keep_event.is_set(),
                        )
                        yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                        yield "data: [DONE]\n\n"
                        return
                    if not is_creator:
                        rollback_failed_turn(
                            session_manager, session_id, turn_number
                        )
                    session_manager.save_message(
                        session_id, "assistant", content=final_msg,
                        model=model,
                        provider=effective_provider,
                        turn_number=turn_number, step=step,
                        status="error", message="empty_response",
                        usage={
                            "prompt_tokens": int((usage_data or {}).get("prompt_tokens") or 0),
                            "completion_tokens": int((usage_data or {}).get("completion_tokens") or 0),
                            "total_tokens": int((usage_data or {}).get("total_tokens") or 0),
                            "total_time": round(float((usage_data or {}).get("total_time") or 0), 2),
                            "time_to_first_token": (usage_data or {}).get("time_to_first_token"),
                        },
                    )
                    # Same runtime/DB parity as the spend-limit close above:
                    # "error" replaces the streamed partial in the UI.
                    yield f"data: {json.dumps({'type': 'error' if depth == 0 and not is_creator else 'chunk', 'content': final_msg}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    _schedule_latency()
                    if parent_model and model != parent_model and parent_is_local and child_is_local:
                        ctx = get_error_context()
                        await asyncio.to_thread(
                            liberar_modelo, model,
                            ctx.get("session_id") if ctx else None,
                            ctx.get("turn_number") if ctx else None,
                            ctx.get("parent_id") if ctx else None,
                        )
                    return

                cleaned = agent.clean(collected_content)
                persisted_content = cleaned
                final_media_for_turn = [
                    *delegated_media_for_turn,
                    *generated_media_for_turn,
                ]
                if final_media_for_turn:
                    persisted_content += "\n\n" + "\n".join(
                        render_media_block(media_block)
                        for media_block in final_media_for_turn
                    )
                # Cancelled after the last chunk (main chat): the turn
                # leaves no trace — roll back instead of persisting.
                if (
                    not is_creator
                    and stream_cancel_event is not None
                    and stream_cancel_event.is_set()
                ):
                    finalize_cancelled_turn(
                        session_manager, session_id, turn_number,
                        keep=stream_keep_event is not None and stream_keep_event.is_set(),
                    )
                    yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
                session_manager.save_message(
                    session_id, "assistant", content=persisted_content,
                    reasoning=collected_reasoning or None,
                    model=model,
                    provider=effective_provider,
                    turn_number=turn_number, step=step,
                    status="success",
                    message="",
                        usage={
                            "prompt_tokens": int((usage_data or {}).get("prompt_tokens") or 0),
                            "completion_tokens": int((usage_data or {}).get("completion_tokens") or 0),
                            "total_tokens": int((usage_data or {}).get("total_tokens") or 0),
                            "total_time": round(float((usage_data or {}).get("total_time") or 0), 2),
                            "time_to_first_token": (usage_data or {}).get("time_to_first_token"),
                        },
                )

                # Validated done signal (final content, no tool_calls):
                # the step closes only when the decision accepts it
                # (LLM signal alone, or JEV verdict when configured).
                # Otherwise the frontier stays for the next turn. The
                # rows of earlier turns that were left pending were handed
                # to the model in the resume message of this turn, so a
                # validated close finishes them too: the whole session
                # frontier is deleted, not only this turn's.
                # Creators have no frontier: the signal is always accepted.
                if not is_creator and await should_close_step(session_id, turn_number, cleaned, step=step):
                    clear_session(session_id)

                if (
                    title_queue is not None
                    and title_task is None
                    and turn_number == 1
                    and depth == 0
                    and not is_creator
                ):
                    try:
                        title_prompt = agent.prompt(
                            "title",
                            message=_build_title_message(cleaned),
                            titles=titles_formatted,
                        )
                        title_task = asyncio.create_task(_generate_title())
                    except Exception as exc:
                        logger.warning("No se pudo preparar el título tras analizar adjuntos: %s", exc)
                        log_error(str(exc), source="loop.py:run")

                # Emit the session title before [DONE] so the sidebar refreshes
                # with the generated title even if it finished after the loop.
                if title_queue is not None:
                    if title_task is not None and not title_task.done():
                        try:
                            await asyncio.wait_for(title_task, timeout=5)
                        except (asyncio.TimeoutError, asyncio.CancelledError):
                            pass
                    while not title_queue.empty():
                        try:
                            t = title_queue.get_nowait()
                            yield f"data: {json.dumps({'type': 'session_title', 'content': t}, ensure_ascii=False)}\n\n"
                        except asyncio.QueueEmpty:
                            break

                for media_block in final_media_for_turn:
                    media_payload = {
                        key: media_block.get(key)
                        for key in ("b64", "url", "file_name", "mime")
                        if media_block.get(key) is not None
                    }
                    yield (
                        f"data: {json.dumps({'type': media_block['type'], 'content': media_payload}, ensure_ascii=False)}\n\n"
                    )

                # SPEC-3: emit turn-level RAG sources next to the final
                # message (same pattern as generated-media events). The
                # frontend (SPEC-4) maps ASCII [N] citations to this list
                # by source_number.
                if rag_sources_for_turn:
                    try:
                        yield (
                            f"data: {json.dumps({'type': 'sources', 'content': {'sources': rag_sources_for_turn}}, ensure_ascii=False)}\n\n"
                        )
                    except Exception:
                        pass

                # --- 6c-bis. Index the completed turn into long-term memory ---
                # Fire-and-forget: runs in the background, never blocks or
                # breaks the SSE stream (failures are only logged). Scheduled
                # after the title drain so the indexed metadata can include
                # the session title. Only root sessions are indexed —
                # sub-agent child sessions duplicate the parent's content and
                # would pollute the memory index. Creator runs are never
                # indexed either: they are work sessions, not conversations.
                # Cancelled during the title drain (main chat): do not
                # index a turn that is being rolled back.
                if (
                    not is_creator
                    and stream_cancel_event is not None
                    and stream_cancel_event.is_set()
                ):
                    finalize_cancelled_turn(
                        session_manager, session_id, turn_number,
                        keep=stream_keep_event is not None and stream_keep_event.is_set(),
                    )
                    yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
                if depth == 0 and not is_creator:
                    try:
                        from backend.agent.utils.rag_helpers import index_turn_fire_and_forget

                        index_turn_fire_and_forget(
                            session_id=session_id,
                            turn_number=turn_number,
                            user_message=user_message,
                            assistant_message=cleaned or "",
                        )
                    except Exception as exc:
                        logger.warning("Memory indexing could not be scheduled: %s", exc)
                        log_error(str(exc), source="loop.py:run(memory_index)")

                _schedule_latency()
                _t_before_done = _time.time()

                # # logger.info("[DEBUG_TIEMPO_SSE] about to yield [DONE] — iteration=%d, t=%.3f", iteration, _t_before_done)
                yield "data: [DONE]\n\n"
                _t_after_done = _time.time()
                # # logger.info("[DEBUG_TIEMPO_SSE] after yield [DONE] — t=%.3f, diff=%.3f", _t_after_done, _t_after_done - _t_before_done)
                logger.info("Agent loop completed in %d iterations", iteration)
                # Liberate model only if subagent with different LOCAL model from parent
                if parent_model and model != parent_model and parent_is_local and child_is_local:
                    ctx = get_error_context()
                    await asyncio.to_thread(
                        liberar_modelo, model,
                        ctx.get("session_id") if ctx else None,
                        ctx.get("turn_number") if ctx else None,
                        ctx.get("parent_id") if ctx else None,
                    )
                return

            # ---- Max iterations ----
            logger.warning("Agent loop reached max_iterations (%d)", effective_max_iterations)
            if depth > 0:
                # A sub-agent session is never resumed: its task is over.
                clear_session(session_id)
            max_iter_msg = "*El agente alcanzó el límite de iteraciones.*"
            # Persisted like any other closing message so the history shows
            # why the turn ended.
            if not is_creator:
                rollback_failed_turn(
                    session_manager, session_id, turn_number
                )
            session_manager.save_message(
                session_id, "assistant", content=max_iter_msg,
                model=model,
                provider=effective_provider,
                turn_number=turn_number, step=step + 1,
                status="error", message="max_iterations",
            )
            # Same runtime/DB parity as the other failed-turn closes:
            # "error" replaces the streamed partial in the UI (no separator).
            _is_root_turn = depth == 0 and not is_creator
            yield f"data: {json.dumps({'type': 'error' if _is_root_turn else 'chunk', 'content': max_iter_msg if _is_root_turn else '\n\n' + max_iter_msg}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            _schedule_latency()
            if parent_model and model != parent_model and parent_is_local and child_is_local:
                logger.info("Liberando modelo del subagente (%s) por max_iterations", model)
                ctx = get_error_context()
                await asyncio.to_thread(
                    liberar_modelo, model,
                    ctx.get("session_id") if ctx else None,
                    ctx.get("turn_number") if ctx else None,
                    ctx.get("parent_id") if ctx else None,
                )

        except asyncio.CancelledError:
            # User cancellation (main chat): the turn leaves no trace,
            # unless the user chose to keep the partial response.
            if not is_creator and not (stream_keep_event is not None and stream_keep_event.is_set()):
                try:
                    rollback_cancelled_turn(
                        session_manager, session_id, turn_number
                    )
                except Exception:
                    pass
            raise
        except Exception as exc:
            # User cancellation (main chat) wins over the generic error:
            # the turn leaves no trace.
            if (
                not is_creator
                and stream_cancel_event is not None
                and stream_cancel_event.is_set()
                and not (stream_keep_event is not None and stream_keep_event.is_set())
            ):
                try:
                    rollback_cancelled_turn(
                        session_manager, session_id, turn_number
                    )
                except Exception:
                    pass
                try:
                    yield f"data: {json.dumps({'type': 'cancelled', 'content': {}}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                except Exception:
                    pass
                return
            try:
                logger.exception("Unhandled error in agent loop: %s", exc)
                log_error(f"{type(exc).__name__}: {exc}", source="loop.py:run(unhandled)")
            except Exception:
                pass
            _friendly_error = 'En este momento no se puede ejecutar la solicitud. Por favor, intentá más tarde.'
            try:
                if not is_creator:
                    rollback_failed_turn(
                        session_manager, session_id, turn_number
                    )
                session_manager.save_message(
                    session_id, "assistant", content=_friendly_error,
                    model=locals().get("model"),
                    provider=locals().get("effective_provider"),
                    turn_number=turn_number,
                    step=int(locals().get("step") or 0),
                    status="error", message=str(exc)[:500],
                )
            except Exception:
                pass
            try:
                yield f"data: {json.dumps({'type': 'error', 'content': _friendly_error}, ensure_ascii=False)}\n\n"
            except Exception:
                pass
            try:
                yield "data: [DONE]\n\n"
            except Exception:
                pass
            return

        finally:
            # Ensure the background title task completes (or is cancelled) so
            # it doesn't linger after the loop ends.
            if title_task is not None and not title_task.done():
                if (
                    not is_creator
                    and stream_cancel_event is not None
                    and stream_cancel_event.is_set()
                    and not (stream_keep_event is not None and stream_keep_event.is_set())
                ):
                    # Cancelled turn: do not let the title task persist
                    # rows for the deleted turn.
                    title_task.cancel()
                    try:
                        await asyncio.gather(title_task, return_exceptions=True)
                    except asyncio.CancelledError:
                        pass
                    # The title task may have persisted before noticing
                    # the cancellation: roll the turn back again so
                    # nothing of it survives.
                    try:
                        rollback_cancelled_turn(session_manager, session_id, turn_number)
                    except Exception:
                        pass
                else:
                    try:
                        await asyncio.wait_for(title_task, timeout=5)
                    except (asyncio.TimeoutError, asyncio.CancelledError):
                        pass
            _t_finally = _time.time()

            # # logger.info("[DEBUG_TIEMPO_SSE] run() finally — t=%.3f", _t_finally)
            # Cleanup TEMP_ files created during this loop
            _temp_files = getattr(agent.tools, "_temp_files", None)
            if _temp_files:
                for fp in list(_temp_files):
                    try:
                        if os.path.exists(fp):
                            os.remove(fp)
                            logger.info("Cleaned up temp file: %s", fp)
                    except Exception as exc:
                        logger.warning("Failed to clean up temp file %s: %s", fp, exc)
                agent.tools._temp_files = set()

            # A finished top-level run leaves no cancel event behind: tools
            # called outside a chat (workflow nodes, creators) must not see it.
            if depth == 0:
                agent.tools._stream_cancel_event = None

            # Cleanup agent's temp markdown file ({agent_name}_temp.md in config dir)
            if agent_name is not None:
                try:
                    from backend.agent.utils.config_dir import get_config_dir
                    temp_md = get_config_dir() / f"{agent_name}_temp.md"
                    
                    if temp_md.exists():
                        temp_md.unlink()
                        logger.info("Cleaned up agent temp markdown: %s", temp_md)
                except Exception as exc:
                    logger.warning("Failed to clean up agent temp markdown for %s: %s", agent_name, exc)

            # Ensure error context is always reset, even on cancellation/exception
            # Guard against ContextVar leak when generator cancelled in different context
            try:
                reset_error_context(error_ctx_token)
                # # logger.info("[DEBUG_TIEMPO_SSE] run() finally — reset_error_context OK, t=%.3f", _time.time())
            except (ValueError, RuntimeError) as _exc:
                # logger.info("[DEBUG_TIEMPO_SSE] run() finally — reset_error_context FAILED: %s, t=%.3f", _exc, _time.time())
                pass


if __name__ == "__main__":
    async def _main() -> None:
        """Run the loop once from the command line, for manual testing."""
        from backend.instances import agent, session_manager

        session_id = sys.argv[1] if len(sys.argv) > 1 else "test-session"
        message = sys.argv[2] if len(sys.argv) > 2 else "Hola, ¿qué podés hacer?"

        loop = AgentLoop(
            agent=agent,
            session_manager=session_manager,
        )
        async for event in loop.run(session_id=session_id, user_message=message):
            print(event, flush=True)

    asyncio.run(_main())
