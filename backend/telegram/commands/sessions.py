"""Session commands: list, switch, show, context window and delete."""

from __future__ import annotations

import logging

from backend.agent.session_config import SessionChatConfig
from backend.agent.utils.contract import validate_response
from backend.event_bus import event_bus
from backend.telegram.commands.selection import numbered, pick

logger = logging.getLogger(__name__)

class SessionCommandsMixin:
    """``/sesiones``, ``/usar``, ``/actual``, ``/contexto`` and ``/borrar``."""

    def _list_sessions(self) -> list[dict]:
        """List the root sessions.

        Returns:
            The sessions, most recent first.
        """
        try:
            return self.session_manager.list_sessions() or []
        except Exception as exc:
            logger.warning("No se pudieron listar sesiones: %s", exc)
            return []

    def _session_title(self, session_id: str) -> str | None:
        """Look up the title of a session.

        Args:
            session_id: Session identifier.

        Returns:
            The title (the session id when it has none), or None when the session does not exist.
        """
        for s in self._list_sessions():
            if s.get("session_id") == session_id:
                return s.get("title") or session_id
        return None

    def _active_session(self, chat_id: int) -> str | None:
        """Get the active session for a chat.

        Prefers the in-memory per-chat session (set via ``/usar``, ``/nueva``,
        ``/borrar``). Falls back to the DB-persisted ``active_session`` so a
        session selected in the frontend is also active in Telegram.

        Args:
            chat_id: Telegram chat id.

        Returns:
            The session id, or None when there is no active session.
        """
        sid = self._session.get(chat_id)
        if sid:
            return sid
        try:
            return self.session_manager.get_config("active_session")
        except Exception as exc:
            logger.warning("No se pudo leer la sesión activa de la DB: %s", exc)
            return None

    def _pending_config(self, chat_id: int) -> SessionChatConfig:
        """Read the pending chat configuration of a Telegram chat.

        Falls back to the same defaults the web UI uses for a new chat
        (``default_chat_config``) when nothing was stored yet.

        Args:
            chat_id: Telegram chat id.

        Returns:
            The pending configuration as a validated model.
        """
        from backend.agent.session_config import SessionChatConfig, default_chat_config

        try:
            raw = self._pending.get(chat_id)
            if raw is not None:
                return SessionChatConfig.model_validate(raw)
        except Exception as exc:
            logger.warning("No se pudo leer el pendiente, se usan valores por defecto: %s", exc)
        try:
            return SessionChatConfig.model_validate(default_chat_config())
        except Exception as exc:
            logger.warning("No se pudo leer la configuración por defecto: %s", exc)
            return SessionChatConfig()

    def _save_pending(self, chat_id: int, cfg: SessionChatConfig) -> None:
        """Store the pending chat configuration of a Telegram chat.

        Args:
            chat_id: Telegram chat id.
            cfg: Configuration to store as JSON.
        """
        try:
            self._pending[chat_id] = cfg.model_dump(mode="json")
        except Exception as exc:
            logger.warning("No se pudo guardar el pendiente: %s", exc)

    def _clear_pending(self, chat_id: int) -> None:
        """Drop the pending chat configuration of a Telegram chat.

        Args:
            chat_id: Telegram chat id.
        """
        try:
            self._pending.pop(chat_id, None)
        except Exception as exc:
            logger.warning("No se pudo limpiar el pendiente: %s", exc)

    async def _emit_pending(self, chat_id: int) -> None:
        """Broadcast the pending config so the open new chat reflects it.

        Same event pattern as ``telegram_command``: the frontend merges it
        into its local ``chatConfig`` only when no session is open.

        Args:
            chat_id: Telegram chat id.
        """
        try:
            await event_bus.emit({
                "type": "telegram_pending_config",
                "chat_config": self._pending.get(chat_id),
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_pending_config: %s", exc)

    async def _cmd_sesiones(self, chat_id: int) -> None:
        """Answer ``/sesiones``: list the sessions of the user.

        Args:
            chat_id: Telegram chat id.
        """
        sessions = self._list_sessions()
        if not sessions:
            await self.send_message(chat_id, "No hay sesiones.")
            return
        lines = ["Sesiones:"]
        for s in sessions:
            title = s.get("title") or "Sin título"
            lines.append(f"- {title}")
        await self.send_message(chat_id, "\n".join(lines))

    async def _cmd_usar(self, chat_id: int, title: str | None = None) -> None:
        """Answer ``/usar``: activate the session with the given title.

        Args:
            chat_id: Telegram chat id.
            title: Title of the session; when None the bot asks for it.
        """
        sessions = self._list_sessions()
        if not sessions:
            await self.send_message(chat_id, "No hay sesiones.")
            return
        if not title:
            self._awaiting[chat_id] = "usar"
            titles = [s.get("title") or "Sin título" for s in sessions]
            await self.send_message(chat_id, numbered("¿Qué sesión querés usar?", titles))
            return
        target = pick(title, [s.get("title") or "Sin título" for s in sessions])
        target = next((s for s in sessions if (s.get("title") or "Sin título") == target), None) if target else None
        if not target:
            self._awaiting[chat_id] = "usar"
            titles = [s.get("title") or "Sin título" for s in sessions]
            await self.send_message(
                chat_id,
                f"No encontré la sesión '{title}'.\n"
                + numbered("¿Qué sesión querés usar?", titles),
            )
            return
        self._session[chat_id] = target["session_id"]
        self._clear_pending(chat_id)
        try:
            self.session_manager.set_config("active_session", target["session_id"])
        except Exception as exc:
            logger.warning("No se pudo persistir la sesión activa: %s", exc)
        # Notify the frontend so it switches to the selected session.
        await event_bus.emit({
            "type": "telegram_command",
            "command": "usar",
            "session_id": target["session_id"],
            "chat_id": chat_id,
        })
        await self.send_message(chat_id, f"Sesión cambiada a '{target.get('title') or target['session_id']}'.")

    async def _cmd_actual(self, chat_id: int) -> None:
        """Answer ``/actual``: tell which session is active.

        Args:
            chat_id: Telegram chat id.
        """
        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return
        title = self._session_title(sid)
        await self.send_message(chat_id, f"Sesión actual: {title or sid}")

    async def _cmd_contexto(self, chat_id: int) -> None:
        """Report the context usage of the active session.

        Uses the same calculation as ``GET /api/sessions/{id}``: max
        ``prompt_tokens`` across messages and the context window of the
        session's provider/model.

        Args:
            chat_id: Telegram chat id.
        """
        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return

        title = self._session_title(sid) or sid
        prompt_tokens = 0
        try:
            msgs = self.session_manager.load_messages(sid) or []
            prompt_tokens = max(
                (int(m.get("prompt_tokens") or 0) for m in msgs),
                default=0,
            )
        except Exception as exc:
            logger.warning("No se pudieron leer los tokens de la sesión: %s", exc)

        model: str | None = None
        provider: str | None = None
        context_window: int | None = None
        try:
            import json

            from backend.agent.permissions import get_agent_parameters
            from backend.agent.session_config import SessionChatConfig, default_chat_config

            metadata = self.session_manager.get_session_metadata(sid) or {}
            raw = metadata.get("chat_config")
            cfg = SessionChatConfig.model_validate(raw if raw is not None else default_chat_config())
            model = cfg.model.model
            provider = cfg.model.provider
            if cfg.target.type == "agent" and cfg.target.name:
                params_result = get_agent_parameters(cfg.target.name)
                if params_result.get("status") == "success":
                    try:
                        agent_parameters = json.loads(params_result.get("data", "{}"))
                    except (json.JSONDecodeError, TypeError):
                        agent_parameters = {}
                    model = agent_parameters.get("model") or model
                    provider = agent_parameters.get("provider") or provider
            if (provider or "").strip().upper() == "LOCAL":
                from backend.agent.utils.model_resolver import get_ollama_context_window

                context_window = get_ollama_context_window(model or "")
            else:
                from backend.agent.utils.model_catalog import get_context_window

                context_window = get_context_window(provider or "", model or "")
        except Exception as exc:
            logger.warning("No se pudo leer modelo/context window: %s", exc)

        percent = round((prompt_tokens / context_window) * 100, 2) if context_window else None

        lines = [
            f"Título: {title}",
            f"Modelo: {model or 'desconocido'}",
            f"Ventana de contexto: {context_window if context_window else 'desconocida'} tokens",
            f"Tokens utilizados: {prompt_tokens}",
            f"Porcentaje: {percent if percent is not None else 'desconocido'}%",
        ]
        await self.send_message(chat_id, "\n".join(lines))

    async def _cmd_renombrar(self, chat_id: int, title: str | None = None) -> None:
        """Answer ``/renombrar``: rename the active session.

        Args:
            chat_id: Telegram chat id.
            title: New title; when None the bot asks for it.
        """
        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return
        if not title:
            self._awaiting[chat_id] = "renombrar"
            await self.send_message(chat_id, "¿Qué título le pongo? (o 'c' para cancelar)")
            return
        try:
            result = self.session_manager.update_session_title(sid, title.strip())
        except Exception as exc:
            logger.warning("No se pudo renombrar la sesión: %s", exc)
            self._awaiting[chat_id] = "renombrar"
            await self.send_message(
                chat_id, f"No se pudo renombrar: {exc}. Probá de nuevo o 'c' para cancelar."
            )
            return
        if result.get("status") != "success":
            self._awaiting[chat_id] = "renombrar"
            await self.send_message(
                chat_id,
                f"{result.get('message') or 'No se pudo renombrar.'} Probá de nuevo o 'c' para cancelar.",
            )
            return
        await event_bus.emit({
            "type": "telegram_command",
            "command": "renombrar",
            "chat_id": chat_id,
        })
        await self.send_message(chat_id, f"Sesión renombrada a '{title.strip()}'.")

    async def _cmd_borrar(self, chat_id: int, title: str | None = None) -> None:
        """Answer ``/borrar``: delete the session with the given title.

        Args:
            chat_id: Telegram chat id.
            title: Title of the session; when None the bot asks for it.
        """
        sessions = self._list_sessions()
        if not sessions:
            await self.send_message(chat_id, "No hay sesiones.")
            return
        if not title:
            self._awaiting[chat_id] = "borrar"
            titles = [s.get("title") or "Sin título" for s in sessions]
            await self.send_message(chat_id, numbered("¿Qué sesión querés borrar?", titles))
            return
        target = pick(title, [s.get("title") or "Sin título" for s in sessions])
        target = next((s for s in sessions if (s.get("title") or "Sin título") == target), None) if target else None
        if not target:
            self._awaiting[chat_id] = "borrar"
            titles = [s.get("title") or "Sin título" for s in sessions]
            await self.send_message(
                chat_id,
                f"No encontré la sesión '{title}'.\n"
                + numbered("¿Qué sesión querés borrar?", titles),
            )
            return
        try:
            result = self.session_manager.delete_session(target["session_id"])
        except Exception as exc:
            logger.warning("No se pudo borrar la sesión: %s", exc)
            await self.send_message(chat_id, f"No se pudo borrar la sesión '{title}'.")
            return
        try:
            validated = validate_response(result)
        except (TypeError, ValueError) as exc:
            logger.warning("Respuesta inválida al borrar la sesión: %s", exc)
            await self.send_message(chat_id, f"No se pudo borrar la sesión '{title}'.")
            return
        if validated.get("status") != "success":
            await self.send_message(chat_id, f"No se pudo borrar la sesión '{title}'.")
            return
        self._clear_pending(chat_id)
        if self._active_session(chat_id) == target["session_id"]:
            self._session[chat_id] = None
            try:
                self.session_manager.set_config("active_session", "")
            except Exception as exc:
                logger.warning("No se pudo limpiar la sesión activa: %s", exc)
        # Notify the frontend so the sidebar refreshes after the deletion.
        # The deleted session_id lets the UI replicate the human delete path
        # (new chat when the active session was deleted).
        try:
            await event_bus.emit({
                "type": "telegram_command",
                "command": "borrar",
                "session_id": target["session_id"],
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
        await self.send_message(chat_id, f"Sesión '{title}' borrada.")
