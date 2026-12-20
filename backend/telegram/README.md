<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png" alt="Synapse" width="150">
</p>

---

<h1 align="center">Bot de Telegram — synapseForge</h1>

---

<h3 align="center">Control remoto de la UI desde Telegram</h3>

---

## Descripción

El bot de Telegram es un espejo exacto de la UI: todo lo que se hace desde Telegram pasa por las mismas rutas reales que usa un humano en la UI, y todo cambio se refleja en la UI sin refrescar.

<p align="center">
  <b>Telegram</b> ➜ <b>Bot (backend/telegram)</b> ➜ <b>Rutas reales /api/*</b> ➜ <b>UI sin refresh (eventos)</b><br>
  <b>Rutas reales</b> ➜ <b>Bot</b> ➜ <b>Telegram</b>
</p>

---

## Configuración

1. **Crear el bot con BotFather** y guardar el token.
2. **Obtener tu chat id**: escribile a `@userinfobot` (o `@getmyid_bot`) y copiá el número de `id`. Alternativa: mandale un mensaje a tu bot y abrí `https://api.telegram.org/bot<TOKEN>/getUpdates`, el `id` está en `message.chat.id`.
3. **Guardar en secrets** (la app los lee del almacén de secrets, no de variables de entorno):
   - `TELEGRAM_BOT_TOKEN`: el token de BotFather.
   - `TELEGRAM_ALLOWED_CHAT_IDS`: tu chat id (varios separados por coma, ej: `123456,789012`). Solo esos chats pueden usar el bot.

---

## Comandos

Respondé con el número o el texto. Si algo falla, se reintenta; con `c` se cancela.

| Comando | Qué hace |
|---|---|
| /nueva | Crear chat nuevo |
| /detener | Detener tarea en curso |
| /sesiones | Listar sesiones |
| /usar | Cambiar a una sesión |
| /cancelar | Cancelar comando en espera (o 'c') |
| /actual | Mostrar sesión actual |
| /agente | Cambiar destino (router o agente) |
| /recursos | Ver/cambiar/sacar skills, tools, agentes y RAG |
| /workflows | Listar workflows |
| /workflow | Ver y ejecutar un workflow |
| /contexto | Ver uso de ventana de contexto |
| /borrar | Borrar un chat |
| /renombrar | Renombrar la sesión activa |
| /proveedor | Cambiar proveedor |
| /modelo | Cambiar modelo |
| /parametros | Ver o cambiar parámetros (campo=valor) |
| /router | Ver o cambiar selección del router |
| /decision | Ver, elegir u on/off del modelo de decisión |
| /verbose | Ver o cambiar verbose (on\|off) |
| /limite | Ver o cambiar límite de turnos |
| /resumen | Ver o cambiar resumen (auto\|manual\|porcentaje) |
| /feedback | Calificar respuesta (up\|down [turno]) |
| /exportar | Exportar conversación como archivo |
| /historial | Ver últimos turnos |
| /mcp | Listar y gestionar servidores MCP (activar/desactivar/eliminar) |
| /rag | Listar colecciones RAG |
| /notificaciones | Ver notificaciones (leer para marcar leídas) |
| /metricas | Ver métricas de uso |
| /skills | Ver skills (dev) |
| /tools | Ver tools (dev) |
| /agentes | Ver agentes (dev) |
| /crear | Crear skill, tool, agente, MCP o RAG (dev) |
| /archivo | Enviar un archivo de la sesión por número o nombre |
| /agenda | Ver tareas programadas |
| /agendar | Crear una tarea programada |
| /horario | Editar horario de una tarea |
| /eliminar_tarea | Eliminar una tarea programada |
| /uso | Ver uso por proveedor/modelo |
| /facturacion | Ver/configurar límites de gasto |
| /ayuda | Mostrar ayuda (también /help) |

Sin sesión activa, `/recursos /agente /proveedor /modelo /parametros`, `/limite` y `/resumen` se guardan y se aplican al crear la sesión con el primer mensaje.

En `/recursos`, si elegís uno que ya está, se saca (como la X de la UI); `0` o `vaciar` deja el campo vacío; `limpiar` vacía todo.

---

## Notas

- Los mensajes largos se parten en bloques (límite de Telegram).
- `/crear`, `/skills`, `/tools` y `/agentes` requieren modo dev.
- La voz se transcribe o se manda como audio nativo según lo que soporte el modelo, igual que en la app.

---
