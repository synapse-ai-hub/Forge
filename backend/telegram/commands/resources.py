"""Session resources command: view and set skills/tools/agents/RAG of the turn."""

from __future__ import annotations

import logging

from backend.agent.session_config import SessionChatConfig
from backend.event_bus import event_bus
from backend.telegram.commands.selection import numbered, pick

logger = logging.getLogger(__name__)

_RESOURCE_FIELDS = ("agentes", "tools", "skills", "rag")


def _route_payload(resp: object) -> dict:
    """Decode the ``update_session_config`` route result as a dict.

    Args:
        resp: The route return (dict on success, JSONResponse on error).

    Returns:
        The decoded payload, or an empty dict when undecodable.
    """
    import json

    if isinstance(resp, dict):
        return resp
    try:
        body = resp.body.decode("utf-8") if hasattr(resp, "body") else ""
        data = json.loads(body) if body else {}
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Error decoding route payload: %s", exc)
        return {}


class ResourceCommandsMixin:
    """``/recursos``."""

    def _available_resources(self) -> dict[str, list[str]]:
        """List the selectable names for each resource field.

        Returns:
            Mapping of field to available names.
        """
        available: dict[str, list[str]] = {f: [] for f in _RESOURCE_FIELDS}
        try:
            from backend.agent.utils.agent_helpers import (
                get_agents_list,
                get_skills_list,
                get_tools_list,
            )

            available["skills"] = [str(s.get("name")) for s in (get_skills_list() or []) if s.get("name")]
            available["tools"] = [
                str(t.get("name"))
                for t in (get_tools_list() or [])
                if t.get("name") and str(t.get("name")) not in ("rag", "task")
            ]
            available["agentes"] = [str(a.get("name")) for a in (get_agents_list() or []) if a.get("name")]
        except Exception as exc:
            logger.warning("No se pudieron listar recursos: %s", exc)
        try:
            from backend.agent.utils.rag_helpers import list_collections

            available["rag"] = [str(c) for c in (list_collections() or [])]
        except Exception as exc:
            logger.warning("No se pudieron listar colecciones RAG: %s", exc)
        return available

    def _current_resources(self, chat_id: int) -> tuple[str, dict[str, list[str]]] | None:
        """Read the effective resources of the active session.

        Args:
            chat_id: Telegram chat id.

        Returns:
            The scope label and the resources dict, or None without session.
        """
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        if not sid:
            return None
        cfg = read_chat_config(sid, None)
        if cfg.target.type == "agent" and cfg.target.name:
            scope = f"agente {cfg.target.name}"
            res = cfg.agent_resources.get(cfg.target.name)
            current = res.model_dump(mode="json") if res is not None else {f: [] for f in _RESOURCE_FIELDS}
        else:
            scope = "router"
            current = cfg.resources.model_dump(mode="json")
        return scope, {f: list(current.get(f) or []) for f in _RESOURCE_FIELDS}

    def _pending_resources(self, chat_id: int) -> tuple[str, dict[str, list[str]]]:
        """Read the effective resources of the pending config (no session).

        Same scope rule as the UI resources panel: ``resources`` when the
        pending target is the router, ``agent_resources[name]`` when it is
        an agent.

        Args:
            chat_id: Telegram chat id.

        Returns:
            The scope label and the resources dict.
        """
        cfg = self._pending_config(chat_id)
        if cfg.target.type == "agent" and cfg.target.name:
            scope = f"agente {cfg.target.name}"
            res = cfg.agent_resources.get(cfg.target.name)
            current = res.model_dump(mode="json") if res is not None else {f: [] for f in _RESOURCE_FIELDS}
        else:
            scope = "router"
            current = cfg.resources.model_dump(mode="json")
        return scope, {f: list(current.get(f) or []) for f in _RESOURCE_FIELDS}

    def _effective_resources(self, chat_id: int) -> tuple[str, dict[str, list[str]]] | None:
        """Read the session resources, or the pending ones without session.

        Args:
            chat_id: Telegram chat id.

        Returns:
            The scope label and the resources dict, or None when the
            session read fails.
        """
        try:
            pair = self._current_resources(chat_id)
        except Exception as exc:
            logger.warning("No se pudo leer recursos: %s", exc)
            return None
        if pair is not None:
            return pair
        try:
            return self._pending_resources(chat_id)
        except Exception as exc:
            logger.warning("No se pudo leer el pendiente: %s", exc)
            return None

    async def _cmd_recursos(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/recursos``: show and edit the turn resources.

        Same storage as the UI resources panel: ``resources`` when the
        target is the router, ``agent_resources[name]`` when the target is
        an agent. Persisted with the same call the web UI makes
        (``PUT /api/sessions/{id}/config``); without a session the change
        is stored as pending and applied when the first message creates it.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"<campo>=<n1,n2>"`` or ``"limpiar"``; when None
                the bot asks for the field first.
        """
        pair = self._effective_resources(chat_id)
        if pair is None:
            await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
            return
        scope, current = pair
        has_session = self._active_session(chat_id) is not None

        if not arg:
            self._awaiting[chat_id] = "recursos_campo"
            lines = [f"Recursos actuales ({scope}):"]
            for f in _RESOURCE_FIELDS:
                vals = current.get(f) or []
                lines.append(f"- {f}: {', '.join(vals) if vals else '—'}")
            lines.append(numbered("¿Qué campo cambiás?", [*_RESOURCE_FIELDS, "limpiar"]))
            if not has_session:
                lines.append("Sin sesión activa: se guarda y se aplica al crear la sesión con el primer mensaje.")
            await self.send_message(chat_id, "\n".join(lines))
            return
        await self._apply_recursos(chat_id, arg)

    def _recursos_campo_question(self, scope: str, current: dict[str, list[str]]) -> str:
        """Build the field question with numbered options.

        Args:
            scope: Scope label (router or agent name).
            current: Current resources per field.

        Returns:
            The question message with numbered options.
        """
        lines = [f"Recursos actuales ({scope}):"]
        for f in _RESOURCE_FIELDS:
            vals = current.get(f) or []
            lines.append(f"- {f}: {', '.join(vals) if vals else '—'}")
        lines.append(numbered("¿Qué campo cambiás?", [*_RESOURCE_FIELDS, "limpiar"]))
        return "\n".join(lines)

    def _recursos_valor_question(
        self, field: str, available: list[str], current: list[str] | None = None
    ) -> str:
        """Build the value question with the removal hint.

        Mirrors the UI ``ResourceCards`` picker: the dropdown adds and the
        chip ``X`` removes. In Telegram the same item toggles: choosing one
        that is already selected removes it.

        Args:
            field: Resource field being edited.
            available: Selectable names of the field.
            current: Current selection of the field (shown as chips).

        Returns:
            The question message with numbered options.
        """
        picked = list(current or [])
        lines = [f"Actual en {field}: {', '.join(picked) if picked else '—'}"]
        marked = [f"{name} (actual)" if name in picked else name for name in available[:60]]
        lines.append(numbered("¿Qué usás? (separados por coma)", marked))
        if len(available) > 60:
            lines.append(f"... y {len(available) - 60} más")
        lines.append("Si elegís uno que ya está, se saca (como la X de la UI).")
        lines.append("Para sacar uno puntual respondé -<nombre o número> (ej: -1).")
        lines.append("Respondé 0 o 'vaciar' para dejar el campo vacío.")
        return "\n".join(lines)

    async def _process_recursos_campo(self, chat_id: int, text: str) -> None:
        """Process the field answer of the ``/recursos`` question flow.

        Args:
            chat_id: Telegram chat id.
            text: Field number, name or ``"limpiar"``.
        """
        field = pick(text.strip(), [*_RESOURCE_FIELDS, "limpiar"])
        if field is None:
            current_pair = self._effective_resources(chat_id)
            if current_pair is None:
                await self.send_message(chat_id, "No se pudo leer la configuración.")
                return
            scope, current = current_pair
            self._awaiting[chat_id] = "recursos_campo"
            await self.send_message(
                chat_id,
                f"Campo inválido.\n{self._recursos_campo_question(scope, current)}",
            )
            return
        if field == "limpiar":
            await self._apply_recursos(chat_id, "limpiar")
            return
        available = self._available_resources().get(field, [])
        pair = self._effective_resources(chat_id)
        current_vals = (pair[1].get(field) or []) if pair is not None else []
        self._mode_data[chat_id] = {"recursos_field": field}
        self._awaiting[chat_id] = "recursos_valor"
        await self.send_message(chat_id, self._recursos_valor_question(field, available, current_vals))

    async def _process_recursos_valor(self, chat_id: int, text: str) -> None:
        """Process the value answer of the ``/recursos`` question flow.

        Mirrors the UI ``ResourceCards`` picker: plain tokens toggle (a name
        that is already selected is removed, like the chip ``X``; a new one
        is added keeping the rest), and a token starting with ``-`` always
        removes.

        Args:
            chat_id: Telegram chat id.
            text: Comma-separated resource numbers or names.
        """
        pending = self._mode_data.pop(chat_id, {}) if isinstance(self._mode_data.get(chat_id), dict) else {}
        field = pending.get("recursos_field")
        if field not in _RESOURCE_FIELDS:
            await self.send_message(chat_id, "Flujo inválido, empezá de nuevo con /recursos.")
            return
        if self._is_manual_rag(field, [t for t in text.split(",")]):
            self._mode_data[chat_id] = {"recursos_field": field}
            self._awaiting[chat_id] = "recursos_valor"
            await self.send_message(
                chat_id,
                "La tool `rag` no se elige a mano: se activa sola al elegir "
                "una colección (campo `rag`) y se saca sola al vaciarlo.",
            )
            return
        stripped = text.strip()
        if stripped.lower() in ("limpiar", "limpiar todo", "todo"):
            await self._apply_recursos(chat_id, "limpiar")
            return
        if stripped in ("0",) or stripped.lower() in ("vaciar", "vacio", "vacío", "ninguno", "nada", "-"):
            await self._apply_recursos(chat_id, f"{field}=")
            return
        available = self._available_resources().get(field, [])
        pair = self._effective_resources(chat_id)
        current_vals = list((pair[1].get(field) or []) if pair is not None else [])
        wanted_toggle: list[str] = []
        wanted_remove: list[str] = []
        unknown: list[str] = []
        for raw_token in (t.strip() for t in text.split(",") if t.strip()):
            token = raw_token
            if "=" in token:
                _, _, after = token.partition("=")
                token = after.strip() or token.strip()
            if not token:
                continue
            if token in ("0",) or token.lower() in ("vaciar", "vacio", "vacío", "ninguno", "nada", "-"):
                await self._apply_recursos(chat_id, f"{field}=")
                return
            removing = token.startswith("-") and len(token) > 1
            match = self._resolve_resource_name(token[1:] if removing else token, available)
            if match is None:
                unknown.append(raw_token)
            elif removing:
                if match not in wanted_remove:
                    wanted_remove.append(match)
            elif match not in wanted_toggle:
                wanted_toggle.append(match)
        if unknown:
            self._mode_data[chat_id] = {"recursos_field": field}
            self._awaiting[chat_id] = "recursos_valor"
            await self.send_message(
                chat_id,
                f"No existen en {field}: {', '.join(unknown)}.\n"
                + self._recursos_valor_question(field, available, current_vals),
            )
            return
        final = [x for x in current_vals if x not in wanted_remove]
        for name in wanted_toggle:
            if name in final:
                final = [x for x in final if x != name]
            else:
                final.append(name)
        for name in wanted_remove:
            final = [x for x in final if x != name]
        if field == "tools":
            # The `rag` tool follows the collections and the `task` tool
            # follows the subagents (they may be in the current values):
            # drop them here so the direct path does not mistake them for
            # a hand pick; `_mutate` re-adds them.
            final = [x for x in final if x not in ("rag", "task")]
        await self._apply_recursos(chat_id, f"{field}={','.join(final)}")

    def _resolve_resource_name(self, name: str, available: list[str]) -> str | None:
        """Resolve one resource name with the shared validation.

        Same resolution used by the question flow and the direct
        ``"<campo>=<n1,n2>"`` path (number, exact or case-insensitive
        match via ``pick``).

        Args:
            name: Raw user token (number or name).
            available: Selectable names of the field.

        Returns:
            The canonical option, or None when nothing matches.
        """
        try:
            return pick(name.strip(), available)
        except Exception:
            return None

    def _parse_recursos_fields(
        self, raw: str, current: dict[str, list[str]]
    ) -> tuple[dict[str, list[str]] | None, str | None]:
        """Parse a resource change keeping the UI selection semantics.

        ``<campo>=<n1,n2>`` replaces the field list (same as setting the
        full selection in the UI), ``<campo>=-<n>`` removes those names
        from the field keeping the rest (same as the UI chip ``X``),
        ``<campo>=0`` or ``<campo>=vaciar`` empties the field, and
        ``limpiar`` empties every field.

        Args:
            raw: Field assignment or ``"limpiar"``.
            current: Current resources per field.

        Returns:
            The fields to set and an error message (one of them is None).
        """
        if raw.strip().lower() in ("limpiar", "limpiar todo", "todo"):
            return {f: [] for f in _RESOURCE_FIELDS}, None
        if "=" not in raw:
            return None, (
                "Formato: <campo>=<n1,n2>, <campo>=-<n> para sacar uno puntual, "
                "<campo>=0 o <campo>=vaciar para vaciar el campo "
                "o 'limpiar' (vacía todo: el agente usa su YAML, el Router su base)."
            )
        field, _, names = raw.partition("=")
        field = field.strip().lower()
        if field not in _RESOURCE_FIELDS:
            return None, f"Campo inválido. Usá: {', '.join(_RESOURCE_FIELDS)}."
        tokens = [n.strip() for n in names.split(",") if n.strip()]
        if self._is_manual_rag(field, tokens):
            return None, (
                "La tool `rag` no se elige a mano: se activa sola al elegir "
                "una colección (campo `rag`) y se saca sola al vaciarlo."
            )
        available = self._available_resources().get(field, [])
        if not tokens:
            return {field: []}, None
        if len(tokens) == 1 and tokens[0].lower() in ("0", "vaciar", "vacio", "vacío", "ninguno", "nada", "-"):
            return {field: []}, None
        raw_removals = [t[1:].strip() for t in tokens if t.startswith("-") and len(t) > 1]
        raw_additions = [t for t in tokens if not (t.startswith("-") and len(t) > 1)]
        unknown: list[str] = []
        removals: list[str] = []
        for token in raw_removals:
            match = self._resolve_resource_name(token, available)
            if match is None:
                unknown.append(token)
            elif match not in removals:
                removals.append(match)
        additions: list[str] = []
        for token in raw_additions:
            match = self._resolve_resource_name(token, available)
            if match is None:
                unknown.append(token)
            elif match not in additions:
                additions.append(match)
        if unknown:
            return None, f"No existen en {field}: {', '.join(unknown)}."
        if additions and not removals:
            return {field: additions}, None
        base = [x for x in (current.get(field) or []) if x not in removals]
        for name in additions:
            if name not in base:
                base.append(name)
        return {field: base}, None

    def _mutate_recursos_config(self, cfg: SessionChatConfig, fields: dict[str, list[str]]) -> str:
        """Apply parsed resource fields to a chat configuration.

        Same storage as the UI resources panel: ``resources`` when the
        target is the router, ``agent_resources[name]`` when it is an agent.
        The ``rag`` tool follows the collections like in the UI: it is
        added to ``tools`` when at least one collection is selected and
        removed when none is, and it can never be picked by hand. The
        ``task`` tool follows the subagents the same way.

        Args:
            cfg: Configuration to mutate in place.
            fields: Fields to set per resource kind.

        Returns:
            The scope label (router or agent name).
        """
        from backend.agent.session_config import SessionResources

        if cfg.target.type == "agent" and cfg.target.name:
            res = cfg.agent_resources.get(cfg.target.name)
            data = res.model_dump(mode="json") if res is not None else {f: [] for f in _RESOURCE_FIELDS}
            for f, vals in fields.items():
                data[f] = vals
            data["tools"] = self._sync_shell_tool(
                self._sync_task_tool(
                    self._sync_rag_tool(data.get("tools"), data.get("rag")),
                    data.get("agentes"),
                ),
                data.get("skills"),
            )
            cfg.agent_resources[cfg.target.name] = SessionResources.model_validate(data)
            return f"agente {cfg.target.name}"
        data = cfg.resources.model_dump(mode="json")
        for f, vals in fields.items():
            data[f] = vals
        data["tools"] = self._sync_shell_tool(
            self._sync_task_tool(
                self._sync_rag_tool(data.get("tools"), data.get("rag")),
                data.get("agentes"),
            ),
            data.get("skills"),
        )
        cfg.resources = SessionResources.model_validate(data)
        return "router"

    @staticmethod
    def _sync_rag_tool(tools: object, rag: object) -> list[str]:
        """Couple the ``rag`` tool to the selected collections.

        Mirrors the UI ``ResourceCards`` behavior: the tool is added when
        at least one collection is selected and removed when none is.

        Args:
            tools: Current tools list (anything else is dropped).
            rag: Current collections list.

        Returns:
            The tools list with ``rag`` synced to the collections.
        """
        names = [t for t in tools if isinstance(t, str)] if isinstance(tools, list) else []
        names = [t for t in names if t != "rag"]
        if isinstance(rag, list) and any(isinstance(c, str) and c for c in rag):
            names.append("rag")
        return names

    @staticmethod
    def _sync_task_tool(tools: object, agentes: object) -> list[str]:
        """Couple the ``task`` tool to the selected subagents.

        Mirrors the UI ``ResourceCards`` behavior: the tool is added when
        at least one subagent is selected and removed when none is.

        Args:
            tools: Current tools list (anything else is dropped).
            agentes: Current subagents list.

        Returns:
            The tools list with ``task`` synced to the subagents.
        """
        names = [t for t in tools if isinstance(t, str)] if isinstance(tools, list) else []
        names = [t for t in names if t != "task"]
        if isinstance(agentes, list) and any(isinstance(a, str) and a for a in agentes):
            names.append("task")
        return names

    @staticmethod
    def _sync_shell_tool(tools: object, skills: object) -> list[str]:
        """Ensure the ``shell`` tool while a shell-required skill is picked.

        Mirrors the UI behavior: while such a skill (e.g. ``docx``) is
        active, ``shell`` is active and locked. Without one, ``shell``
        stays a normal hand-pickable tool, so manual picks are preserved.

        Args:
            tools: Current tools list (anything else is dropped).
            skills: Current skills list.

        Returns:
            The tools list with ``shell`` ensured when required.
        """
        names = [t for t in tools if isinstance(t, str)] if isinstance(tools, list) else []
        if isinstance(skills, list) and skills:
            from backend.agent.utils.skill_loader import requires_shell

            perms = {s: "allow" for s in skills if isinstance(s, str)}
            if requires_shell(perms) and "shell" not in names:
                names.append("shell")
        return names

    @staticmethod
    def _is_manual_rag(field: str, tokens: list[str]) -> bool:
        """Tell whether the user tries to pick the ``rag`` tool by hand.

        Args:
            field: Resource field being edited.
            tokens: Raw user tokens (``-`` prefix allowed for removals).

        Returns:
            True when the field is ``tools`` and any token names ``rag``.
        """
        if field != "tools":
            return False
        for token in tokens:
            text = token.strip()
            if text.startswith("-"):
                text = text[1:].strip()
            if text.lower() == "rag":
                return True
        return False

    async def _apply_recursos(self, chat_id: int, text: str) -> None:
        """Apply a resource change from ``"<campo>=<n1,n2>"`` or ``"limpiar"``.

        With an active session it uses the same call the web UI makes:
        ``PUT /api/sessions/{id}/config`` via ``update_session_config``
        (same validation, same storage). Without a session the change is
        stored as pending and applied when the first message creates it.

        Args:
            chat_id: Telegram chat id.
            text: Field assignment or ``"limpiar"``.
        """
        from backend.agent.utils.chat_helpers import read_chat_config

        raw = text.strip()
        sid = self._active_session(chat_id)
        if sid:
            self._clear_pending(chat_id)
            try:
                cfg = read_chat_config(sid, None)
                current = self._current_resources(chat_id)
                fields, error = self._parse_recursos_fields(raw, current[1] if current else {})
            except Exception as exc:
                logger.warning("No se pudo leer chat_config: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
                return
            if error is not None or fields is None:
                await self.send_message(chat_id, error or "Cambio inválido.")
                return
            try:
                scope = self._mutate_recursos_config(cfg, fields)
            except Exception as exc:
                logger.warning("No se pudo aplicar recursos: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
                return
            try:
                from backend.routes.sessions import update_session_config

                resp = await update_session_config(sid, cfg)
                result = _route_payload(resp)
            except Exception as exc:
                logger.warning("No se pudieron guardar recursos: %s", exc)
                await self._retry_recursos(chat_id, raw, fields, "No se pudieron guardar recursos.")
                return
            if result.get("status") != "success":
                await self._retry_recursos(
                    chat_id, raw, fields, result.get("message") or "No se pudieron guardar recursos."
                )
                return
            try:
                await event_bus.emit({
                    "type": "telegram_command",
                    "command": "recursos",
                    "session_id": sid,
                    "chat_id": chat_id,
                })
            except Exception as exc:
                logger.warning("No se pudo emitir telegram_command: %s", exc)
            if raw.lower() == "limpiar":
                await self.send_message(
                    chat_id,
                    f"Recursos limpiados ({scope}). Sin selección, el agente usa su YAML y el Router su base.",
                )
            else:
                summary = ", ".join(f"{f}={','.join(v) if v else '—'}" for f, v in fields.items())
                await self.send_message(chat_id, f"Recursos actualizados ({scope}): {summary}.")
            return
        try:
            cfg = self._pending_config(chat_id)
            _, current = self._pending_resources(chat_id)
            fields, error = self._parse_recursos_fields(raw, current)
        except Exception as exc:
            logger.warning("No se pudo leer el pendiente: %s", exc)
            await self.send_message(chat_id, "No se pudo leer la configuración.")
            return
        if error is not None or fields is None:
            await self.send_message(chat_id, error or "Cambio inválido.")
            return
        try:
            scope = self._mutate_recursos_config(cfg, fields)
        except Exception as exc:
            logger.warning("No se pudo aplicar recursos al pendiente: %s", exc)
            await self.send_message(chat_id, "No se pudo leer la configuración.")
            return
        self._save_pending(chat_id, cfg)
        await self._emit_pending(chat_id)
        suffix = "Se aplicará al crear la sesión con el primer mensaje."
        if raw.lower() == "limpiar":
            await self.send_message(
                chat_id,
                f"Recursos limpiados sin sesión ({scope}). Sin selección, el agente usa su YAML "
                f"y el Router su base. {suffix}",
            )
        else:
            summary = ", ".join(f"{f}={','.join(v) if v else '—'}" for f, v in fields.items())
            await self.send_message(chat_id, f"Recursos guardados sin sesión ({scope}): {summary}. {suffix}")

    async def _retry_recursos(
        self, chat_id: int, raw: str, fields: dict[str, list[str]], error: str
    ) -> None:
        """Re-ask the ``/recursos`` question after a save failure.

        Restores the value question (``recursos_valor``) when the failed
        change targeted a single field, or the field question
        (``recursos_campo``) for ``"limpiar"``, so the user can retry
        (``'c'`` cancels) instead of ending the flow.

        Args:
            chat_id: Telegram chat id.
            raw: Field assignment or ``"limpiar"`` that failed.
            fields: Parsed fields of the failed change.
            error: What went wrong.
        """
        if raw.strip().lower() not in ("limpiar", "limpiar todo", "todo") and len(fields) == 1:
            field = next(iter(fields))
            try:
                available = self._available_resources().get(field, [])
            except Exception as exc:
                logger.warning("No se pudieron listar recursos: %s", exc)
                available = []
            pair = self._effective_resources(chat_id)
            current_vals = (pair[1].get(field) or []) if pair is not None else []
            self._mode_data[chat_id] = {"recursos_field": field}
            self._awaiting[chat_id] = "recursos_valor"
            lines = [f"{error} Probá de nuevo.", self._recursos_valor_question(field, available, current_vals)]
            await self.send_message(chat_id, "\n".join(lines))
            return
        pair = self._effective_resources(chat_id)
        if pair is None:
            await self.send_message(chat_id, f"{error} Empezá de nuevo con /recursos.")
            return
        scope, current = pair
        self._awaiting[chat_id] = "recursos_campo"
        await self.send_message(
            chat_id,
            f"{error} Probá de nuevo.\n{self._recursos_campo_question(scope, current)}",
        )
