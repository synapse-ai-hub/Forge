"""Agent target command: switch the chat target like Tab does in the UI."""

from __future__ import annotations

import logging

from backend.event_bus import event_bus
from backend.telegram.commands.selection import pick

logger = logging.getLogger(__name__)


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


class TargetCommandsMixin:
    """``/agente``."""

    def _target_label(self, chat_id: int) -> str:
        """Describe the current chat target of the active session.

        Args:
            chat_id: Telegram chat id.

        Returns:
            Human-readable target description.
        """
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        if not sid:
            return "sin sesión"
        try:
            cfg = read_chat_config(sid, None)
        except Exception as exc:
            logger.warning("No se pudo leer chat_config: %s", exc)
            return "desconocido"
        if cfg.target.type == "agent" and cfg.target.name:
            return cfg.target.name
        return "Router"

    def _agente_question(self, chat_id: int, names: list[str]) -> str:
        """Build the target question with the numbered agent list.

        Args:
            chat_id: Telegram chat id.
            names: Available agent names.

        Returns:
            The question message with numbered options.
        """
        lines = [
            f"Destino actual: {self._target_label(chat_id)}",
            "¿Con quién hablo? (respondé con el número o el nombre, o 'c' para cancelar)",
            "0. Router",
        ]
        for i, n in enumerate(names, 1):
            lines.append(f"{i}. {n}")
        return "\n".join(lines)

    def _agente_retry(self, chat_id: int, names: list[str], error: str) -> str:
        """Build an error message that keeps the ``/agente`` flow alive.

        Args:
            chat_id: Telegram chat id.
            names: Available agent names.
            error: What went wrong.

        Returns:
            The error plus the question again.
        """
        self._awaiting[chat_id] = "agente"
        return f"{error} Probá de nuevo.\n{self._agente_question(chat_id, names)}"

    async def _cmd_agente(self, chat_id: int, name: str | None = None) -> None:
        """Answer ``/agente``: switch the session chat target (router or agent).

        Same effect as pressing Tab in the web UI: it persists
        ``target`` in the session ``chat_config`` with the same call the
        web UI makes (``PUT /api/sessions/{id}/config``).

        Args:
            chat_id: Telegram chat id.
            name: Target name, number from the list, ``router`` or ``0``;
                when None the bot asks for it.
        """
        from backend.agent.permissions import get_agent_prompt
        from backend.agent.utils.agent_helpers import get_agents_list
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        try:
            agents = get_agents_list() or []
        except Exception as exc:
            logger.warning("No se pudieron listar agentes: %s", exc)
            agents = []
        names = [str(a.get("name")) for a in agents if a.get("name")]

        if not name:
            self._awaiting[chat_id] = "agente"
            question = self._agente_question(chat_id, names)
            if not sid:
                question += "\nSin sesión activa: se guarda y se aplica al crear la sesión con el primer mensaje."
            await self.send_message(chat_id, question)
            return

        choice = name.strip()
        if choice == "0" or choice.lower() == "router":
            new_type, new_name = "router", None
        else:
            selected = pick(choice, names)
            if selected is None:
                await self.send_message(
                    chat_id,
                    self._agente_retry(chat_id, names, f"No encontré el agente '{choice}'."),
                )
                return
            try:
                prompt_result = get_agent_prompt(selected)
            except Exception as exc:
                logger.warning("No se pudo validar el agente: %s", exc)
                await self.send_message(
                    chat_id,
                    self._agente_retry(chat_id, names, f"No se pudo validar el agente '{selected}'."),
                )
                return
            if prompt_result.get("status") != "success":
                await self.send_message(
                    chat_id,
                    self._agente_retry(chat_id, names, f"El agente '{selected}' no existe."),
                )
                return
            new_type, new_name = "agent", selected

        if not sid:
            try:
                cfg = self._pending_config(chat_id)
                cfg.target.type = new_type  # type: ignore[assignment]
                cfg.target.name = new_name
                if new_type == "agent" and new_name:
                    from backend.agent.utils.chat_helpers import seed_agent_resources

                    seed_agent_resources(cfg, new_name)
            except Exception as exc:
                logger.warning("No se pudo guardar el destino pendiente: %s", exc)
                await self.send_message(
                    chat_id,
                    self._agente_retry(chat_id, names, "No se pudo guardar el destino."),
                )
                return
            self._save_pending(chat_id, cfg)
            await self._emit_pending(chat_id)
            label = new_name if new_name else "Router"
            await self.send_message(
                chat_id,
                f"Destino guardado sin sesión: {label}. "
                "Se aplicará al crear la sesión con el primer mensaje.",
            )
            return
        self._clear_pending(chat_id)
        try:
            cfg = read_chat_config(sid, None)
        except Exception as exc:
            logger.warning("No se pudo leer chat_config: %s", exc)
            await self.send_message(
                chat_id,
                self._agente_retry(chat_id, names, "No se pudo leer la configuración de la sesión."),
            )
            return
        cfg.target.type = new_type  # type: ignore[assignment]
        cfg.target.name = new_name
        if new_type == "agent" and new_name:
            from backend.agent.utils.chat_helpers import seed_agent_resources

            seed_agent_resources(cfg, new_name)
        try:
            from backend.routes.sessions import update_session_config

            resp = await update_session_config(sid, cfg)
            result = _route_payload(resp)
        except Exception as exc:
            logger.warning("No se pudo guardar el destino: %s", exc)
            await self.send_message(
                chat_id,
                self._agente_retry(chat_id, names, f"No se pudo cambiar el destino: {exc}"),
            )
            return
        if result.get("status") != "success":
            await self.send_message(
                chat_id,
                self._agente_retry(
                    chat_id, names, result.get("message") or "No se pudo cambiar el destino."
                ),
            )
            return
        await event_bus.emit({
            "type": "telegram_command",
            "command": "agente",
            "session_id": sid,
            "chat_id": chat_id,
        })
        label = new_name if new_name else "Router"
        await self.send_message(chat_id, f"Destino cambiado a {label}.")
