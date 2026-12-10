"""Settable settings commands: parameters, router, decision, verbose, limit."""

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


_PARAM_FIELDS = ("temperature", "top_p", "reasoning", "budget_tokens", "response_format")


class SettingsCommandsMixin:
    """``/parametros``, ``/router``, ``/decision``, ``/verbose`` and ``/limite``."""

    async def _cmd_parametros(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/parametros``: show or set advanced model parameters.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"<campo>=<valor>"``; when None the current
                parameters are shown.
        """
        try:
            from backend.routes.config.parameters import get_parameters

            payload = _payload(await get_parameters())
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudieron leer parámetros: {exc}")
            return
        if not arg:
            data = payload.get("data") or payload
            await self.send_message(chat_id, f"Parámetros: {json.dumps(data, ensure_ascii=False)[:1500]}")
            return
        field, _, value = arg.partition("=")
        field, value = field.strip(), value.strip()
        if field not in _PARAM_FIELDS:
            await self.send_message(chat_id, f"Campo inválido. Usá: {', '.join(_PARAM_FIELDS)}.")
            return
        current = payload.get("data") or payload
        model = current.get("model")
        provider = current.get("provider")
        if not model or not provider:
            await self.send_message(chat_id, "No hay modelo seleccionado.")
            return
        parsed: object = value
        if field in ("temperature", "top_p"):
            try:
                parsed = float(value)
            except ValueError:
                await self.send_message(chat_id, f"Valor inválido para {field}.")
                return
        if field == "budget_tokens":
            try:
                parsed = int(value)
            except ValueError:
                await self.send_message(chat_id, f"Valor inválido para {field}.")
                return
        try:
            from backend.routes.config.models import select_model

            result = _payload(await select_model({"model": model, "provider": provider, field: parsed}))
        except Exception as exc:
            logger.warning("No se pudo guardar el parámetro: %s", exc)
            await self.send_message(chat_id, f"No se pudo guardar el parámetro: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo guardar el parámetro.")
            return
        await self.send_message(chat_id, f"Parámetro {field} = {value}.")

    async def _cmd_router(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/router``: show or set the global router selection.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"<campo>=<n1,n2>"``; when None the current
                selection is shown.
        """
        try:
            from backend.routes.config.router_config import RouterSelection, get_router, put_router

            payload = _payload(await get_router())
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo leer router: {exc}")
            return
        if not arg:
            await self.send_message(chat_id, f"Router: {json.dumps(payload, ensure_ascii=False)[:1500]}")
            return
        field, _, names = arg.partition("=")
        field = field.strip().lower()
        if field not in ("agentes", "tools", "skills", "rag"):
            await self.send_message(chat_id, "Campo inválido. Usá: agentes, tools, skills, rag.")
            return
        wanted = [n.strip() for n in names.split(",") if n.strip()]
        selection = dict(payload.get("selection") or {})
        for key in ("agentes", "tools", "skills", "rag"):
            selection.setdefault(key, [])
        selection[field] = wanted
        try:
            result = _payload(await put_router(RouterSelection(**selection)))
        except Exception as exc:
            logger.warning("No se pudo guardar router: %s", exc)
            await self.send_message(chat_id, f"No se pudo guardar router: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo guardar router.")
            return
        await self.send_message(chat_id, f"Router {field} = {', '.join(wanted) if wanted else '—'}.")

    async def _cmd_decision(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/decision``: show, select or enable the decision model.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"on"``, ``"off"`` or ``"<proveedor>/<modelo>"``;
                when None the current decision model is shown.
        """
        try:
            from backend.routes.config.decision import (
                list_decision_models,
                select_decision_model,
                set_decision_enabled,
            )

            payload = _payload(await list_decision_models())
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo leer decision: {exc}")
            return
        if not arg:
            await self.send_message(chat_id, f"Decision: {json.dumps(payload, ensure_ascii=False)[:1500]}")
            return
        choice = arg.strip().lower()
        if choice in ("on", "off", "encender", "apagar"):
            enabled = choice in ("on", "encender")
            try:
                result = _payload(await set_decision_enabled({"enabled": enabled}))
            except Exception as exc:
                await self.send_message(chat_id, f"No se pudo cambiar decision: {exc}")
                return
            if result.get("status") != "success":
                await self.send_message(chat_id, result.get("message") or "No se pudo cambiar decision.")
                return
            await self.send_message(chat_id, f"Modelo de decisión {'activado' if enabled else 'desactivado'}.")
            return
        if "/" not in arg:
            await self.send_message(chat_id, "Formato: /decision <proveedor>/<modelo> o /decision on|off.")
            return
        provider, _, model = arg.partition("/")
        try:
            result = _payload(await select_decision_model({"model": model.strip(), "provider": provider.strip()}))
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo seleccionar decision: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo seleccionar decision.")
            return
        await self.send_message(chat_id, f"Modelo de decisión: {model.strip()} ({provider.strip()}).")

    async def _cmd_verbose(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/verbose``: show or toggle verbose mode.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"on"`` or ``"off"``; when None the state is shown.
        """
        try:
            from backend.routes.config.runtime import get_verbose_mode, set_verbose_mode

            payload = _payload(await get_verbose_mode())
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo leer verbose: {exc}")
            return
        if not arg:
            state = payload.get("verbose_mode")
            await self.send_message(chat_id, f"Verbose: {'on' if state else 'off'}.")
            return
        choice = arg.strip().lower()
        if choice not in ("on", "off"):
            await self.send_message(chat_id, "Usá: /verbose on|off.")
            return
        try:
            result = _payload(await set_verbose_mode({"verbose_mode": choice == "on"}))
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo cambiar verbose: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo cambiar verbose.")
            return
        await self.send_message(chat_id, f"Verbose {choice}.")

    async def _cmd_limite(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/limite``: show or set the context turn limit.

        Args:
            chat_id: Telegram chat id.
            arg: Optional turn count (``-1`` = all); when None the limit
                is shown.
        """
        try:
            from backend.routes.config.runtime import get_context_window, set_context_window

            payload = _payload(await get_context_window())
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo leer el límite: {exc}")
            return
        if not arg:
            await self.send_message(chat_id, f"Límite de turnos: {payload.get('max_turns')}.")
            return
        try:
            max_turns = int(arg.strip())
        except ValueError:
            await self.send_message(chat_id, "Usá: /limite <número> (-1 = todo).")
            return
        try:
            result = _payload(await set_context_window({"max_turns": max_turns}))
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo cambiar el límite: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo cambiar el límite.")
            return
        await self.send_message(chat_id, f"Límite de turnos: {max_turns}.")
