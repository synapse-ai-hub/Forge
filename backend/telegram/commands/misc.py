"""Misc commands: MCP, RAG, notifications and metrics as plain text."""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)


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
    except Exception:
        return {}


class MiscCommandsMixin:
    """``/mcp``, ``/rag``, ``/notificaciones`` and ``/metricas``."""

    async def _cmd_mcp(self, chat_id: int) -> None:
        """Answer ``/mcp``: list MCP servers with their status.

        Args:
            chat_id: Telegram chat id.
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
        lines = ["Servidores MCP:"]
        for s in servers:
            label = s.get("label") or s.get("name") or "?"
            status = s.get("status") or ("habilitado" if s.get("enabled") else "deshabilitado")
            lines.append(f"- {label} [{status}]")
        await self.send_message(chat_id, "\n".join(lines))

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
        data = (result.get("data") if isinstance(result, dict) else {}) or {}
        totals = data.get("totals") or {}
        lines = [
            "Métricas:",
            f"Solicitudes: {totals.get('requests', 0)}",
            f"Tokens: {totals.get('total_tokens', 0)}",
            f"Costo: {totals.get('cost', 0)}",
        ]
        for p in data.get("by_provider") or []:
            lines.append(f"- {p.get('provider')}: {p.get('total_tokens', 0)} tokens, {p.get('cost', 0)}")
        await self.send_message(chat_id, "\n".join(lines))
