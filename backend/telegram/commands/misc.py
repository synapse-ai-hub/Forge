"""Misc commands: MCP, RAG, notifications and metrics as plain text."""

from __future__ import annotations

import json
import logging

from backend.telegram.commands.formatting import format_int_es, format_usd
from backend.telegram.commands.selection import numbered, pick

logger = logging.getLogger(__name__)

_MCP_ACTIONS: tuple[str, ...] = ("activar", "desactivar", "eliminar")
_MCP_CONFIRM: tuple[str, ...] = ("Sí", "No")


def _payload(resp: object) -> dict:
    """Decode a route JSONResponse body as a dict.

    Args:
        resp: The route response.

    Returns:
        The decoded payload, or an empty dict when undecodable.
    """
    try:
        body = resp.body.decode("utf-8") if hasattr(resp, "body") else ""
        data = json.loads(body) if body else {}
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Error decoding route payload: %s", exc)
        return {}


class MiscCommandsMixin:
    """``/mcp``, ``/rag``, ``/notificaciones`` and ``/metricas``."""

    async def _cmd_mcp(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/mcp``: list MCP servers and manage them like the UI panel.

        Without an argument the servers are listed (as before) and the user
        is asked which one to manage. With an argument matching a server
        label the action question is asked directly for that server.

        Args:
            chat_id: Telegram chat id.
            arg: Optional server label given after ``/mcp``.
        """
        try:
            from backend.routes.config.listings import list_mcp_servers

            payload = _payload(await list_mcp_servers())
        except Exception as exc:
            logger.warning("No se pudieron listar MCP: %s", exc)
            await self.send_message(chat_id, "No se pudieron listar los servidores MCP.")
            return
        servers = payload.get("servers") or []
        if not servers:
            await self.send_message(chat_id, "No hay servidores MCP configurados.")
            return
        labels = [str(s.get("label") or s.get("name") or "?") for s in servers]
        lines = ["Servidores MCP:"]
        for s in servers:
            label = s.get("label") or s.get("name") or "?"
            status = s.get("status") or ("habilitado" if s.get("enabled") else "deshabilitado")
            lines.append(f"- {label} [{status}]")
        if arg and arg.strip():
            wanted = pick(arg.strip(), labels)
            if wanted is None:
                await self.send_message(chat_id, "\n".join(lines))
                await self._ask_mcp_server(chat_id, labels, error=f"No encontré '{arg.strip()}'.")
                return
            await self.send_message(chat_id, "\n".join(lines))
            await self._ask_mcp_action(chat_id, wanted)
            return
        await self.send_message(chat_id, "\n".join(lines))
        await self._ask_mcp_server(chat_id, labels)

    async def _ask_mcp_server(
        self, chat_id: int, labels: list[str], error: str | None = None
    ) -> None:
        """Ask which MCP server to manage, keeping the flow alive.

        Args:
            chat_id: Telegram chat id.
            labels: Server labels in display order.
            error: Optional error to show before asking again.
        """
        self._awaiting[chat_id] = "mcp_server"
        message = numbered("¿Qué servidor?", labels)
        if error:
            message = f"{error} Probá de nuevo.\n{message}"
        await self.send_message(chat_id, message)

    async def _ask_mcp_action(
        self, chat_id: int, label: str, error: str | None = None
    ) -> None:
        """Ask what to do with an MCP server (same actions as McpPanel).

        Args:
            chat_id: Telegram chat id.
            label: Server label the action applies to.
            error: Optional error to show before asking again.
        """
        try:
            self._mode_data.setdefault(chat_id, {})["mcp_server"] = label
        except Exception as exc:
            logger.warning("No se pudo guardar el servidor MCP elegido: %s", exc)
            await self.send_message(chat_id, "No pude guardar la selección.")
            return
        self._awaiting[chat_id] = "mcp_action"
        message = numbered(f"¿Qué hacés con '{label}'?", list(_MCP_ACTIONS))
        if error:
            message = f"{error} Probá de nuevo.\n{message}"
        await self.send_message(chat_id, message)

    async def _process_mcp_awaiting(self, chat_id: int, cmd: str, text: str) -> None:
        """Process MCP awaiting responses (server, action, delete confirm).

        Args:
            chat_id: Telegram chat id.
            cmd: Command that is waiting for an answer.
            text: Text the user answered.
        """
        if cmd == "mcp_server":
            try:
                from backend.routes.config.listings import list_mcp_servers

                payload = _payload(await list_mcp_servers())
            except Exception as exc:
                logger.warning("No se pudieron listar MCP: %s", exc)
                await self.send_message(chat_id, "No se pudieron listar los servidores MCP.")
                return
            servers = payload.get("servers") or []
            labels = [str(s.get("label") or s.get("name") or "?") for s in servers]
            if not labels:
                await self.send_message(chat_id, "No hay servidores MCP configurados.")
                return
            label = pick(text.strip(), labels)
            if label is None:
                await self._ask_mcp_server(
                    chat_id, labels, error=f"Opción inválida: '{text.strip()}'."
                )
                return
            await self._ask_mcp_action(chat_id, label)
        elif cmd == "mcp_action":
            try:
                label = str(self._mode_data.get(chat_id, {}).get("mcp_server") or "")
            except Exception as exc:
                logger.warning("No se pudo leer el servidor MCP elegido: %s", exc)
                label = ""
            if not label:
                await self.send_message(chat_id, "Se perdió la selección. Empezá de nuevo con /mcp.")
                return
            action = pick(text.strip(), list(_MCP_ACTIONS))
            if action is None:
                await self._ask_mcp_action(
                    chat_id, label, error=f"Opción inválida: '{text.strip()}'."
                )
                return
            if action == "activar":
                await self._mcp_set_enabled(chat_id, label, True)
            elif action == "desactivar":
                await self._mcp_set_enabled(chat_id, label, False)
            else:
                self._awaiting[chat_id] = "mcp_confirm"
                await self.send_message(
                    chat_id,
                    numbered(f"¿Eliminar '{label}'?", list(_MCP_CONFIRM)),
                )
        elif cmd == "mcp_confirm":
            try:
                label = str(self._mode_data.get(chat_id, {}).get("mcp_server") or "")
            except Exception as exc:
                logger.warning("No se pudo leer el servidor MCP elegido: %s", exc)
                label = ""
            if not label:
                await self.send_message(chat_id, "Se perdió la selección. Empezá de nuevo con /mcp.")
                return
            answer = pick(text.strip(), list(_MCP_CONFIRM))
            if answer is None:
                self._awaiting[chat_id] = "mcp_confirm"
                await self.send_message(
                    chat_id,
                    f"Opción inválida: '{text.strip()}'. Probá de nuevo.\n"
                    + numbered(f"¿Eliminar '{label}'?", list(_MCP_CONFIRM)),
                )
                return
            if answer == "Sí":
                await self._mcp_delete(chat_id, label)
            else:
                self._mode_data.pop(chat_id, None)
                await self.send_message(chat_id, "Cancelado.")

    async def _mcp_set_enabled(self, chat_id: int, label: str, enabled: bool) -> None:
        """Switch an MCP server on or off through the real UI route.

        Calls the same ``PUT /api/agent/mcp/{label}/enabled`` route the
        McpPanel switch uses, then emits the refresh event. On failure the
        action is asked again (``'c'`` cancels) keeping the server selected.

        Args:
            chat_id: Telegram chat id.
            label: Server label.
            enabled: True to activate, False to deactivate.
        """
        try:
            from backend.routes.agent_items import set_mcp_enabled

            payload = _payload(await set_mcp_enabled(label, {"enabled": enabled}))
        except Exception as exc:
            logger.warning("No se pudo cambiar el servidor MCP: %s", exc)
            self._awaiting[chat_id] = "mcp_action"
            await self.send_message(
                chat_id,
                "No se pudo cambiar el servidor MCP. Probá de nuevo.\n"
                + numbered(f"¿Qué hacés con '{label}'?", list(_MCP_ACTIONS)),
            )
            return
        if not isinstance(payload, dict) or payload.get("status") != "success":
            message = "No se pudo cambiar el servidor MCP."
            try:
                if isinstance(payload, dict) and payload.get("message"):
                    message = str(payload.get("message"))
            except Exception as exc:
                logger.warning("No se pudo leer el mensaje de la ruta MCP: %s", exc)
            self._awaiting[chat_id] = "mcp_action"
            await self.send_message(
                chat_id,
                f"{message} Probá de nuevo.\n"
                + numbered(f"¿Qué hacés con '{label}'?", list(_MCP_ACTIONS)),
            )
            return
        self._mode_data.pop(chat_id, None)
        await self._mcp_emit(chat_id)
        state = "activado" if enabled else "desactivado"
        await self.send_message(chat_id, f"Servidor MCP '{label}' {state}.")

    async def _mcp_delete(self, chat_id: int, label: str) -> None:
        """Delete an MCP server through the real UI route.

        Calls the same ``DELETE /api/agent/mcp/{label}`` route the McpPanel
        delete button uses, then emits the refresh event. On failure the
        action is asked again (``'c'`` cancels) keeping the server selected.

        Args:
            chat_id: Telegram chat id.
            label: Server label.
        """
        try:
            from backend.routes.agent_items import delete_mcp_server

            payload = _payload(await delete_mcp_server(label))
        except Exception as exc:
            logger.warning("No se pudo eliminar el servidor MCP: %s", exc)
            self._awaiting[chat_id] = "mcp_action"
            await self.send_message(
                chat_id,
                "No se pudo eliminar el servidor MCP. Probá de nuevo.\n"
                + numbered(f"¿Qué hacés con '{label}'?", list(_MCP_ACTIONS)),
            )
            return
        if not isinstance(payload, dict) or payload.get("status") != "success":
            message = "No se pudo eliminar el servidor MCP."
            try:
                if isinstance(payload, dict) and payload.get("message"):
                    message = str(payload.get("message"))
            except Exception as exc:
                logger.warning("No se pudo leer el mensaje de la ruta MCP: %s", exc)
            self._awaiting[chat_id] = "mcp_action"
            await self.send_message(
                chat_id,
                f"{message} Probá de nuevo.\n"
                + numbered(f"¿Qué hacés con '{label}'?", list(_MCP_ACTIONS)),
            )
            return
        self._mode_data.pop(chat_id, None)
        await self._mcp_emit(chat_id)
        await self.send_message(chat_id, f"Servidor MCP '{label}' eliminado.")

    async def _mcp_emit(self, chat_id: int) -> None:
        """Emit the MCP refresh event for the open UI panel.

        Args:
            chat_id: Telegram chat id.
        """
        try:
            from backend.event_bus import event_bus

            await event_bus.emit({
                "type": "telegram_command",
                "command": "mcp",
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)

    async def _cmd_rag(self, chat_id: int) -> None:
        """Answer ``/rag``: list RAG collections.

        Args:
            chat_id: Telegram chat id.
        """
        try:
            from backend.routes.agent_items import list_knowledge_collections

            payload = _payload(await list_knowledge_collections())
        except Exception as exc:
            logger.warning("No se pudo listar RAG: %s", exc)
            await self.send_message(chat_id, "No se pudieron listar las colecciones RAG.")
            return
        collections = payload.get("collections") or payload.get("knowledge") or []
        if not collections:
            await self.send_message(chat_id, "No hay colecciones RAG.")
            return
        lines = ["Colecciones RAG:"]
        for c in collections:
            name = c.get("name") if isinstance(c, dict) else str(c)
            lines.append(f"- {name}")
        await self.send_message(chat_id, "\n".join(lines))

    async def _cmd_notificaciones(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/notificaciones``: list bell notifications or mark read.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"leer"`` to mark all as read.
        """
        try:
            from backend.routes.notifications import get_notifications, read_notifications

            if (arg or "").strip().lower() == "leer":
                resp = await read_notifications()
                status = getattr(resp, "status_code", 200)
                if status != 200:
                    await self.send_message(chat_id, "No se pudieron marcar las notificaciones.")
                    return
                try:
                    from backend.event_bus import event_bus

                    await event_bus.emit({
                        "type": "telegram_command",
                        "command": "notificaciones",
                        "chat_id": chat_id,
                    })
                except Exception as exc:
                    logger.warning("No se pudo emitir telegram_command: %s", exc)
                await self.send_message(chat_id, "Notificaciones marcadas como leídas.")
                return
            resp = await get_notifications()
            payload = _payload(resp)
        except Exception as exc:
            logger.warning("No se pudieron leer notificaciones: %s", exc)
            await self.send_message(chat_id, "No se pudieron leer las notificaciones.")
            return
        items = payload.get("notifications") or []
        if not items:
            await self.send_message(chat_id, "Sin notificaciones.")
            return
        lines = ["Notificaciones:"]
        for n in items[:15]:
            mark = "●" if not n.get("read") else "○"
            lines.append(f"{mark} [{n.get('id')}] {n.get('title') or n.get('workflow_name') or '?'} ({n.get('status') or '?'})")
        lines.append("Usá /notificaciones leer para marcarlas como leídas.")
        await self.send_message(chat_id, "\n".join(lines))

    async def _cmd_metricas(self, chat_id: int) -> None:
        """Answer ``/metricas``: show billing statistics as plain text.

        Numbers reuse the web UI format (MetricsModal.tsx ``formatNumber``
        with ``toLocaleString("es-AR")`` for counts and ``$`` + ``toFixed(2)``
        for costs).

        Args:
            chat_id: Telegram chat id.
        """
        try:
            from backend.routes.billing import get_billing_statistics

            result = await get_billing_statistics()
        except Exception as exc:
            logger.warning("No se pudieron leer métricas: %s", exc)
            await self.send_message(chat_id, "No se pudieron leer las métricas.")
            return
        try:
            data = (result.get("data") if isinstance(result, dict) else {}) or {}
            if not isinstance(data, dict):
                data = {}
            totals = data.get("totals") or {}
            if not isinstance(totals, dict):
                totals = {}
            lines = [
                "Métricas:",
                f"Solicitudes: {format_int_es(totals.get('requests', 0))}",
                f"Tokens: {format_int_es(totals.get('total_tokens', 0))}",
                f"Costo: {format_usd(totals.get('cost', 0))}",
            ]
            by_provider = data.get("by_provider") or []
            if not isinstance(by_provider, list):
                by_provider = []
            for p in by_provider:
                if not isinstance(p, dict):
                    continue
                provider = p.get("provider") or "?"
                lines.append(f"- {provider}: {format_int_es(p.get('total_tokens', 0))} tokens, {format_usd(p.get('cost', 0))}")
            await self.send_message(chat_id, "\n".join(lines))
        except Exception as exc:
            logger.warning("No se pudieron mostrar métricas: %s", exc)
            await self.send_message(chat_id, "No se pudieron leer las métricas.")
