"""Agent target command: switch the chat target like Tab does in the UI."""

from __future__ import annotations

import logging

from backend.event_bus import event_bus

logger = logging.getLogger(__name__)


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

    async def _cmd_agente(self, chat_id: int, name: str | None = None) -> None:
        """Answer ``/agente``: switch the session chat target (router or agent).

        Same effect as pressing Tab in the web UI: it persists
        ``target`` in the session ``chat_config`` via
        ``SessionManager.update_session_chat_config`` (the same storage used
        by ``PUT /api/sessions/{id}/config``).

        Args:
            chat_id: Telegram chat id.
            name: Target name, number from the list, ``router`` or ``0``;
                when None the bot asks for it.
        """
        from backend.agent.permissions import get_agent_prompt
        from backend.agent.utils.agent_helpers import get_agents_list
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return
        try:
            agents = get_agents_list() or []
        except Exception as exc:
            logger.warning("No se pudieron listar agentes: %s", exc)
            agents = []
        names = [str(a.get("name")) for a in agents if a.get("name")]

        if not name:
            self._awaiting[chat_id] = "agente"
            lines = [
                f"Destino actual: {self._target_label(chat_id)}",
                "¿Con quién hablo? (respondé con el número, el nombre, o 'cancelar')",
                "0. Router",
            ]
            for i, n in enumerate(names, 1):
                lines.append(f"{i}. {n}")
            await self.send_message(chat_id, "\n".join(lines))
            return

        choice = name.strip()
        if choice == "0" or choice.lower() == "router":
            new_type, new_name = "router", None
        else:
            selected: str | None = None
            try:
                idx = int(choice) - 1
                if 0 <= idx < len(names):
                    selected = names[idx]
            except (ValueError, TypeError):
                selected = None
            if selected is None:
                exact = next((n for n in names if n == choice), None)
                if exact is None:
                    exact = next((n for n in names if n.lower() == choice.lower()), None)
                selected = exact
            if selected is None:
                await self.send_message(chat_id, f"No encontré el agente '{choice}'.")
                return
            try:
                prompt_result = get_agent_prompt(selected)
            except Exception as exc:
                logger.warning("No se pudo validar el agente: %s", exc)
                await self.send_message(chat_id, f"No se pudo validar el agente '{selected}'.")
                return
            if prompt_result.get("status") != "success":
                await self.send_message(chat_id, f"El agente '{selected}' no existe.")
                return
            new_type, new_name = "agent", selected

        try:
            cfg = read_chat_config(sid, None)
        except Exception as exc:
            logger.warning("No se pudo leer chat_config: %s", exc)
            await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
            return
        cfg.target.type = new_type  # type: ignore[assignment]
        cfg.target.name = new_name
        try:
            result = self.session_manager.update_session_chat_config(
                sid, cfg.model_dump(mode="json")
            )
        except Exception as exc:
            logger.warning("No se pudo guardar el destino: %s", exc)
            await self.send_message(chat_id, f"No se pudo cambiar el destino: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo cambiar el destino.")
            return
        await event_bus.emit({
            "type": "telegram_command",
            "command": "agente",
            "session_id": sid,
            "chat_id": chat_id,
        })
        label = new_name if new_name else "Router"
        await self.send_message(chat_id, f"Destino cambiado a {label}.")
