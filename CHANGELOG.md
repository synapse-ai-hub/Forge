<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png" alt="Logo" width="150">
</p>

---

<h1 align="center">synapseForge — Registro de cambios</h1>

---

## [0.1.3.dev1](https://github.com/synapse-ai-hub/synapseForge/compare/v0.1.3.dev0...v0.1.3.dev1) (2026-12-29)

### Añadido

- Gobernanza de licencias de terceros: `THIRD_PARTY_NOTICES.md` generado y verificado (dependencias directas por scope runtime/build/dev, versiones exactas desde `package-lock.json` en Node), con CI bloqueante (`--strict` + chequeo de drift contra manifiestos y contra `template/`)
- Clasificador de licencias SPDX real: paréntesis y precedencia `AND`/`OR`, excepciones `WITH` acotadas, matching por palabra completa (sin falsos positivos por substring), reintentos de red en las consultas a PyPI/npm
- Distribuciones con bundle legal completo: el zip de Forge y la imagen Docker incluyen `LICENSE`, `NOTICE`, el inventario y `THIRD_PARTY_LICENSES/` con los textos completos de todo lo shipeado (directas y transitivas, desde el árbol instalado) más `sbom.cdx.json` (CycloneDX); el build falla ante transitivas con copyleft fuerte, con la excepción documentada de `html2text` (GPL-3.0, vía markitdown) con textos y oferta de fuente
- Recolección de licencias de PDFium: se incluyen todos los textos bajo `dist-info/licenses/` (`BUILD_LICENSES/` y `LICENSES/`)
- `docker/collect_licenses.py`: genera el mismo bundle legal y SBOM dentro de la imagen (incluido el merge del frontend en el target autocontenido)
- `MANIFEST.in`: el sdist de PyPI incluye `LICENSE`, `NOTICE` y `THIRD_PARTY_NOTICES.md`
- Tests de licencias en `tests/licenses/` (clasificador, deduplicación con fuentes, drift de template y colectores de artefacto)

### Corregido

- Reasoning: vuelve el `default` para modelos que no exponen default en models.dev
- Activación/desactivación de shell con skills de documentos
- `LICENSE`: apéndice de copyright decía `SYNASPE AI SAS`; corregido a `SYNAPSE AI SAS`
- La copia limpia del backend en Forge ya no descarta archivos `LICENSE`/`NOTICE` dentro de `node_modules` al filtrar `.md`/`.txt`
- La imagen Docker ahora incluye las licencias y el inventario de terceros (antes solo el zip los llevaba)
- Notas de licencias especiales reescritas y verificadas contra código: libvips se transporta (obligaciones LGPL, DLL reemplazable y oferta de fuente), PyInstaller como build tool con Bootloader-exception, PDFium en `dist-info/licenses/`, y herramientas externas efectivamente invocadas desde código (LibreOffice, Tesseract, Poppler); pandoc ya no se lista como invocado por el producto

### Cambiado

- `NOTICE` reducido a autoría, licencia del producto y notas especiales; el inventario completo se movió a `THIRD_PARTY_NOTICES.md` (generado, no editable a mano)
- Dependencias separadas por scope: `requirements.txt` (runtime) y `requirements-dev.txt` (pytest/playwright, solo desarrollo); `synapseForge init` y `update` instalan ambos, mientras que el zip y Docker solo instalan el de runtime — pytest, playwright y PyInstaller ya no se shippean en el Python embebido
- Template regenerado (`pipeline/template.zip`): `NOTICE` nuevo con tags, ambos requirements, `THIRD_PARTY_NOTICES.md`, `Dockerfile` con bundle de licencias, `docker/collect_licenses.py` y `.dockerignore`
- Versión `0.1.3.dev0` → `0.1.3.dev1`

---

## [0.1.3.dev0](https://github.com/synapse-ai-hub/synapseForge/compare/v0.1.25.dev3...0.1.3.dev0) (2026-12-28)

### Añadido

- Cuatro nuevas skills de documentos: docx, pdf, pptx y xlsx con capacidades de creación y manipulación completas
- Creador de templates de documentos por tipo con interfaz propia y selección por agente/sesión ([#64](https://github.com/synapse-ai-hub/synapseForge/pull/64))
- RAG como tool automática con parámetros YAML y habilidad/reference
- System de resumen: porcentaje automático, indicador de frustración, inclusión en traces, botón de porcentaje en auto, y modal de cancelación con conservación de respuesta parcial
- Preferencias de usuario: inyección en prompts de subagentes, área de texto multilínea, formato y tamaño consistente con modales de referencia, sección MANDATORY de correcciones repetidas
- UI: botón de copiar en mensajes de usuario, selector de máximo de iteraciones, max_tokens, vinculación de URL en referencias
- Probar habilidades y tests de skills integrados en pipeline

### Corregido

- Verificación de licencias y archivo NOTICE en pipeline de CI
- Remoción de mención de PyMuPDF de guía
- Cambio de dependencias por licencia: markown, skills y requirements (eliminación de duplicados y no usadas)
- Actualización de packages node y límite de iteraciones por turno
- Inputs editables: porcentaje de resumen y ventana de contexto/iteraciones máximas
- Sufijo de cancelación en runtime al terminar el stream
- Frontend: index servido con no-cache para evitar bundles viejos
- Resumen siempre en contexto con los últimos n-1 turnos
- Cierre de bloques en chat y creadores para todos los proveedores
- Latencia no registrada en creadores
- Borrado y actualización de proveedores
- Fecha de email en hora local
- Validación de nombres en creadores
- Bloques que no cerraban en chat y creadores
- Tokens de tools en la fila del mensaje (traza)
- Error de LLM: solo se guarda y muestra mensaje amigable, nunca parcial
- Tool para cargar skills de documentos
- Colapsables no se cierran al arrastrar selección
- Rag: reasoning en UI = valor enviado al backend
- Rag: una consulta por llamada pasa a sección MANDATORY
- Rag: regla de una consulta por llamada en rag/search_memory/search_help y prompt en search_memory
- Rag: usage de tokens de las tools llega a la fila del mensaje (traza)
- Rag: ante error de LLM se guarda y muestra solo el mensaje amigable, nunca el parcial
- Rate limits en rag con capa gratis de embeddings y modal de referencias URL
- Mover botones de resumen fuera del desplegable
- Borrado de DB vectorial y referencias al borrar sesión
- Scroll al cargar conversaciones
- Visualización de tools de MCPs
- Bloqueo de resumen en sesión nueva sin mensajes
- Enlaces en referencias URL
- Colapsables no se cierran al arrastrar seleccionando (duplicate fix)
- Lógica de guardado de preferencias cuando usuario muestra frustración
- Guardar_preferencias va antes de agentes en subagent_prompt, igual que en system_prompt
- guardar_preferencias.jinja incluida en subagent_prompt.jinja
- Rag.jinja versión 0.0.2 (2026-12-23)

### Cambiado

- Actualización de diccionario de datos y diagrama E/R
- Regeneración de template de proyecto (3 actualizaciones desde dev3)
- Eliminación de tool docs_create por refactor
- Refactor: cambios de templates de documentos de Jinja a YAML
- Habilidades de documentos como seed + auto-activación por tool
- Pipeline de instalación y launch, requirements y Docker modificados
- Configuración de chat, agentes y recursos por sesión
- Réplica de la UI vía endpoints reales
- Adjuntos en los 4 creadores y visibles en línea con borrado en cascada
- Métricas y facturación con vistas por uso y costo
- Agenda eliminada y unificada en el creador de workflows

### Seguridad

- Actualización de dependencias vulnerables
- Claves de proveedor cifradas
- Permisos denegados por defecto

---

## [0.1.25.dev3](https://github.com/synapse-ai-hub/synapseForge/compare/v0.1.25.dev2...v0.1.25.dev3) (2026-12-17)

### Añadido

- Comando `/agent` en el textarea del chat para seleccionar el agente activo (Router o un agente) sin salir de la conversación
- Descarga de conversaciones como Markdown desde la pestaña de sesiones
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
