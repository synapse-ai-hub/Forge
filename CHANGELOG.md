<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png" alt="Logo" width="150">
</p>

---

<h1 align="center">synapseForge — Registro de cambios</h1>

---

## [0.1.25.dev3](https://github.com/synapse-ai-hub/synapseForge/compare/v0.1.25.dev2...v0.1.25.dev3) (2026-12-17)

### Añadido

- Comando `/agent` en el textarea del chat para seleccionar el agente activo (Router o un agente) sin salir de la conversación
- Descarga de conversaciones como Markdown desde la pestaña de sesiones
- Agente nativo `documento` para crear y editar documentos PDF/DOCX con templates Jinja o desde cero ([#64](https://github.com/synapse-ai-hub/synapseForge/pull/64))
- Creador de templates de documentos con interfaz propia y templates como recurso seleccionable por agente y sesión ([#64](https://github.com/synapse-ai-hub/synapseForge/pull/64))

### Corregido

- Modificación de MCPs por agente y sesión, como todos los recursos
- Trazas de tools de escritura
- Extracción de texto de archivos adjuntos
- `task` ya no se muestra en la lista: se agrega solo cuando hay subagentes seleccionados
- Permisos de subagentes
- Cierre de bloques en el chat para todos los proveedores
- Auto-scroll, auto-resize y render de mensajes en `ChatInterface`
- Binario en la descarga de conversaciones como Markdown
- Límites de iteraciones y reintentos del loop de agentes
- Lectura de requirements externo en `synapseForge run`: ahora solo se usa el `requirements.txt` del proyecto

## [0.1.25.dev2](https://github.com/synapse-ai-hub/synapseForge/compare/v0.1.25.dev0...v0.1.25.dev2) (2026-12-13)

### Añadido

- RAG con citas clicables y modal de fuente ([#63](https://github.com/synapse-ai-hub/synapseForge/pull/63))
- Rerank opcional en RAG ([#63](https://github.com/synapse-ai-hub/synapseForge/pull/63))
- Carga de documentos por tandas con progreso y cancelación ([#63](https://github.com/synapse-ai-hub/synapseForge/pull/63))
- Workflows con grafo, rutas condicionales, `for_each` e inputs Jinja
- Revisión de PR con Actions y revisiones incrementales por push
- Generación de audio, imagen y video desde el chat y los creadores ([#58](https://github.com/synapse-ai-hub/synapseForge/pull/58))
- Entrada de audio y video con transcripción ([#58](https://github.com/synapse-ai-hub/synapseForge/pull/58))
- Proveedores Xiaomi MiMo y Anthropic
- Cuentas múltiples de email con alias ([#56](https://github.com/synapse-ai-hub/synapseForge/pull/56))
- Filtro por fecha y vista previa sin marcar como leído en `check_email`
- Administración de variables de entorno y secretos desde la interfaz
- Visor de trazas con filtros ([#60](https://github.com/synapse-ai-hub/synapseForge/pull/60))
- Feedback por sesión
- Puntos de control para retomar tareas
- Documentos de accesibilidad, conducta, seguridad y contribución

### Cambiado

- Configuración de chat, agentes y recursos por sesión
- Réplica de la UI vía endpoints reales ([#62](https://github.com/synapse-ai-hub/synapseForge/pull/62))
- Adjuntos en los 4 creadores ([#57](https://github.com/synapse-ai-hub/synapseForge/pull/57))
- Adjuntos visibles en línea con borrado en cascada
- Métricas y facturación con vistas por uso y costo
- Plantilla de proyecto regenerada
- Agenda eliminada y unificada en el creador de workflows

### Corregido

- Exposición de detalles técnicos en errores de trazas y RAG
- Adjuntos sin texto, conteo de adjuntos e imágenes en ventana de contexto
- Recarga de adjuntos en historial ([#61](https://github.com/synapse-ai-hub/synapseForge/pull/61))
- Bloques que no cerraban en chat y creadores
- Latencia no registrada en creadores
- Borrado y actualización de proveedores
- Fecha de email en hora local
- Validación de nombres en creadores ([#59](https://github.com/synapse-ai-hub/synapseForge/pull/59))

### Seguridad

- Actualización de dependencias vulnerables
- Claves de proveedor cifradas
- Permisos denegados por defecto

## [0.1.25.dev0](https://github.com/synapse-ai-hub/synapseForge/releases/tag/v0.1.25.dev0) (2026-09-06)

- CLI para crear, ejecutar y distribuir proyectos de agentes
- Agente con llamadas a herramientas y streaming
- Proveedores Ollama, Groq, Google Gemini y OpenRouter
- Herramientas nativas, skills y sub-agentes
- RAG con memoria de largo plazo
- Backend con tareas programadas, Telegram con voz, uso y facturación
- Interfaz de chat, agente, skill, tool y RAG
- Pruebas E2E declarativas
