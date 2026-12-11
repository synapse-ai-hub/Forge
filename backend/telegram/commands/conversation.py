"""Conversation commands: feedback, export and history as plain text."""

from __future__ import annotations

import logging

from backend.telegram.commands.selection import numbered, pick

logger = logging.getLogger(__name__)


class ConversationCommandsMixin:
    """``/feedback``, ``/exportar`` and ``/historial``."""

    def _last_assistant_turn(self, chat_id: int) -> int | None:
        """Find the last assistant turn of the active session.

        Args:
            chat_id: Telegram chat id.

        Returns:
            The turn number, or None without session or answers.
        """
        sid = self._active_session(chat_id)
        if not sid:
            return None
        try:
            msgs = self.session_manager.load_messages(sid) or []
        except Exception as exc:
            logger.warning("No se pudieron leer mensajes: %s", exc)
            return None
        turns = [int(m.get("turn_number") or 0) for m in msgs if (m.get("role") or "") == "assistant"]
        return max(turns) if turns else None

    async def _cmd_feedback(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/feedback``: rate an answer like the UI thumbs.

        Args:
            chat_id: Telegram chat id.
            arg: ``"up|down [turno]"``; without turn the last answer is used.
        """
        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return
        if not arg:
            self._awaiting[chat_id] = "feedback"
            await self.send_message(
                chat_id, numbered("¿Cómo calificás la última respuesta?", ["up", "down"])
            )
            return
        parts = arg.strip().split()
        kind = pick(parts[0], ["up", "down"])
        if kind is None:
            await self.send_message(chat_id, "Usá: /feedback up|down [turno].")
            return
        if len(parts) > 1:
            try:
                turn = int(parts[1])
            except ValueError:
                await self.send_message(chat_id, "Turno inválido.")
                return
        else:
            turn = self._last_assistant_turn(chat_id)
            if turn is None:
                await self.send_message(chat_id, "No hay respuestas para calificar.")
                return
        try:
            from backend.routes.feedback import set_feedback

            result = await set_feedback(sid, turn, {"feedback_type": kind})
        except Exception as exc:
            logger.warning("No se pudo guardar feedback: %s", exc)
            await self.send_message(chat_id, f"No se pudo guardar feedback: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo guardar feedback.")
            return
        try:
            from backend.event_bus import event_bus

            await event_bus.emit({
                "type": "telegram_command",
                "command": "feedback",
                "session_id": sid,
                "turn": turn,
                "feedback_type": kind,
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
        await self.send_message(chat_id, f"Feedback {kind} guardado (turno {turn}).")

    async def _process_feedback(self, chat_id: int, text: str) -> None:
        """Process the feedback answer, keeping the flow alive on error.

        Args:
            chat_id: Telegram chat id.
            text: Answer number (1 = up, 2 = down) or up/down.
        """
        kind = pick(text.strip(), ["up", "down"])
        if kind is None:
            self._awaiting[chat_id] = "feedback"
            await self.send_message(
                chat_id,
                "No entendí.\n"
                + numbered("¿Cómo calificás la última respuesta?", ["up", "down"]),
            )
            return
        await self._cmd_feedback(chat_id, kind)

    async def _cmd_exportar(self, chat_id: int) -> None:
        """Answer ``/exportar``: send the conversation as a Markdown file.

        Uses the real ``POST /conversation/export`` endpoint and sends the
        result as a Telegram document.

        Args:
            chat_id: Telegram chat id.
        """
        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return
        try:
            msgs = self.session_manager.load_messages(sid) or []
        except Exception as exc:
            logger.warning("No se pudieron leer mensajes: %s", exc)
            await self.send_message(chat_id, "No se pudieron leer los mensajes.")
            return
        if not msgs:
            await self.send_message(chat_id, "No hay mensajes para exportar.")
            return
        title = self._session_title(sid) or "Conversación"
        try:
            from backend.routes.conversation import ExportRequest, Message, export_conversation

            items = [
                Message(
                    id=str(m.get("id") or i),
                    type=str(m.get("role") or "user"),
                    content=str(m.get("content") or ""),
                )
                for i, m in enumerate(msgs)
            ]
            result = await export_conversation(ExportRequest(messages=items, title=title))
        except Exception as exc:
            logger.warning("No se pudo exportar: %s", exc)
            await self.send_message(chat_id, f"No se pudo exportar: {exc}")
            return
        data = result.get("data") or {}
        markdown = data.get("markdown") or ""
        if not markdown:
            await self.send_message(chat_id, "No se pudo exportar.")
            return
        try:
            await self.send_document_bytes(chat_id, "conversacion.md", markdown.encode("utf-8"))
        except Exception as exc:
            logger.warning("No se pudo enviar el archivo: %s", exc)
            await self.send_message(chat_id, f"No se pudo enviar el archivo: {exc}")

    async def _cmd_historial(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/historial``: show the last turns as plain text.

        Args:
            chat_id: Telegram chat id.
            arg: Optional number of turns (default 5).
        """
        sid = self._active_session(chat_id)
        if not sid:
            await self.send_message(chat_id, "No hay sesión activa.")
            return
        try:
            count = int((arg or "5").strip())
        except ValueError:
            await self.send_message(chat_id, "Usá: /historial [cantidad].")
            return
        try:
            msgs = self.session_manager.load_messages(sid, max_turns=count) or []
        except Exception as exc:
            logger.warning("No se pudieron leer mensajes: %s", exc)
            await self.send_message(chat_id, "No se pudieron leer los mensajes.")
            return
        if not msgs:
            await self.send_message(chat_id, "No hay mensajes.")
            return
        lines: list[str] = []
        for m in msgs:
            role = "Vos" if (m.get("role") or "") == "user" else "Asistente"
            content = str(m.get("content") or "").strip()
            if len(content) > 500:
                content = content[:500] + "…"
            lines.append(f"{role}: {content}")
        await self.send_message(chat_id, "\n\n".join(lines)[:3800])
