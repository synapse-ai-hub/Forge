"""Help command."""

from __future__ import annotations


# Single source of truth for ``/ayuda``: every command handled in
# ``backend/telegram/dispatch.py`` ``_handle_command`` in the same order,
# with the same short description. No invented commands.
COMMAND_HELP: tuple[tuple[str, str], ...] = (
    ("/nueva", "Crear chat nuevo"),
    ("/detener", "Detener tarea en curso"),
    ("/sesiones", "Listar sesiones"),
    ("/usar", "Cambiar a una sesión"),
    ("/cancelar", "Cancelar comando en espera (o 'c')"),
    ("/actual", "Mostrar sesión actual"),
    ("/agente", "Cambiar destino (router o agente)"),
    ("/recursos", "Ver/cambiar/sacar skills, tools, agentes y RAG"),
    ("/workflows", "Listar workflows"),
    ("/workflow", "Ver y ejecutar un workflow"),
    ("/contexto", "Ver uso de ventana de contexto"),
    ("/borrar", "Borrar un chat"),
    ("/renombrar", "Renombrar la sesión activa"),
    ("/proveedor", "Cambiar proveedor"),
    ("/modelo", "Cambiar modelo"),
    ("/parametros", "Ver o cambiar parámetros (campo=valor)"),
    ("/router", "Ver o cambiar selección del router"),
    ("/decision", "Ver, elegir u on/off del modelo de decisión"),
    ("/verbose", "Ver o cambiar verbose (on|off)"),
    ("/limite", "Ver o cambiar límite de turnos"),
    ("/resumen", "Ver o cambiar resumen (auto|manual|porcentaje)"),
    ("/feedback", "Calificar respuesta (up|down [turno])"),
    ("/exportar", "Exportar conversación como archivo"),
    ("/historial", "Ver últimos turnos"),
    ("/mcp", "Listar y gestionar servidores MCP (activar/desactivar/eliminar)"),
    ("/rag", "Listar colecciones RAG"),
    ("/notificaciones", "Ver notificaciones (leer para marcar leídas)"),
    ("/metricas", "Ver métricas de uso"),
    ("/skills", "Ver skills (dev)"),
    ("/tools", "Ver tools (dev)"),
    ("/agentes", "Ver agentes (dev)"),
    ("/crear", "Crear skill, tool, agente, MCP o RAG (dev)"),
    ("/archivo", "Enviar un archivo de la sesión por número o nombre"),
    ("/agenda", "Ver tareas programadas"),
    ("/agendar", "Crear una tarea programada"),
    ("/horario", "Editar horario de una tarea"),
    ("/eliminar_tarea", "Eliminar una tarea programada"),
    ("/uso", "Ver uso por proveedor/modelo"),
    ("/facturacion", "Ver/configurar límites de gasto"),
    ("/ayuda", "Mostrar ayuda (también /help)"),
)


class HelpCommandsMixin:
    """``/ayuda``."""

    async def _cmd_ayuda(self, chat_id: int) -> None:
        """Answer ``/ayuda``: list the available commands.

        The text is built from ``COMMAND_HELP``, which mirrors the commands
        effectively handled in ``dispatch.py`` ``_handle_command``.

        Args:
            chat_id: Telegram chat id.
        """
        try:
            lines = ["Comandos:"]
            for command, description in COMMAND_HELP:
                lines.append(f"{command} - {description}")
            lines.append(
                "Sin sesión activa, /recursos /agente /proveedor /modelo /parametros "
                "/limite y /resumen se guardan y se aplican al crear la sesión con el primer mensaje."
            )
            help_text = "\n".join(lines)
        except Exception:
            help_text = "Comandos:\n/ayuda - Mostrar ayuda"
        await self.send_message(chat_id, help_text)
