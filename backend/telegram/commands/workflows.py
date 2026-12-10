"""Workflow commands: list, run, cancel, history and delete."""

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


class WorkflowCommandsMixin:
    """``/workflows`` and ``/workflow``."""

    async def _cmd_workflows(self, chat_id: int) -> None:
        """Answer ``/workflows``: list workflows with their state.

        Args:
            chat_id: Telegram chat id.
        """
        try:
            from backend.routes.workflows import list_workflows_with_state

            payload = _payload(await list_workflows_with_state())
        except Exception as exc:
            logger.warning("No se pudieron listar workflows: %s", exc)
            await self.send_message(chat_id, "No se pudieron listar workflows.")
            return
        workflows = payload.get("workflows") or []
        if not workflows:
            await self.send_message(chat_id, "No hay workflows.")
            return
        lines = ["Workflows:"]
        for w in workflows:
            name = w.get("name") or "?"
            state = "corriendo" if w.get("running") else "detenido"
            last = w.get("last_run") or {}
            last_status = last.get("status")
            extra = f" (última: {last_status})" if last_status else ""
            lines.append(f"- {name} [{state}]{extra}")
        lines.append("Usá /workflow <nombre> para verlo y ejecutarlo.")
        await self.send_message(chat_id, "\n".join(lines))

    async def _cmd_workflow(self, chat_id: int, name: str | None = None) -> None:
        """Answer ``/workflow``: show one workflow and offer actions.

        Args:
            chat_id: Telegram chat id.
            name: Workflow name; when None the bot asks for it.
        """
        if not name:
            self._awaiting[chat_id] = "workflow_nombre"
            await self.send_message(chat_id, "¿Qué workflow? (respondé con el nombre o 'cancelar')")
            return
        await self._show_workflow(chat_id, name.strip())

    async def _show_workflow(self, chat_id: int, name: str) -> None:
        """Show a workflow detail and ask for an action.

        Args:
            chat_id: Telegram chat id.
            name: Workflow name.
        """
        try:
            from backend.routes.workflows import list_workflow_runs, list_workflows_with_state

            payload = _payload(await list_workflows_with_state())
        except Exception as exc:
            logger.warning("No se pudo leer el workflow: %s", exc)
            await self.send_message(chat_id, "No se pudo leer el workflow.")
            return
        workflows = payload.get("workflows") or []
        wf = next((w for w in workflows if (w.get("name") or "") == name), None)
        if wf is None:
            await self.send_message(chat_id, f"No encontré el workflow '{name}'.")
            return
        try:
            runs_payload = _payload(await list_workflow_runs(name=name, limit=3))
        except Exception:
            runs_payload = {}
        runs = runs_payload.get("runs") or []
        lines = [
            f"Workflow: {name}",
            f"Descripción: {wf.get('description') or '—'}",
            f"Estado: {'corriendo' if wf.get('running') else 'detenido'}",
        ]
        for r in runs:
            lines.append(f"- run {r.get('id')}: {r.get('status')} ({r.get('started_at') or '?'})")
        lines.append("¿Qué hago? (ejecutar, cancelar, historial, eliminar, o 'cancelar')")
        self._mode_data[chat_id] = {"workflow_name": name}
        self._awaiting[chat_id] = "workflow_accion"
        await self.send_message(chat_id, "\n".join(lines))

    async def _process_workflow_nombre(self, chat_id: int, text: str) -> None:
        """Process the workflow name answer.

        Args:
            chat_id: Telegram chat id.
            text: Workflow name.
        """
        await self._show_workflow(chat_id, text.strip())

    async def _process_workflow_accion(self, chat_id: int, text: str) -> None:
        """Process the workflow action answer.

        Args:
            chat_id: Telegram chat id.
            text: One of ejecutar, cancelar, historial or eliminar.
        """
        pending = self._mode_data.get(chat_id, {}) if isinstance(self._mode_data.get(chat_id), dict) else {}
        name = pending.get("workflow_name")
        if not name:
            await self.send_message(chat_id, "Flujo inválido, empezá de nuevo con /workflow.")
            return
        action = text.strip().lower()
        if action == "ejecutar":
            self._mode_data.pop(chat_id, None)
            await self._workflow_run(chat_id, name)
        elif action == "cancelar":
            self._mode_data.pop(chat_id, None)
            await self._workflow_cancel(chat_id, name)
        elif action == "historial":
            self._mode_data.pop(chat_id, None)
            await self._workflow_history(chat_id, name)
        elif action == "eliminar":
            self._awaiting[chat_id] = "workflow_eliminar"
            await self.send_message(chat_id, f"¿Eliminar el workflow '{name}'? (sí/no)")
        else:
            await self.send_message(chat_id, "Acción inválida: ejecutar, cancelar, historial o eliminar.")

    async def _workflow_run(self, chat_id: int, name: str) -> None:
        """Start a workflow run in the background.

        Args:
            chat_id: Telegram chat id.
            name: Workflow name.
        """
        try:
            from backend.routes.workflows import run_workflow

            payload = _payload(await run_workflow(name))
        except Exception as exc:
            logger.warning("No se pudo ejecutar el workflow: %s", exc)
            await self.send_message(chat_id, f"No se pudo ejecutar '{name}'.")
            return
        if payload.get("status") != "success":
            await self.send_message(chat_id, payload.get("message") or f"No se pudo ejecutar '{name}'.")
            return
        data = payload.get("data") or {}
        await self.send_message(chat_id, f"Workflow '{name}' en ejecución (run {data.get('run_id') or '?'}). Te aviso cuando termine.")

    async def _workflow_cancel(self, chat_id: int, name: str) -> None:
        """Cancel the running execution of a workflow.

        Args:
            chat_id: Telegram chat id.
            name: Workflow name.
        """
        try:
            from backend.routes.workflows import cancel_workflow_run, list_workflows_with_state

            payload = _payload(await list_workflows_with_state())
        except Exception as exc:
            logger.warning("No se pudo leer el workflow: %s", exc)
            await self.send_message(chat_id, "No se pudo leer el workflow.")
            return
        workflows = payload.get("workflows") or []
        wf = next((w for w in workflows if (w.get("name") or "") == name), None)
        run_id = (wf or {}).get("run_id")
        if not run_id:
            await self.send_message(chat_id, f"El workflow '{name}' no está corriendo.")
            return
        try:
            result = _payload(await cancel_workflow_run(str(run_id)))
        except Exception as exc:
            logger.warning("No se pudo cancelar la ejecución: %s", exc)
            await self.send_message(chat_id, "No se pudo cancelar la ejecución.")
            return
        if result.get("status") != "success":
            await self.send_message(chat_id, result.get("message") or "No se pudo cancelar la ejecución.")
            return
        await self.send_message(chat_id, f"Ejecución de '{name}' cancelada.")

    async def _workflow_history(self, chat_id: int, name: str) -> None:
        """Show the recent runs of a workflow as plain text.

        Args:
            chat_id: Telegram chat id.
            name: Workflow name.
        """
        try:
            from backend.routes.workflows import list_workflow_runs

            payload = _payload(await list_workflow_runs(name=name, limit=10))
        except Exception as exc:
            logger.warning("No se pudo leer el historial: %s", exc)
            await self.send_message(chat_id, "No se pudo leer el historial.")
            return
        runs = payload.get("runs") or []
        if not runs:
            await self.send_message(chat_id, f"Sin ejecuciones para '{name}'.")
            return
        lines = [f"Historial de '{name}':"]
        for r in runs:
            lines.append(f"- {r.get('id')}: {r.get('status')} ({r.get('started_at') or '?'})")
        await self.send_message(chat_id, "\n".join(lines))

    async def _process_workflow_eliminar(self, chat_id: int, text: str) -> None:
        """Process the delete confirmation answer.

        Args:
            chat_id: Telegram chat id.
            text: Confirmation (sí/no).
        """
        pending = self._mode_data.pop(chat_id, {}) if isinstance(self._mode_data.get(chat_id), dict) else {}
        name = pending.get("workflow_name")
        if not name:
            await self.send_message(chat_id, "Flujo inválido, empezá de nuevo con /workflow.")
            return
        if text.strip().lower() not in ("sí", "si", "s", "yes"):
            await self.send_message(chat_id, "Eliminación cancelada.")
            return
        try:
            from backend.routes.workflows import delete_workflow

            payload = _payload(await delete_workflow(name))
        except Exception as exc:
            logger.warning("No se pudo eliminar el workflow: %s", exc)
            await self.send_message(chat_id, f"No se pudo eliminar '{name}'.")
            return
        if payload.get("status") != "success":
            await self.send_message(chat_id, payload.get("message") or f"No se pudo eliminar '{name}'.")
            return
        await self.send_message(chat_id, f"Workflow '{name}' eliminado.")
