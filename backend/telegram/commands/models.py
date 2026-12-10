"""Provider and model commands."""

from __future__ import annotations

import asyncio
import logging

from backend.event_bus import event_bus

logger = logging.getLogger(__name__)

class ModelCommandsMixin:
    """``/proveedor`` and ``/modelo``."""

    async def _cmd_proveedor(self, chat_id: int, provider: str | None = None) -> None:
        """Answer ``/proveedor``: select the provider via the real endpoint.

        Args:
            chat_id: Telegram chat id.
            provider: Provider to select; when None the bot asks for it.
        """
        from backend.instances import session_manager as _sm

        cached = _sm.get_providers() if _sm is not None else []
        valid = [p["provider"] for p in cached] or ["LOCAL"]
        if not provider:
            self._awaiting[chat_id] = "proveedor"
            await self.send_message(chat_id, f"¿Qué proveedor? ({', '.join(valid)}, o 'cancelar')")
            return
        provider = provider.strip()
        exact = next((v for v in valid if v == provider), None)
        if exact is None:
            exact = next((v for v in valid if v.lower() == provider.lower()), None)
        if exact is None:
            await self.send_message(chat_id, f"Proveedor inválido. Usá {', '.join(valid)}.")
            return
        self._mode_data[chat_id] = {"provider": exact}
        await self._cmd_modelo(chat_id, None, provider_override=exact)

    async def _cmd_modelo(self, chat_id: int, model: str | None = None, provider_override: str | None = None) -> None:
        """Answer ``/modelo``: select the model via the real endpoint.

        Args:
            chat_id: Telegram chat id.
            model: Model to select; when None the bot asks for it.
            provider_override: Provider from ``/proveedor`` flow, if any.
        """
        from backend.instances import session_manager as _sm

        try:
            from backend.instances import agent
            provider = (provider_override or agent.provider or "LOCAL").strip()
        except Exception:
            provider = (provider_override or "LOCAL").strip()
        cached = _sm.get_providers() if _sm is not None else []
        entry = next((p for p in cached if p["provider"] == provider), None)
        models = list(entry.get("models", [])) if entry else []
        if not models:
            await self.send_message(chat_id, "No hay modelos disponibles.")
            return
        if not model:
            self._awaiting[chat_id] = "modelo"
            if provider_override:
                self._mode_data[chat_id] = {"provider": provider_override}
            lines = ["¿Qué modelo? (respondé con el número o 'cancelar')"]
            for i, m in enumerate(models, 1):
                lines.append(f"{i}. {m}")
            await self.send_message(chat_id, "\n".join(lines))
            return
        try:
            idx = int(model) - 1
            selected = models[idx] if 0 <= idx < len(models) else None
        except (ValueError, TypeError):
            selected = model if model in models else None
        if not selected:
            await self.send_message(chat_id, f"No encontré el modelo '{model}'.")
            return
        pending = self._mode_data.pop(chat_id, {}) if isinstance(self._mode_data.get(chat_id), dict) else {}
        effective_provider = (provider_override or pending.get("provider") or provider).strip()
        try:
            from backend.routes.config.models import select_model

            resp = await select_model({"model": selected, "provider": effective_provider})
            body = resp.body.decode("utf-8") if hasattr(resp, "body") else ""
            import json as _json

            payload = _json.loads(body) if body else {}
            if resp.status_code != 200 or payload.get("status") != "success":
                await self.send_message(chat_id, payload.get("message") or "No se pudo cambiar el modelo.")
                return
        except Exception as exc:
            logger.warning("No se pudo cambiar el modelo: %s", exc)
            await self.send_message(chat_id, f"No se pudo cambiar el modelo: {exc}")
            return
        await self.send_message(chat_id, f"Modelo cambiado a {selected} ({effective_provider}).")
