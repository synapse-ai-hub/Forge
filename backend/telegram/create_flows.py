"""Skill, tool and RAG creation modes driven from Telegram (remote control)."""

from __future__ import annotations

import json
import logging
import uuid

from backend.event_bus import event_bus
from backend.telegram.commands.selection import numbered, pick

logger = logging.getLogger(__name__)

class CreateFlowsMixin:
    """Per-chat creation modes: intent detection, iteration against the create endpoints and RAG upload."""

    def _detect_intent(self, text: str) -> str | None:
        """Detect whether a message asks to create a skill, tool, agent, MCP or RAG.

        Args:
            text: The incoming message text.

        Returns:
            ``"skill"``, ``"tool"``, ``"agent"``, ``"mcp"``, ``"rag"`` or
            ``None`` if no creation intent is found.
        """
        t = text.strip().lower()
        if "crear skill" in t or "crear una skill" in t or "crear la skill" in t:
            return "skill"
        if (
            "crear tool" in t
            or "crear una tool" in t
            or "crear la tool" in t
            or "crear una herramienta" in t
            or "crear herramienta" in t
        ):
            return "tool"
        if (
            "crear agent" in t
            or "crear un agent" in t
            or "crear el agent" in t
            or "crear agente" in t
            or "crear un agente" in t
            or "crear el agente" in t
        ):
            return "agent"
        if "crear mcp" in t or "crear servidor mcp" in t or "crear un mcp" in t:
            return "mcp"
        if (
            "crear rag" in t
            or "crear un rag" in t
            or "crear colección" in t
            or "crear coleccion" in t
            or "crear una colección" in t
            or "crear una coleccion" in t
        ):
            return "rag"
        return None

    def _extract_skill_descripcion(self, text: str) -> str | None:
        """Extract the skill description that follows 'crear skill'.

        Args:
            text: The full message text.

        Returns:
            The description, or ``None`` if nothing follows the trigger.
        """
        t = text.strip()
        lower = t.lower()
        for marker in ("crear skill", "crear una skill", "crear la skill"):
            idx = lower.find(marker)
            if idx != -1:
                desc = t[idx + len(marker):].strip()
                return desc or None
        return None

    def _extract_tool_descripcion(self, text: str) -> str | None:
        """Extract the tool description that follows 'crear tool/herramienta'.

        Args:
            text: The full message text.

        Returns:
            The description, or ``None`` if nothing follows the trigger.
        """
        t = text.strip()
        lower = t.lower()
        markers = (
            "crear una herramienta",
            "crear herramienta",
            "crear una tool",
            "crear la tool",
            "crear tool",
        )
        for marker in markers:
            idx = lower.find(marker)
            if idx != -1:
                desc = t[idx + len(marker):].strip()
                return desc or None
        return None

    def _extract_agent_descripcion(self, text: str) -> str | None:
        """Extract the agent description that follows 'crear agent/agente'.

        Args:
            text: The full message text.

        Returns:
            The description, or ``None`` if nothing follows the trigger.
        """
        t = text.strip()
        lower = t.lower()
        markers = (
            "crear un agente",
            "crear el agente",
            "crear agente",
            "crear un agent",
            "crear el agent",
            "crear agent",
        )
        for marker in markers:
            idx = lower.find(marker)
            if idx != -1:
                desc = t[idx + len(marker):].strip()
                return desc or None
        return None

    async def _enter_mode(self, chat_id: int, intent: str, text: str) -> None:
        """Enter a skill, tool, agent, MCP or RAG creation mode for a chat.

        Saves the current session so it can be restored when the mode ends.

        Args:
            chat_id: The Telegram chat id.
            intent: ``"skill"``, ``"tool"``, ``"agent"``, ``"mcp"`` or ``"rag"``.
            text: The triggering message text.
        """
        self._prev_session[chat_id] = self._active_session(chat_id)
        if intent == "skill":
            descripcion = self._extract_skill_descripcion(text)
            self._mode[chat_id] = "skill"
            self._mode_data[chat_id] = {
                "descripcion": descripcion,
                "name": None,
                "mensajes": [],
            }
            await self._emit_create_window(chat_id, intent, "open")
            if not descripcion:
                await self.send_message(
                    chat_id, "¿Qué skill querés crear? Describí la tarea (o 'c' para cancelar)."
                )
                return
            await self._run_skill_iteration(chat_id)
        elif intent == "tool":
            descripcion = self._extract_tool_descripcion(text)
            self._mode[chat_id] = "tool"
            self._mode_data[chat_id] = {
                "descripcion": descripcion,
                "name": None,
                "mensajes": [],
            }
            await self._emit_create_window(chat_id, intent, "open")
            if not descripcion:
                await self.send_message(
                    chat_id, "¿Qué tool querés crear? Describí la tarea (o 'c' para cancelar)."
                )
                return
            await self._run_tool_iteration(chat_id)
        elif intent == "agent":
            descripcion = self._extract_agent_descripcion(text)
            self._mode[chat_id] = "agent"
            self._mode_data[chat_id] = {
                "descripcion": descripcion,
                "name": None,
                "creator_id": uuid.uuid4().hex,
                "mensajes": [],
            }
            await self._emit_create_window(chat_id, intent, "open")
            if not descripcion:
                await self.send_message(
                    chat_id, "¿Qué agente querés crear? Describí la tarea (o 'c' para cancelar)."
                )
                return
            await self._run_agent_iteration(chat_id)
        elif intent == "mcp":
            self._mode[chat_id] = "mcp"
            self._mode_data[chat_id] = {"label": None, "command": None}
            await self._emit_create_window(chat_id, intent, "open")
            await self.send_message(
                chat_id, "¿Etiqueta del servidor MCP? (o 'c' para cancelar)"
            )
        elif intent == "rag":
            self._mode[chat_id] = "rag"
            self._mode_data[chat_id] = {"collection": None}
            await self._emit_create_window(chat_id, intent, "open")
            await self.send_message(
                chat_id, "¿Nombre de la colección? (o 'c' para cancelar)"
            )

    async def _handle_mode_message(self, chat_id: int, text: str) -> None:
        """Route a message while a skill/tool/agent/MCP/RAG mode is active.

        Args:
            chat_id: The Telegram chat id.
            text: The message text.
        """
        mode = self._mode.get(chat_id)
        data = self._mode_data.get(chat_id, {})
        if mode == "skill":
            if not data.get("descripcion"):
                data["descripcion"] = text.strip()
                await self._run_skill_iteration(chat_id)
                return
            data["mensajes"] = data.get("mensajes", []) + [
                {"role": "user", "content": text}
            ]
            await self._run_skill_iteration(chat_id)
        elif mode == "tool":
            if not data.get("descripcion"):
                data["descripcion"] = text.strip()
                await self._run_tool_iteration(chat_id)
                return
            data["mensajes"] = data.get("mensajes", []) + [
                {"role": "user", "content": text}
            ]
            await self._run_tool_iteration(chat_id)
        elif mode == "agent":
            if not data.get("descripcion"):
                data["descripcion"] = text.strip()
                await self._run_agent_iteration(chat_id)
                return
            data["mensajes"] = data.get("mensajes", []) + [
                {"role": "user", "content": text}
            ]
            await self._run_agent_iteration(chat_id)
        elif mode == "mcp":
            await self._handle_mcp_message(chat_id, text.strip())
        elif mode == "rag":
            if data.get("awaiting_finish"):
                await self._handle_rag_finish(chat_id, text.strip())
            elif not data.get("collection"):
                await self._create_rag_collection(chat_id, text.strip())
            else:
                await self._handle_rag_url(chat_id, text.strip())

    async def _run_skill_iteration(self, chat_id: int) -> None:
        """Run one skill-creation iteration against the /api/create/skill route.

        Streams the SSE response and either asks the next question (staying in
        the mode) or finishes the skill (exiting the mode).

        Args:
            chat_id: The Telegram chat id.
        """
        data = self._mode_data.get(chat_id, {})
        descripcion = data.get("descripcion")
        if not descripcion:
            return
        mensajes = data.get("mensajes", [])
        try:
            import json as _json

            from backend.routes.create.skill import post_create_skill_stream

            resp = await post_create_skill_stream(
                descripcion=descripcion,
                name=data.get("name"),
                mensajes=_json.dumps(mensajes),
                model=None,
                provider=None,
                iterate=False,
                files=None,
            )
            accumulated = ""
            async for raw in resp.body_iterator:
                for event in self._parse_sse(raw):
                    etype = event.get("type")
                    if etype == "chunk":
                        accumulated += event.get("content", "")
                    elif etype == "skill_action":
                        action = (event.get("content") or {}).get("action")
                        if action == "question":
                            question = (event.get("content") or {}).get("question", "")
                            if accumulated.strip():
                                mensajes.append(
                                    {"role": "assistant", "content": accumulated}
                                )
                            data["mensajes"] = mensajes
                            await self.send_message(
                                chat_id, question or accumulated or "Continuá."
                            )
                            return
                    elif etype == "skill_result":
                        content = event.get("content") or {}
                        if content.get("status") == "success":
                            await self._emit_created(chat_id, "skill")
                            await self.send_message(
                                chat_id,
                                content.get("message", "Skill creada exitosamente."),
                            )
                        else:
                            await self.send_message(
                                chat_id,
                                "Error: "
                                + (content.get("message") or "Error desconocido"),
                            )
                        await self._exit_mode(chat_id)
                        return
                    elif etype == "error":
                        await self.send_message(
                            chat_id, event.get("content") or "Error al crear la skill."
                        )
                        await self._exit_mode(chat_id)
                        return
        except Exception as exc:
            logger.warning("Error en skill iteration: %s", exc)
            await self.send_message(chat_id, "Error al comunicarse con el backend.")
            await self._exit_mode(chat_id)

    async def _run_tool_iteration(self, chat_id: int) -> None:
        """Run one tool-creation iteration against the /api/create/tool route.

        Streams the SSE response and either asks the next question (staying in
        the mode) or finishes the tool (exiting the mode).

        Args:
            chat_id: The Telegram chat id.
        """
        data = self._mode_data.get(chat_id, {})
        descripcion = data.get("descripcion")
        if not descripcion:
            return
        mensajes = data.get("mensajes", [])
        try:
            from backend.routes.create import CreateToolRequest, post_create_tool_stream

            resp = await post_create_tool_stream(
                CreateToolRequest(
                    descripcion=descripcion,
                    name=data.get("name"),
                    mensajes=mensajes,
                )
            )
            accumulated = ""
            async for raw in resp.body_iterator:
                for event in self._parse_sse(raw):
                    etype = event.get("type")
                    if etype == "chunk":
                        accumulated += event.get("content", "")
                    elif etype == "tool_action":
                        action = (event.get("content") or {}).get("action")
                        if action == "question":
                            question = (event.get("content") or {}).get("question", "")
                            if accumulated.strip():
                                mensajes.append(
                                    {"role": "assistant", "content": accumulated}
                                )
                            data["mensajes"] = mensajes
                            await self.send_message(
                                chat_id, question or accumulated or "Continuá."
                            )
                            return
                        if action == "creating":
                            await self.send_message(
                                chat_id, "Creando tool..."
                            )
                    elif etype == "tool_result_final":
                        content = event.get("content") or {}
                        if isinstance(content, dict):
                            msg = content.get("message", "")
                            status = content.get("status", "success")
                        else:
                            msg = str(content)
                            status = "success"
                        if status == "success":
                            await self._emit_created(chat_id, "tool")
                            await self.send_message(chat_id, msg or "Tool creada.")
                        else:
                            await self.send_message(
                                chat_id,
                                "Error: " + (msg or "Error desconocido"),
                            )
                        await self._exit_mode(chat_id)
                        return
                    elif etype == "error":
                        await self.send_message(
                            chat_id, event.get("content") or "Error al crear la tool."
                        )
                        await self._exit_mode(chat_id)
                        return
        except Exception as exc:
            logger.warning("Error en tool iteration: %s", exc)
            await self.send_message(chat_id, "Error al comunicarse con el backend.")
            await self._exit_mode(chat_id)

    async def _run_agent_iteration(self, chat_id: int) -> None:
        """Run one agent-creation iteration against the /api/create/agent route.

        Streams the SSE response and either asks the next question (staying in
        the mode) or finishes the agent (exiting the mode).

        Args:
            chat_id: The Telegram chat id.
        """
        data = self._mode_data.get(chat_id, {})
        descripcion = data.get("descripcion")
        if not descripcion:
            return
        mensajes = data.get("mensajes", [])
        try:
            from backend.routes.create.agent import post_create_agent_stream

            resp = await post_create_agent_stream(
                descripcion=descripcion,
                name=data.get("name"),
                creator_id=data.get("creator_id"),
                model=None,
                provider=None,
                files=None,
            )
            if hasattr(resp, "body_iterator"):
                body_iter = resp.body_iterator
            else:
                import json as _json

                payload = _json.loads(resp.body.decode("utf-8")) if hasattr(resp, "body") else {}
                await self.send_message(chat_id, payload.get("message") or "Error al crear el agente.")
                await self._exit_mode(chat_id)
                return
            accumulated = ""
            async for raw in body_iter:
                for event in self._parse_sse(raw):
                    etype = event.get("type")
                    if etype == "chunk":
                        accumulated += event.get("content", "")
                    elif etype == "agent_action":
                        action = (event.get("content") or {}).get("action")
                        if action == "question":
                            question = (event.get("content") or {}).get("question", "")
                            if accumulated.strip():
                                mensajes.append(
                                    {"role": "assistant", "content": accumulated}
                                )
                            data["mensajes"] = mensajes
                            await self.send_message(
                                chat_id, question or accumulated or "Continuá."
                            )
                            return
                        if action == "creating":
                            await self.send_message(
                                chat_id, "Creando agente..."
                            )
                    elif etype == "agent_result_final":
                        content = event.get("content") or {}
                        if isinstance(content, dict):
                            msg = content.get("message", "")
                            status = content.get("status", "success")
                        else:
                            msg = str(content)
                            status = "success"
                        if status == "success":
                            await self._emit_created(chat_id, "agent")
                            await self.send_message(chat_id, msg or "Agente creado.")
                        else:
                            await self.send_message(
                                chat_id,
                                "Error: " + (msg or "Error desconocido"),
                            )
                        await self._exit_mode(chat_id)
                        return
                    elif etype == "error":
                        await self.send_message(
                            chat_id, event.get("content") or "Error al crear el agente."
                        )
                        await self._exit_mode(chat_id)
                        return
        except Exception as exc:
            logger.warning("Error en agent iteration: %s", exc)
            await self.send_message(chat_id, "Error al comunicarse con el backend.")
            await self._exit_mode(chat_id)

    async def _handle_mcp_message(self, chat_id: int, text: str) -> None:
        """Advance the MCP creation Q&A: label, command, then args.

        Args:
            chat_id: The Telegram chat id.
            text: The message text.
        """
        data = self._mode_data.get(chat_id, {})
        if not data.get("label"):
            data["label"] = text
            await self.send_message(chat_id, "¿Comando para lanzar el servidor? (o 'c' para cancelar)")
            return
        if not data.get("command"):
            data["command"] = text
            await self.send_message(chat_id, "¿Argumentos separados por espacio? (o 'no', o 'c' para cancelar)")
            return
        args = [] if text.strip().lower() == "no" else text.split()
        try:
            from backend.agent.utils.config_dir import load_mcp_servers, save_mcp_servers

            servers = load_mcp_servers()
            servers.append({"label": data["label"], "command": data["command"], "args": args, "enabled": True})
            ok = save_mcp_servers(servers)
        except Exception as exc:
            logger.warning("Error guardando MCP: %s", exc)
            await self.send_message(chat_id, "Error al guardar el servidor MCP.")
            await self._exit_mode(chat_id)
            return
        if ok:
            await self._emit_created(chat_id, "mcp")
            await self.send_message(chat_id, f"Servidor MCP '{data['label']}' creado.")
        else:
            await self.send_message(chat_id, "No se pudo guardar el servidor MCP.")
        await self._exit_mode(chat_id)

    async def _exit_mode(self, chat_id: int, message: str | None = None) -> None:
        """Exit a skill/RAG mode and restore the previous session.

        For skill/tool creation with a conversation, it first asks the user
        (via Telegram) whether they want to download the conversation before
        closing the window. The window is only closed once the user answers.

        Args:
            chat_id: The Telegram chat id.
            message: Optional message to send after exiting.
        """
        kind = self._mode.get(chat_id)
        data = self._mode_data.get(chat_id, {})
        mensajes = data.get("mensajes", [])
        self._mode.pop(chat_id, None)
        self._mode_data.pop(chat_id, None)
        prev = self._prev_session.pop(chat_id, None)
        if prev:
            try:
                self.session_manager.set_config("active_session", prev)
            except Exception as exc:
                logger.warning("No se pudo restaurar la sesión: %s", exc)
        # For skill/tool creation with a conversation, ask before closing.
        if kind in ("skill", "tool") and mensajes:
            if message:
                await self.send_message(chat_id, message)
            self._pending_download[chat_id] = {
                "kind": kind,
                "mensajes": mensajes,
                "title": (
                    "Conversación - Creador de Skills"
                    if kind == "skill"
                    else "Conversación - Creador de Tools"
                ),
            }
            self._awaiting[chat_id] = "descargar"
            await self.send_message(
                chat_id, numbered("¿Querés descargar la conversación?", ["Sí", "No"])
            )
            return
        if kind:
            await self._emit_create_window(chat_id, kind, "close")
        if message:
            await self.send_message(chat_id, message)

    async def _close_create_window(self, chat_id: int, kind: str) -> None:
        """Close the create window for a chat (used after the download flow).

        Args:
            chat_id: Telegram chat id.
            kind: Kind of creator that was open (skill, rag, tool, ...).
        """
        if kind:
            await self._emit_create_window(chat_id, kind, "close")

    async def _emit_created(self, chat_id: int, kind: str) -> None:
        """Emit a refresh event after a skill/tool/agent/MCP creation.

        The frontend listens and reloads its lists without manual refresh.

        Args:
            chat_id: The Telegram chat id.
            kind: ``"skill"``, ``"tool"``, ``"agent"`` or ``"mcp"``.
        """
        try:
            await event_bus.emit({
                "type": "telegram_command",
                "command": "crear",
                "kind": kind,
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)

    async def _emit_create_window(self, chat_id: int, kind: str, action: str) -> None:
        """Emit an event to the frontend to open/close the create window.

        Telegram acts as a remote control ("or"): the same window the user
        would open in the web UI is opened/closed in the frontend.

        Args:
            chat_id: The Telegram chat id.
            kind: ``"skill"``, ``"tool"``, ``"agent"``, ``"mcp"`` or ``"rag"``.
            action: ``"open"`` or ``"close"``.
        """
        try:
            await event_bus.emit({
                "type": "telegram_create",
                "kind": kind,
                "action": action,
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_create: %s", exc)

    @staticmethod
    def _parse_sse(raw: bytes) -> list[dict]:
        """Parse SSE ``data:`` lines from a raw chunk into event dicts.

        Args:
            raw: Raw bytes from the streaming response.

        Returns:
            A list of parsed event dicts.
        """
        events: list[dict] = []
        text = raw.decode("utf-8", errors="ignore")
        for line in text.splitlines():
            if not line.startswith("data: "):
                continue
            payload = line[6:]
            if payload == "[DONE]":
                continue
            try:
                events.append(json.loads(payload))
            except Exception:
                continue
        return events

    async def _cmd_crear(self, chat_id: int, arg: str) -> None:
        """Handle ``/crear``.

        With an argument (``/crear skill <desc>``, ``/crear tool <desc>``,
        ``/crear agent <desc>``, ``/crear mcp`` or ``/crear rag``) it enters
        the mode directly. Without arguments it asks what to create and
        routes the reply (or /cancelar).

        Args:
            chat_id: The Telegram chat id.
            arg: The argument after ``/crear``.
        """
        raw = arg.strip()
        resolved = pick(raw, ["skill", "tool", "agente", "mcp", "rag"])
        if resolved is not None:
            arg = resolved
        sub = arg.strip().lower()
        if sub.startswith("skill"):
            desc = arg.strip()[5:].strip()
            await self._enter_mode(chat_id, "skill", f"crear skill {desc}")
        elif sub.startswith("tool") or sub.startswith("herramienta"):
            desc_marker = arg.strip()
            lower_marker = arg.strip().lower()
            for marker in ("tool", "herramienta"):
                idx = lower_marker.find(marker)
                if idx != -1:
                    desc_marker = arg.strip()[idx + len(marker):].strip()
                    break
            await self._enter_mode(chat_id, "tool", f"crear tool {desc_marker}")
        elif sub.startswith("agent") or sub.startswith("agente"):
            desc = ""
            for marker in ("agente", "agent"):
                idx = sub.find(marker)
                if idx != -1:
                    desc = arg.strip()[idx + len(marker):].strip()
                    break
            await self._enter_mode(chat_id, "agent", f"crear agente {desc}")
        elif sub.startswith("mcp"):
            await self._enter_mode(chat_id, "mcp", "crear mcp")
        elif sub.startswith("rag") or sub.startswith("coleccion") or sub.startswith("colección"):
            await self._enter_mode(chat_id, "rag", "crear rag")
        else:
            self._awaiting[chat_id] = "crear"
            await self.send_message(
                chat_id, numbered("¿Qué querés crear?", ["skill", "tool", "agente", "mcp", "rag"])
            )
