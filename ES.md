<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png" alt="Logo" width="150">
</p>

---

<h1 align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/forge.png" alt="synapseForge" width="420">
</h1>

---

<p align="center">
  <a href="./LICENSE">
    <img src="https://img.shields.io/badge/license-Apache%202.0-blue.svg" alt="License: Apache 2.0" />
  </a>
  &nbsp;
  <a href="https://link.mercadopago.com.ar/synapseforge">
    <img src="https://github.com/synapse-ai-hub/sources/raw/main/badges/mercadopago-support.svg" alt="Support this project" />
  </a>
</p>

---

<h3 align="center">Forjá agentes. Distribuí inteligencia.</h3>

---

<p align="center">
  Una fábrica open-source para crear, equipar, ejecutar y distribuir agentes de IA autónomos.

---

<p align="center">
  <sub>CLI · Fábrica de Agentes · Distribución</sub>
</p>
</p>

---

```
    FORJAR        EQUIPAR         EJECUTAR       DISTRIBUIR
    ────────────  ──────────────  ─────────────  ─────────────────
    Agentes       Permisos        AgentLoop      Docker
    Skills        Proveedores     Tool calling   App de escritorio
    Tools         Modelos         RAG search     Listo para usar
    Conocimiento  Memoria         Checkpoints
    Workflows     Observabilidad  Streaming SSE
```

---

## ¿Qué es synapseForge?

synapseForge es un forge open-source para IA agéntica y sistemas multi-agente. Definís agentes, skills y workflows, y te da el sistema completo, listo para distribuir como Docker o como app de escritorio.

Dejá de construir la misma infraestructura alrededor de cada agente de IA.

Crear un agente es un problema. Convertirlo en una aplicación usable y distribuible es otro. Con la mayoría de los frameworks armás el runtime y después construís todo alrededor: interfaz, sesiones, modelos, tools, conocimiento y despliegue. Eso se convierte en un proyecto en sí mismo.

synapseForge te da una base open-source para aplicaciones completas de agentes, no solo llamadas a LLMs. Un comando de la CLI genera una app full-stack Python + React con tu marca y el entorno de agentes ya corriendo. Trabajás en comportamiento, lógica, tools, conocimiento y workflows — definidos en Markdown o creados con creadores asistidos por LLM — con sesiones, providers, permisos, memoria, RAG y seguimiento incluidos.

Extendelo con tu código, correlo local, desplegalo con Docker o distribuilo como app de escritorio o paquete portable. Dedicá tu tiempo a la inteligencia, no a la infraestructura.

### Una forja que se extiende a sí misma

Creá agentes, skills, tools y workflows a través de una entrevista asistida por LLM. synapseForge no solo ejecuta agentes — puede crear las capacidades que necesitan.

---

## Cómo funciona

### Vos construís

- **Agentes** — definí roles, permisos y comportamiento en archivos `.md` con frontmatter YAML (`name`, `description`, `permissions`)
- **Skills** — paquetes de conocimiento estructurado con referencias y frontmatter
- **Tools** — nativas (filesystem, web, shell, email) o archivos `.py` externos
- **Colecciones RAG** — subí archivos y páginas web, indexados con embeddings vectoriales
- **Workflows** — DAGs deterministas de nodos agente, tool, RAG y shell definidos en YAML, con `schedule` opcional para tareas programadas

### La forja

La forja transforma esas definiciones en sistemas autónomos.

- **Motor de permisos** — deny-by-default, por agente, con wildcards y grupos
- **Seguridad** — reglas contra prompt injection, fuga de datos y comandos o SQL peligrosos; van en el prompt del router o, con el modelo de decisión habilitado, el modelo de decisión las aplica como guardrail sobre el mensaje del usuario
- **Agent loop** — razonamiento iterativo → tool calling → ejecución → continuación, con streaming SSE
- **Workflows** — ejecución determinista de DAGs iniciada con un botón play: pasos secuenciales, nodos del mismo paso en paralelo, ejecuciones en segundo plano con reintentos, resultados persistidos y notificaciones
- **Memoria** — indexación persistente de conversaciones y recuperación cross-sesión, más preferencias del usuario (`user_memory`): las preferencias explícitas se inyectan en cada turno y se gestionan en Config
- **LLM multi-proveedor** — Ollama (local), providers cloud curados (OpenAI-compatibles + Google + Anthropic nativo)
- **Integración MCP** — conectá servidores de herramientas externos vía Model Context Protocol (stdio, HTTP o SSE); la activación del servidor es global, mientras que los permisos limitan las tools por agente o sesión
- **Scheduler** — workflows con bloque `schedule` que corren en un horario, notifican vía UI y Telegram

### Vos distribuís

```bash
synapseForge init my-project      # scaffolding con GUI (crea ./my-project)
cd my-project
synapseForge run .                # desarrollo local (o correr en el directorio actual)
synapseForge launch -n my-app     # build del zip portable con app de escritorio (.exe + Python embebido)
docker compose up --build -d      # o desplegá con Docker
```

El resultado es una distribución de aplicación autónoma. Elegí la modalidad que te convenga: un contenedor **Docker** (autocontenido o solo backend), o una **app de escritorio entregada como zip portable** (Python embebido + launcher nativo, lista para entregar a cualquiera).

---

## Inicio rápido

> Actualmente disponible en [PyPI](https://pypi.org/project/synapseForge/).

```bash
pip install synapseForge

# Crear un proyecto (GUI interactiva)
synapseForge init my-project
cd my-project

# Iniciar en modo desarrollo
synapseForge run .
```

En el primer inicio, configurá una API key de cualquier proveedor cloud curado (todos con free tier) y presioná **Apply**. Ollama es opcional. La base de conocimiento requiere una key de Google, y las notas de voz requieren una key de Groq.

---

## CLI

`[dir]` / `[path]` siempre es opcional (default: directorio actual). Corré dentro del proyecto o pasá la ruta.

| Comando | Qué hace |
|---------|----------|
| `synapseForge init [dir]` | Crear un proyecto con GUI interactiva (default: directorio actual) |
| `synapseForge launch -p <path> -n <name>` | Construir zip portable con app de escritorio |
| `synapseForge colors [dir]` | Editar colores del proyecto en vivo |
| `synapseForge run [dir]` | Iniciar servidores de desarrollo |
| `synapseForge update [dir]` | Actualizar el proyecto al último template (preserva datos) |

<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/videos/pipeline-es.gif" alt="Pipeline de synapseForge: de pip install a app distribuible" width="100%">
</p>

---

## Arquitectura

### Backend

Aplicación FastAPI con routers REST/SSE. El framework de agentes vive en `backend/agent/`: AgentLoop con tool calling nativo, registro de tools (nativas + externas + MCP), sesiones SQLite, permisos por agente, skills, RAG (ChromaDB) y memoria de largo plazo.

**Tools nativas**: filesystem, web, shell, delegación de tareas, skills, RAG y memoria, email y utilidades de modelos (la lista completa evoluciona — ver docs).

### Workflows

DAGs deterministas definidos como archivos YAML planos (`~/.config/synapseForge/workflows/<nombre>.yaml`). Pasos secuenciales, nodos del mismo paso en paralelo, ejecuciones en segundo plano con reintentos, resultados persistidos y notificaciones. Ver docs para el modelo de ejecución completo.

### Checkpoints y modelo de decisión

Cada tool call se registra en SQLite antes de ejecutarse y se confirma al hacer commit, así un flujo cortado retoma en vez de repetir trabajo. Un modelo de decisión opcional agrega controles de guardrail, respuesta final y trabajo pendiente. Ver docs para detalles.

### Frontend

SPA React/Vite/TypeScript con Tailwind v4 y shadcn/ui. Chat, páginas de creación (skill, tool, agente, workflow), gestión de RAG, docs. Streaming SSE, visualización de tools, indicador de contexto, tareas programadas, uso/facturación, dashboards de métricas y trazas, toggle de Telegram. Ver docs para la guía de usuario.

### Chat por sesión y agentes

Cada sesión guarda su propio destino (Router o un agente), proveedor, modelo, parámetros y recursos. Los agentes directos usan sus permisos del YAML salvo que la sesión los sobreescriba. Ver docs para la guía de sesiones y Recursos.

### Proveedores

| Proveedor | Tipo | Notas |
|-----------|------|-------|
| Ollama | Local | Opcional, requiere instalación local; figura solo mientras está corriendo |
| Google | Cloud | Modelos Gemini + embeddings de RAG; free tier |
| Anthropic | Cloud | API nativa; free tier |
| OpenAI-compatibles | Cloud | Groq, OpenRouter, OpenAI, DeepSeek, xAI, Together AI, Fireworks AI, Cerebras, Mistral AI, Perplexity, Meta, Moonshot AI, Zhipu AI, Alibaba; free tiers |

Los providers cloud están curados en la app: cada API key se valida en vivo y se guarda encriptada en SQLite. No se necesitan variables de entorno. Los modelos vienen del catálogo models.dev cacheado en SQLite.

### Salida multimedia

Los modelos de texto ofrecen salida **Texto** o **JSON**; los modelos de imagen, audio y video generan su modalidad inline en el chat y Telegram. Ver docs para opciones de voz y formatos.

### Cuentas de mail

Múltiples cuentas IMAP/SMTP encriptadas en SQLite. Autodetección por dominio (ISPDB de Thunderbird → autoconfig → MX → sondeo de puertos) cacheada por dominio. Tools `check_email` / `send_email` con selector `account`.

### Base de conocimiento (RAG)

ChromaDB con embeddings de Gemini (`gemini-embedding-2`, 3072 dims) vía el proveedor Google. Chunking de texto por defecto: 500 caracteres con 60 de overlap; imágenes = 1 chunk, videos = segmentos de 30s. Requiere una key de Google.

### Telegram

Control remoto del agente. Mandá mensajes, cambiá modelos, creá skills/tools, administrá tareas programadas — todo vía Telegram. El bot conecta al mismo flujo de chat que usa el frontend. Las imágenes generadas llegan como fotos, el audio y el video como adjuntos; `/archivo` pide un archivo generado por nombre (sin rutas del servidor).

### Tareas programadas

Una tarea programada es un workflow cuyo YAML tiene un bloque `schedule` (hora `HH:MM` + días de la semana). Las tareas se crean con el creador de workflows — desde la Agenda del header (nombre, descripción, horarios y los recursos que va a usar el workflow) o con `/agendar` en Telegram — y corren en el motor de workflows como cualquier ejecución (reintentos, juez, notificaciones). El panel de Agenda también edita horarios, ejecuta tareas con play, las cancela y las elimina (workflow + ejecuciones + notificaciones). El backend revisa cada 20 segundos si hay horarios que coinciden con el minuto actual; se usa la zona horaria del sistema, sin configuración.

### Uso y facturación

En el header hay dos botones: **Uso** y **Facturación**, con los datos del mes.

**Uso** muestra el consumo del mes: solicitudes, tokens totales, gasto en USD y el desglose de tokens de entrada y salida, más el detalle por proveedor y los límites configurados.

**Facturación** muestra el gasto del mes por proveedor y modelo, con filtros por proveedor y modelo. Por cada modelo ves los tokens de entrada y salida con su tarifa y su costo, el costo total y la cantidad de solicitudes. También permite configurar límites de gasto por proveedor o por modelo: si se alcanza un límite, las solicitudes se bloquean hasta aumentarlo.

Se registra toda la actividad con modelos cloud: chat, tools, creadores, agenda, embeddings y transcripciones. Las generaciones de imagen, audio y video también se registran (cantidad de solicitudes), sin costo de tokens. Los modelos locales (Ollama) no tienen costo y no se contabilizan.

---

## Estructura del proyecto

```plaintext
synapseForge/
├─ synapseforge/              # CLI + GUIs tkinter
├─ pipeline/                  # Pipelines init / update / launch + template.zip
├─ backend/                   # FastAPI + Framework de Agentes
│  ├─ agent/                  #   Agente, loop, llamadas al LLM, tools, sesiones, permisos
│  ├─ routes/                 #   Endpoints API, un módulo por tema
│  └─ telegram/               #   Bot de Telegram (polling, dispatch, comandos)
├─ frontend/                  # SPA React/Vite/TypeScript
├─ config/                    # Valores de los placeholders del proyecto (replace.json)
├─ src/                       # Assets del template (logo de la empresa, README del proyecto)
├─ store/                     # Store de skills y tools
├─ .commands/                 # Comandos de desarrollo (sync, push, template, test)
├─ on_boarding/               # Guías para contribuir y flujo de Git
├─ tests/                     # Suites E2E declarativas (YAML) y tests unitarios
├─ evals/                     # Evals de creadores (agentes, skills, tools, workflows)
└─ pyproject.toml             # Config del paquete
```

`pipeline/template.zip` es el template de proyecto que descargan `synapseForge init` y `synapseForge update`. Se regenera desde `backend/` y `frontend/` (sin `node_modules`, `__pycache__` ni la base de datos local) con el comando rápido `template`.

---

## Configuración del usuario

```plaintext
~/.config/synapseForge/
├─ skills/            # Skills instalados
├─ tools/             # Tools custom (.py)
├─ agents/            # Definiciones de agentes (.md)
├─ workflows/         # Workflows deterministas (<nombre>.yaml)
├─ knowledge/         # Colecciones RAG (ChromaDB)
├─ mcp.json           # Servidores MCP
└─ .secret_key        # Clave que cifra las API keys guardadas (se genera sola)
```

---

## Testing

Suite E2E declarativa en `tests/e2e/`. Escenarios YAML que manejan el backend real — chat vía SSE, llamadas API directas — validando contratos y estructura.

Evals de creadores en `evals/` (agentes, skills, tools, workflows) con datasets fijos y runner con navegador real — ver `evals/README.md`.

```bash
python -m tests.e2e.runner                # todos los escenarios
python -m tests.e2e.runner --only rag     # filtrar por nombre
```

Otras suites:

```bash
python -m tests.workflows.runner          # validación y ejecución de workflows (backend corriendo)
python -m tests.checkpoints.runner        # checkpoints contra la agent.db real (backend + LLM)
pytest tests/frontier                     # tests unitarios de checkpoints
pytest tests/prompts                      # prompts Jinja, formato de permisos y reglas de seguridad
pytest tests/mcp                          # servidores MCP por stdio, HTTP y SSE, e interruptor de servidores
pytest tests/loop                         # salidas tempranas del loop del agente
pytest tests/feedback                     # 👍/👎 sobre las respuestas
python -m tests.decisor.decision_cli      # modelo de decisión, corrida manual
```

---

## Docker

Desplegá la app como contenedor. Hay dos targets disponibles en `docker-compose.yml`:

- **`app`** — autocontenido: compila el frontend y lo sirve desde el backend en un solo contenedor.
- **`backend`** — solo backend, para despliegues separados (ej. ACI).

```bash
docker compose up --build -d
# App en http://localhost:8080
```

---

## Tech Stack

[![Python](https://github.com/synapse-ai-hub/sources/raw/main/badges/python.svg)](https://www.python.org/)
[![FastAPI](https://github.com/synapse-ai-hub/sources/raw/main/badges/fastapi.svg)](https://fastapi.tiangolo.com/)
[![SQLite](https://github.com/synapse-ai-hub/sources/raw/main/badges/sqlite.svg)](https://www.sqlite.org/)
[![ChromaDB](https://github.com/synapse-ai-hub/sources/raw/main/badges/chromadb.svg)](https://www.trychroma.com/)
[![React](https://github.com/synapse-ai-hub/sources/raw/main/badges/react.svg)](https://react.dev/)
[![TypeScript](https://github.com/synapse-ai-hub/sources/raw/main/badges/typescript.svg)](https://www.typescriptlang.org/)
[![Vite](https://github.com/synapse-ai-hub/sources/raw/main/badges/vite.svg)](https://vite.dev/)
[![Tailwind](https://github.com/synapse-ai-hub/sources/raw/main/badges/tailwind.svg)](https://tailwindcss.com/)
[![shadcn/ui](https://img.shields.io/badge/shadcn%2Fui-UI-555?labelColor=d0d4dc&logo=shadcnui&logoColor=111)](https://ui.shadcn.com/)
[![Node.js](https://github.com/synapse-ai-hub/sources/raw/main/badges/nodejs.svg)](https://nodejs.org/)
[![PyInstaller](https://github.com/synapse-ai-hub/sources/raw/main/badges/pyinstaller.svg)](https://pyinstaller.org/)
[![Docker](https://github.com/synapse-ai-hub/sources/raw/main/badges/docker.svg)](https://www.docker.com/)
[![Telegram](https://github.com/synapse-ai-hub/sources/raw/main/badges/telegram.svg)](https://telegram.org/)
[![PyPI](https://github.com/synapse-ai-hub/sources/raw/main/badges/pypi.svg)](https://pypi.org/)
[![Groq](https://github.com/synapse-ai-hub/sources/raw/main/badges/groq.svg)](https://groq.com/)
[![Google Gemini](https://github.com/synapse-ai-hub/sources/raw/main/badges/gemini.svg)](https://ai.google.dev/)
[![Anthropic](https://github.com/synapse-ai-hub/sources/raw/main/badges/anthropic.svg)](https://www.anthropic.com/)
[![OpenRouter](https://github.com/synapse-ai-hub/sources/raw/main/badges/openrouter.svg)](https://openrouter.ai/)
[![Ollama](https://img.shields.io/badge/Ollama-Local-555?labelColor=d0d4dc&logo=ollama&logoColor=111)](https://ollama.com/)

---

## Apoyá este proyecto

synapseForge es free y open source. Si te resulta útil, considerá apoyar su desarrollo con una [donación vía Mercado Pago](https://link.mercadopago.com.ar/synapseforge).

---

## Licencia

Este proyecto está licenciado bajo los términos especificados en el archivo [LICENSE](./LICENSE).

---

Copyright (c) 2026 SYNAPSE AI SAS

---

*The forge is heating up...*
