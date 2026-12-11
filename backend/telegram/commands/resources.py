"""Session resources command: view and set skills/tools/agents/RAG of the turn."""

from __future__ import annotations

import logging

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
    except Exception:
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
            available["tools"] = [str(t.get("name")) for t in (get_tools_list() or []) if t.get("name")]
            available["agentes"] = [str(a.get("name")) for a in (get_agents_list() or []) if a.get("name")]
        except Exception as exc:
            logger.warning("No se pudieron listar recursos: %s", exc)
        try:
            from backend.agent.utils.rag_helpers import list_collections

            available["rag"] = [str(c) for c in (list_collections() or [])]
        except Exception as exc:
            logger.warning("No se pudieron listar colecciones RAG: %s", exc)
        return available

    def _default_resources(self) -> tuple[str, dict[str, list[str]]]:
        """Return the default resources shown when there is no active session.

        Same source the web UI uses for a new chat
        (``DEFAULT_SESSION_CHAT_CONFIG`` mirrors ``default_chat_config``):
        router target with empty selections, meaning the router base.

        Returns:
            The scope label and the resources dict.
        """
        try:
            from backend.agent.session_config import default_chat_config

            cfg = default_chat_config()
            resources = cfg.get("resources") or {}
        except Exception as exc:
            logger.warning("No se pudo leer la configuración por defecto: %s", exc)
            resources = {}
        return "router", {f: list(resources.get(f) or []) for f in _RESOURCE_FIELDS}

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

    async def _cmd_recursos(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/recursos``: show and edit the turn resources.

        Same storage as the UI resources panel: ``resources`` when the
        target is the router, ``agent_resources[name]`` when the target is
        an agent. Persisted with the same call the web UI makes
        (``PUT /api/sessions/{id}/config``).

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"<campo>=<n1,n2>"`` or ``"limpiar"``; when None
                the bot asks for the field first.
        """
        sid = self._active_session(chat_id)
        if not sid:
            scope, current = self._default_resources()
            lines = [f"Recursos actuales ({scope}):"]
            for f in _RESOURCE_FIELDS:
                vals = current.get(f) or []
                lines.append(f"- {f}: {', '.join(vals) if vals else '—'}")
            lines.append("Sin sesión activa: se muestran los valores por defecto.")
            lines.append("Enviá un mensaje para crear la sesión y poder cambiarlos.")
            await self.send_message(chat_id, "\n".join(lines))
            return
        try:
            scope, current = self._current_resources(chat_id) or ("router", {})
        except Exception as exc:
            logger.warning("No se pudo leer recursos: %s", exc)
            await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
            return

        if not arg:
            self._awaiting[chat_id] = "recursos_campo"
            lines = [f"Recursos actuales ({scope}):"]
            for f in _RESOURCE_FIELDS:
                vals = current.get(f) or []
                lines.append(f"- {f}: {', '.join(vals) if vals else '—'}")
            lines.append(numbered("¿Qué campo cambiás?", [*_RESOURCE_FIELDS, "limpiar"]))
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

    async def _process_recursos_campo(self, chat_id: int, text: str) -> None:
        """Process the field answer of the ``/recursos`` question flow.

        Args:
            chat_id: Telegram chat id.
            text: Field number, name or ``"limpiar"``.
        """
        field = pick(text.strip(), [*_RESOURCE_FIELDS, "limpiar"])
        if field is None:
            try:
                current_pair = self._current_resources(chat_id)
            except Exception as exc:
                logger.warning("No se pudo leer recursos: %s", exc)
                current_pair = None
            if current_pair is None:
                await self.send_message(chat_id, "No hay sesión activa.")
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
        self._mode_data[chat_id] = {"recursos_field": field}
        self._awaiting[chat_id] = "recursos_valor"
        lines = [numbered(f"¿Qué {field} usás? (separados por coma)", available[:60])]
        if len(available) > 60:
            lines.append(f"... y {len(available) - 60} más")
        await self.send_message(chat_id, "\n".join(lines))

    async def _process_recursos_valor(self, chat_id: int, text: str) -> None:
        """Process the value answer of the ``/recursos`` question flow.

        Args:
            chat_id: Telegram chat id.
            text: Comma-separated resource numbers or names.
        """
        pending = self._mode_data.pop(chat_id, {}) if isinstance(self._mode_data.get(chat_id), dict) else {}
        field = pending.get("recursos_field")
        if field not in _RESOURCE_FIELDS:
            await self.send_message(chat_id, "Flujo inválido, empezá de nuevo con /recursos.")
            return
        available = self._available_resources().get(field, [])
        wanted: list[str] = []
        unknown: list[str] = []
        for token in (t.strip() for t in text.split(",") if t.strip()):
            match = pick(token, available)
            if match is None:
                unknown.append(token)
            elif match not in wanted:
                wanted.append(match)
        if unknown:
            self._mode_data[chat_id] = {"recursos_field": field}
            self._awaiting[chat_id] = "recursos_valor"
            await self.send_message(
                chat_id,
                f"No existen en {field}: {', '.join(unknown)}.\n"
                + numbered(f"¿Qué {field} usás? (separados por coma)", available[:60]),
            )
            return
        await self._apply_recursos(chat_id, f"{field}={','.join(wanted)}")

    async def _apply_recursos(self, chat_id: int, text: str) -> None:
        """Apply a resource change from ``"<campo>=<n1,n2>"`` or ``"limpiar"``.

        Same call the web UI makes: ``PUT /api/sessions/{id}/config`` via
        ``update_session_config`` (same validation, same storage).

        Args:
            chat_id: Telegram chat id.
            text: Field assignment or ``"limpiar"``.
        """
        from backend.agent.session_config import SessionResources
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return
        raw = text.strip()
        if raw.lower() == "limpiar":
            fields = {f: [] for f in _RESOURCE_FIELDS}
        elif "=" in raw:
            field, _, names = raw.partition("=")
            field = field.strip().lower()
            if field not in _RESOURCE_FIELDS:
                await self.send_message(chat_id, f"Campo inválido. Usá: {', '.join(_RESOURCE_FIELDS)}.")
                return
            wanted = [n.strip() for n in names.split(",") if n.strip()]
            available = self._available_resources().get(field, [])
            unknown = [n for n in wanted if n not in available]
            if unknown:
                await self.send_message(chat_id, f"No existen en {field}: {', '.join(unknown)}.")
                return
            fields = {field: wanted}
        else:
            await self.send_message(chat_id, "Formato: <campo>=<n1,n2> o 'limpiar'.")
            return

        try:
            cfg = read_chat_config(sid, None)
            if cfg.target.type == "agent" and cfg.target.name:
                res = cfg.agent_resources.get(cfg.target.name)
                data = res.model_dump(mode="json") if res is not None else {f: [] for f in _RESOURCE_FIELDS}
                for f, vals in fields.items():
                    data[f] = vals
                cfg.agent_resources[cfg.target.name] = SessionResources.model_validate(data)
                scope = f"agente {cfg.target.name}"
            else:
                data = cfg.resources.model_dump(mode="json")
                for f, vals in fields.items():
                    data[f] = vals
                cfg.resources = SessionResources.model_validate(data)
                scope = "router"
        except Exception as exc:
            logger.warning("No se pudo leer chat_config: %s", exc)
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
            await self.send_message(chat_id, f"Recursos limpiados ({scope}).")
        else:
            summary = ", ".join(f"{f}={','.join(v)}" for f, v in fields.items())
            await self.send_message(chat_id, f"Recursos actualizados ({scope}): {summary}.")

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
        if raw.strip().lower() != "limpiar" and len(fields) == 1:
            field = next(iter(fields))
            try:
                available = self._available_resources().get(field, [])
            except Exception as exc:
                logger.warning("No se pudieron listar recursos: %s", exc)
                available = []
            self._mode_data[chat_id] = {"recursos_field": field}
            self._awaiting[chat_id] = "recursos_valor"
            lines = [
                f"{error} Probá de nuevo.",
                numbered(f"¿Qué {field} usás? (separados por coma)", available[:60]),
            ]
            if len(available) > 60:
                lines.append(f"... y {len(available) - 60} más")
            await self.send_message(chat_id, "\n".join(lines))
            return
        try:
            pair = self._current_resources(chat_id)
        except Exception as exc:
            logger.warning("No se pudo leer recursos: %s", exc)
            pair = None
        if pair is None:
            await self.send_message(chat_id, f"{error} Empezá de nuevo con /recursos.")
            return
        scope, current = pair
        self._awaiting[chat_id] = "recursos_campo"
        await self.send_message(
            chat_id,
            f"{error} Probá de nuevo.\n{self._recursos_campo_question(scope, current)}",
        )
