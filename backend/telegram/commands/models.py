"""Provider and model commands."""

from __future__ import annotations

import logging

from backend.event_bus import event_bus
from backend.telegram.commands.selection import numbered, pick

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

class ModelCommandsMixin:
    """``/proveedor`` and ``/modelo``."""

    async def _cmd_proveedor(self, chat_id: int, provider: str | None = None) -> None:
        """Answer ``/proveedor``: select the provider via the real endpoint.

        Args:
            chat_id: Telegram chat id.
            provider: Provider to select; when None the bot asks for it.
        """
        from backend.instances import session_manager as _sm

        try:
            cached = _sm.get_providers() if _sm is not None else []
            valid = [str(p.get("provider")) for p in (cached or []) if isinstance(p, dict) and p.get("provider")]
            valid = valid or ["LOCAL"]
        except Exception as exc:
            logger.warning("No se pudieron listar proveedores: %s", exc)
            await self.send_message(chat_id, "No se pudieron listar los proveedores.")
            return
        if not provider:
            self._awaiting[chat_id] = "proveedor"
            question = numbered("¿Qué proveedor?", valid)
            if self._active_session(chat_id) is None:
                question += "\nSin sesión activa: se guarda y se aplica al crear la sesión con el primer mensaje."
            await self.send_message(chat_id, question)
            return
        provider = provider.strip()
        exact = pick(provider, valid)
        if exact is None:
            self._awaiting[chat_id] = "proveedor"
            await self.send_message(
                chat_id, f"Proveedor inválido.\n" + numbered("¿Qué proveedor?", valid)
            )
            return
        self._mode_data[chat_id] = {"provider": exact, "origin": "proveedor"}
        await self._cmd_modelo(chat_id, None, provider_override=exact)

    async def _cmd_modelo(self, chat_id: int, model: str | None = None, provider_override: str | None = None) -> None:
        """Answer ``/modelo``: select the model of the active session.

        Same storage as the UI config panel: ``model`` (and ``provider``
        when the call comes from the ``/proveedor`` flow) of the active
        session, persisted with ``PUT /api/sessions/{id}/config`` via
        ``update_session_config``. The session parameters are preserved.

        Args:
            chat_id: Telegram chat id.
            model: Model to select; when None the bot asks for it.
            provider_override: Provider from ``/proveedor`` flow, if any.
        """
        from backend.instances import session_manager as _sm

        sid = self._active_session(chat_id)
        saved = self._mode_data.get(chat_id)
        saved_provider = saved.get("provider") if isinstance(saved, dict) else None
        saved_origin = saved.get("origin") if isinstance(saved, dict) else None
        if sid:
            try:
                from backend.agent.utils.chat_helpers import read_chat_config

                session_provider = read_chat_config(sid, None).model.provider
            except Exception as exc:
                logger.warning("No se pudo leer chat_config: %s", exc)
                self._mode_data.pop(chat_id, None)
                await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
                return
        else:
            try:
                session_provider = self._pending_config(chat_id).model.provider
            except Exception as exc:
                logger.warning("No se pudo leer el pendiente: %s", exc)
                session_provider = "LOCAL"
        provider = (provider_override or saved_provider or session_provider or "LOCAL").strip()
        try:
            cached = _sm.get_providers() if _sm is not None else []
            entry = next(
                (p for p in (cached or []) if isinstance(p, dict) and p.get("provider") == provider),
                None,
            )
            raw_models = entry.get("models", []) if entry else []
            models = list(raw_models) if raw_models else []
        except Exception as exc:
            logger.warning("No se pudieron listar modelos: %s", exc)
            self._mode_data.pop(chat_id, None)
            await self.send_message(chat_id, "No se pudieron listar los modelos.")
            return
        if not models:
            self._mode_data.pop(chat_id, None)
            await self.send_message(chat_id, "No hay modelos disponibles.")
            return
        if not model:
            self._awaiting[chat_id] = "modelo"
            pending_origin = saved_origin or ("proveedor" if provider_override else None)
            pending: dict[str, str] = {"provider": provider}
            if pending_origin:
                pending["origin"] = pending_origin
            self._mode_data[chat_id] = pending
            question = numbered("¿Qué modelo?", models)
            if not sid:
                question += "\nSin sesión activa: se guarda y se aplica al crear la sesión con el primer mensaje."
            await self.send_message(chat_id, question)
            return
        selected = pick(model.strip(), models)
        if not selected:
            self._awaiting[chat_id] = "modelo"
            await self.send_message(
                chat_id,
                f"No encontré el modelo '{model.strip()}'.\n" + numbered("¿Qué modelo?", models),
            )
            return
        pending_data = self._mode_data.get(chat_id) if isinstance(self._mode_data.get(chat_id), dict) else {}
        effective_provider = (provider_override or pending_data.get("provider") or provider).strip()
        origin = pending_data.get("origin") or ("proveedor" if provider_override else "modelo")
        if not sid:
            try:
                cfg = self._pending_config(chat_id)
                cfg.model.provider = effective_provider
                cfg.model.model = selected
            except Exception as exc:
                logger.warning("No se pudo guardar el modelo pendiente: %s", exc)
                self._mode_data[chat_id] = {"provider": effective_provider, "origin": origin}
                self._awaiting[chat_id] = "modelo"
                await self.send_message(
                    chat_id,
                    f"No se pudo guardar el modelo: {exc} Probá de nuevo.\n"
                    + numbered("¿Qué modelo?", models),
                )
                return
            self._save_pending(chat_id, cfg)
            await self._emit_pending(chat_id)
            self._mode_data.pop(chat_id, None)
            await self.send_message(
                chat_id,
                f"Modelo guardado sin sesión: {selected} ({effective_provider}). "
                "Se aplicará al crear la sesión con el primer mensaje.",
            )
            return
        self._clear_pending(chat_id)
        try:
            from backend.agent.utils.chat_helpers import read_chat_config
            from backend.routes.sessions import update_session_config

            cfg = read_chat_config(sid, None)
            cfg.model.provider = effective_provider
            cfg.model.model = selected
            payload = _route_payload(await update_session_config(sid, cfg))
            if payload.get("status") != "success":
                self._mode_data[chat_id] = {"provider": effective_provider, "origin": origin}
                self._awaiting[chat_id] = "modelo"
                await self.send_message(
                    chat_id,
                    (payload.get("message") or "No se pudo cambiar el modelo.")
                    + " Probá de nuevo.\n" + numbered("¿Qué modelo?", models),
                )
                return
        except Exception as exc:
            logger.warning("No se pudo cambiar el modelo: %s", exc)
            self._mode_data[chat_id] = {"provider": effective_provider, "origin": origin}
            self._awaiting[chat_id] = "modelo"
            await self.send_message(
                chat_id,
                f"No se pudo cambiar el modelo: {exc} Probá de nuevo.\n"
                + numbered("¿Qué modelo?", models),
            )
            return
        self._mode_data.pop(chat_id, None)
        try:
            await event_bus.emit({
                "type": "telegram_command",
                "command": origin,
                "session_id": sid,
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
        await self.send_message(chat_id, f"Modelo cambiado a {selected} ({effective_provider}).")
