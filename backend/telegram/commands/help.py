"""Help command."""

from __future__ import annotations



class HelpCommandsMixin:
    """``/ayuda``."""

    async def _cmd_ayuda(self, chat_id: int) -> None:
        """Answer ``/ayuda``: list the available commands.

        Args:
            chat_id: Telegram chat id.
        """
        help_text = (
            "Comandos:\n"
            "/sesiones - Listar sesiones\n"
            "/usar - Cambiar a una sesión\n"
            "/cancelar - Cancelar comando en espera (o 'c')\n"
            "/nueva - Crear chat nuevo\n"
            "/actual - Mostrar sesión actual\n"
            "/agente - Cambiar destino (router o agente)\n"
            "/recursos - Ver/cambiar skills, tools, agentes y RAG del turno\n"
            "/workflows - Listar workflows\n"
            "/workflow - Ver y ejecutar un workflow\n"
            "/contexto - Ver uso de ventana de contexto\n"
            "/borrar - Borrar un chat\n"
            "/renombrar - Renombrar la sesión activa\n"
            "/detener - Detener tarea en curso\n"
            "/proveedor - Cambiar proveedor\n"
            "/modelo - Cambiar modelo\n"
            "/parametros - Ver o cambiar parámetros (campo=valor)\n"
            "/router - Ver o cambiar selección del router\n"
            "/decision - Ver, elegir u on/off del modelo de decisión\n"
            "/verbose - Ver o cambiar verbose (on|off)\n"
            "/limite - Ver o cambiar límite de turnos\n"
            "/feedback - Calificar respuesta (up|down [turno])\n"
            "/exportar - Exportar conversación como archivo\n"
            "/historial - Ver últimos turnos\n"
            "/mcp - Listar servidores MCP\n"
            "/rag - Listar colecciones RAG\n"
            "/notificaciones - Ver notificaciones (leer para marcar leídas)\n"
            "/metricas - Ver métricas de uso\n"
            "/uso - Ver uso por proveedor/modelo\n"
            "/facturacion - Ver/configurar límites de gasto\n"
            "/skills - Ver skills (dev)\n"
            "/tools - Ver tools (dev)\n"
            "/agentes - Ver agentes (dev)\n"
            "/crear - Crear skill, tool, agente, MCP o RAG (dev)\n"
            "/archivo - Enviar un archivo por path\n"
            "/agenda - Ver tareas programadas\n"
            "/agendar - Crear una tarea programada\n"
            "/horario - Editar horario de una tarea\n"
            "/eliminar_tarea - Eliminar una tarea programada\n"
            "/ayuda - Mostrar ayuda"
        )
        await self.send_message(chat_id, help_text)
