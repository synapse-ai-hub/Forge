"""Settable settings commands: parameters, router, decision, verbose, limit, summary."""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)


def _payload(resp: object) -> dict:
    """Decode a route JSONResponse body as a dict.

    Args:
        resp: The route response (dict or JSONResponse).

    Returns:
        The decoded payload, or an empty dict when undecodable.
    """
    if isinstance(resp, dict):
        return resp
    try:
        body = resp.body.decode("utf-8") if hasattr(resp, "body") else ""
        data = json.loads(body) if body else {}
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Error decoding route payload: %s", exc)
        return {}


_PARAM_FIELDS = ("temperature", "top_p", "reasoning", "budget_tokens", "response_format")


async def _emit_config_changed() -> None:
    """Broadcast the existing ``model_changed`` event after a global change.

    The frontend already translates it into a ``model-changed`` window
    event that refreshes the config panel, the gauge and the capabilities
    (same path used when ``select_model`` succeeds).

    Returns:
        Nothing.
    """
    try:
        from backend.event_bus import event_bus

        await event_bus.emit({"type": "model_changed"})
    except Exception as exc:
        logger.warning("No se pudo emitir model_changed: %s", exc)


class SettingsCommandsMixin:
    """``/parametros``, ``/router``, ``/decision``, ``/verbose``, ``/limite`` and ``/resumen``."""

    async def _cmd_parametros(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/parametros``: show or set the session model parameters.

        Same storage as the UI config panel: ``model.parameters`` of the
        active session, persisted with ``PUT /api/sessions/{id}/config``
        via ``update_session_config``.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"<campo>=<valor>"``; when None the current
                session parameters are shown.

        Returns:
            Nothing.
        """
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        if sid:
            self._clear_pending(chat_id)
            try:
                cfg = read_chat_config(sid, None)
            except Exception as exc:
                logger.warning("No se pudo leer chat_config: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
                return
        else:
            try:
                cfg = self._pending_config(chat_id)
            except Exception as exc:
                logger.warning("No se pudo leer el pendiente: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración.")
                return
        if not arg:
            params = cfg.model.parameters.model_dump(mode="json")
            message = (
                f"Parámetros ({cfg.model.model} / {cfg.model.provider}): "
                f"{json.dumps(params, ensure_ascii=False)[:1500]}"
            )
            if not sid:
                message += "\nSin sesión activa: se guardan y se aplican al crear la sesión con el primer mensaje."
            await self.send_message(chat_id, message)
            return
        field, _, value = arg.partition("=")
        field, value = field.strip(), value.strip()
        if field not in _PARAM_FIELDS:
            await self.send_message(chat_id, f"Campo inválido. Usá: {', '.join(_PARAM_FIELDS)}.")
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
            setattr(cfg.model.parameters, field, parsed)
        except Exception as exc:
            logger.warning("No se pudo asignar el parámetro: %s", exc)
            await self.send_message(chat_id, f"Valor inválido para {field}.")
            return
        if not sid:
            self._save_pending(chat_id, cfg)
            await self._emit_pending(chat_id)
            await self.send_message(
                chat_id,
                f"Parámetro {field} = {value} guardado sin sesión. "
                "Se aplicará al crear la sesión con el primer mensaje.",
            )
            return
        try:
            from backend.routes.sessions import update_session_config

            result = _payload(await update_session_config(sid, cfg))
        except Exception as exc:
            logger.warning("No se pudo guardar el parámetro: %s", exc)
            await self.send_message(chat_id, f"No se pudo guardar el parámetro: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo guardar el parámetro.")
            return
        try:
            from backend.event_bus import event_bus

            await event_bus.emit({
                "type": "telegram_command",
                "command": "parametros",
                "session_id": sid,
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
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
        await _emit_config_changed()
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
            await _emit_config_changed()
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
        await _emit_config_changed()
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
        try:
            from backend.event_bus import event_bus

            await event_bus.emit({
                "type": "telegram_command",
                "command": "verbose",
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
        await self.send_message(chat_id, f"Verbose {choice}.")

    async def _cmd_limite(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/limite``: show or set the context turn limit.

        Same as the web UI: the per-session ``context_window.max_turns``
        of the active session, persisted with ``PUT
        /api/sessions/{id}/config``.

        Args:
            chat_id: Telegram chat id.
            arg: Optional turn count (``-1`` = all); when None the limit
                is shown.
        """
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        if sid:
            self._clear_pending(chat_id)
            try:
                cfg = read_chat_config(sid, None)
            except Exception as exc:
                logger.warning("No se pudo leer chat_config: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
                return
        else:
            try:
                cfg = self._pending_config(chat_id)
            except Exception as exc:
                logger.warning("No se pudo leer el pendiente: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración.")
                return
        if not arg:
            message = f"Límite de turnos: {cfg.context_window.max_turns}."
            if not sid:
                message += " Sin sesión activa: se guarda y se aplica al crear la sesión con el primer mensaje."
            await self.send_message(chat_id, message)
            return
        try:
            max_turns = int(arg.strip())
        except ValueError:
            await self.send_message(chat_id, "Usá: /limite <número> (-1 = todo).")
            return
        if max_turns == 0 or max_turns < -1:
            await self.send_message(chat_id, "Usá: /limite <número> (-1 = todo).")
            return
        cfg.context_window.max_turns = max_turns
        if not sid:
            self._save_pending(chat_id, cfg)
            await self._emit_pending(chat_id)
            await self.send_message(
                chat_id,
                f"Límite de turnos guardado sin sesión: {max_turns}. "
                "Se aplicará al crear la sesión con el primer mensaje.",
            )
            return
        try:
            from backend.routes.sessions import update_session_config

            result = _payload(await update_session_config(sid, cfg))
        except Exception as exc:
            await self.send_message(chat_id, f"No se pudo cambiar el límite: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo cambiar el límite.")
            return
        try:
            from backend.event_bus import event_bus

            await event_bus.emit({
                "type": "telegram_command",
                "command": "limite",
                "session_id": sid,
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
        await self.send_message(chat_id, f"Límite de turnos: {max_turns}.")

    async def _cmd_resumen(self, chat_id: int, arg: str | None = None) -> None:
        """Answer ``/resumen``: show or set the conversation summary config.

        Same as the web UI: the per-session ``context_window.summary_mode``
        and ``context_window.summary_percent`` of the active session,
        persisted with ``PUT /api/sessions/{id}/config``.

        Args:
            chat_id: Telegram chat id.
            arg: Optional ``"auto"``, ``"manual"`` or a percent between
                30 and 70; when None the summary config is shown.
        """
        from backend.agent.utils.chat_helpers import read_chat_config

        sid = self._active_session(chat_id)
        if sid:
            self._clear_pending(chat_id)
            try:
                cfg = read_chat_config(sid, None)
            except Exception as exc:
                logger.warning("No se pudo leer chat_config: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración de la sesión.")
                return
        else:
            try:
                cfg = self._pending_config(chat_id)
            except Exception as exc:
                logger.warning("No se pudo leer el pendiente: %s", exc)
                await self.send_message(chat_id, "No se pudo leer la configuración.")
                return
        if not arg:
            message = (
                f"Resumen: {cfg.context_window.summary_mode}. "
                f"Porcentaje: {cfg.context_window.summary_percent}%."
            )
            if not sid:
                message += " Sin sesión activa: se guarda y se aplica al crear la sesión con el primer mensaje."
            await self.send_message(chat_id, message)
            return
        choice = arg.strip().lower()
        percent: int | None = None
        if choice in ("auto", "manual"):
            cfg.context_window.summary_mode = choice
        else:
            try:
                percent = int(choice)
            except ValueError:
                await self.send_message(chat_id, "Usá: /resumen auto|manual|<porcentaje entre 30 y 70>.")
                return
            if percent < 30 or percent > 70:
                await self.send_message(chat_id, "Usá: /resumen auto|manual|<porcentaje entre 30 y 70>.")
                return
            cfg.context_window.summary_percent = percent
        if not sid:
            self._save_pending(chat_id, cfg)
            await self._emit_pending(chat_id)
            if percent is not None:
                await self.send_message(
                    chat_id,
                    f"Porcentaje de resumen guardado sin sesión: {percent}%. "
                    "Se aplicará al crear la sesión con el primer mensaje.",
                )
            else:
                await self.send_message(
                    chat_id,
                    f"Resumen guardado sin sesión: {choice}. "
                    "Se aplicará al crear la sesión con el primer mensaje.",
                )
            return
        try:
            from backend.routes.sessions import update_session_config

            result = _payload(await update_session_config(sid, cfg))
        except Exception as exc:
            logger.warning("No se pudo guardar el resumen: %s", exc)
            await self.send_message(chat_id, f"No se pudo guardar el resumen: {exc}")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo guardar el resumen.")
            return
        try:
            from backend.event_bus import event_bus

            await event_bus.emit({
                "type": "telegram_command",
                "command": "resumen",
                "session_id": sid,
                "chat_id": chat_id,
            })
        except Exception as exc:
            logger.warning("No se pudo emitir telegram_command: %s", exc)
        if percent is not None:
            await self.send_message(chat_id, f"Porcentaje de resumen: {percent}%.")
        else:
            await self.send_message(chat_id, f"Resumen: {choice}.")
