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

<h3 align="center">Forge agents. Ship intelligence.</h3>

---

<p align="center">
  An open-source forge for creating, equipping, running and shipping autonomous AI agents.

---

<p align="center">
  <sub>CLI · Agent Factory · Distribution</sub>
</p>
</p>

---

```
    FORGE             EQUIP             RUN              SHIP
    ─────             ─────             ───              ────
    Agents            Permissions       AgentLoop        Docker
    Skills            Providers         Tool calling     Desktop (.zip)
    Tools             Models            RAG search       Ready to ship
    Knowledge         Memory            Checkpoints
    Workflows         Observability     Streaming SSE
```

---

## What is synapseForge?

synapseForge is an open-source forge for agentic AI and multi-agent systems. You define agents, skills and workflows, and it gives you the complete system, ready to ship as Docker or a desktop app.

Stop building the same infrastructure around every AI agent.

Building an agent is one problem. Turning it into a usable and distributable application is another. With most frameworks you assemble the runtime and then build everything around it: interface, sessions, models, tools, knowledge and deployment. That becomes a project of its own.

synapseForge gives you an open-source foundation for complete agent applications, not just LLM calls. One CLI command scaffolds a branded full-stack Python + React app with the agent environment already running. You work on behavior, logic, tools, knowledge and workflows — defined in Markdown or built through LLM-assisted creators — with sessions, providers, permissions, memory, RAG and tracking included.

Extend it with your code, run locally, deploy with Docker or distribute as desktop or portable package. Spend time on intelligence, not infrastructure.

### A forge that can extend itself

Create agents, skills, tools and workflows through an LLM-assisted interview. synapseForge doesn't just run agents — it can create the capabilities they need.

---

## How it works

### You build

- **Agents** — define roles, permissions and behavior in `.md` files with YAML frontmatter (`name`, `description`, `permissions`)
- **Skills** — structured knowledge packages with references and frontmatter
- **Tools** — native (filesystem, web, shell, email) or external `.py` files
- **RAG collections** — upload files and web pages, indexed with vector embeddings
- **Workflows** — deterministic DAGs of agent, tool, RAG and shell nodes defined in YAML, with optional `schedule` for scheduled tasks

### The Forge

The Forge turns those definitions into autonomous systems.

- **Permission engine** — deny-by-default, per-agent, with wildcards and groups
- **Security** — rules against prompt injection, data leaks and dangerous commands or SQL; they go in the router prompt or, with the decision model enabled, the decision model enforces them as a guardrail on the user message
- **Agent loop** — iterative reasoning → tool calling → execution → continuation, with streaming SSE
- **Workflows** — deterministic DAG execution started with a play button: sequential steps, same-step nodes in parallel, background runs with retries, persisted results and notifications
- **Memory** — persistent conversation indexing and cross-session retrieval, plus user preferences (`user_memory`): explicit preferences are injected into every turn and managed in Config
- **Multi-provider LLM** — Ollama (local), curated cloud providers (OpenAI-compatible + Google + Anthropic native)
- **MCP integration** — connect external tool servers via the Model Context Protocol (stdio, HTTP or SSE); server activation is global, while permissions limit tools per agent or session
- **Scheduler** — workflows with a `schedule` block run on a schedule, notify via UI and Telegram

### You ship

```bash
synapseForge init my-project      # scaffold with GUI (creates ./my-project)
cd my-project
synapseForge run .                # develop locally (or run in current dir)
synapseForge launch -n my-app     # build portable zip with desktop app (.exe + embedded Python)
docker compose up --build -d      # or deploy with Docker
```

The result is a self-contained application distribution. Choose the modality that fits: a **Docker** container (autocontained or backend-only), or a **desktop app delivered as portable zip** (embedded Python + native launcher, ready to hand to anyone).

---

## Quick start

> Currently available on [PyPI](https://pypi.org/project/synapseForge/).

```bash
pip install synapseForge

# Create a project (interactive GUI)
synapseForge init my-project
cd my-project

# Start in development mode
synapseForge run .
```

On first launch, configure an API key from any curated cloud provider (all offer free tiers) and press **Apply**. Ollama is optional. The knowledge base requires a Google key, and voice notes require a Groq key.

---

## CLI

`[dir]` / `[path]` is always optional (default: current directory). Run inside the project or pass the path.

| Command | What it does |
|---------|-------------|
| `synapseForge init [dir]` | Create a project with interactive GUI (default: current dir) |
| `synapseForge launch -p <path> -n <name>` | Build portable zip with desktop app |
| `synapseForge colors [dir]` | Edit project colors live |
| `synapseForge run [dir]` | Start development servers |
| `synapseForge update [dir]` | Update project to latest template (preserves data) |

<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/videos/pipeline-en.gif" alt="synapseForge pipeline: from pip install to distributable app" width="100%">
</p>

---

## Architecture

### Backend

FastAPI application with REST/SSE routers. The agent framework lives in `backend/agent/`: AgentLoop with native tool calling, tools registry (native + external + MCP), SQLite sessions, per-agent permissions, skills, RAG (ChromaDB) and long-term memory.

**Native tools**: filesystem, web, shell, task delegation, skills, RAG and memory, email and model utilities (full list evolves — see docs).

### Workflows

Deterministic DAGs defined as flat YAML files (`~/.config/synapseForge/workflows/<name>.yaml`). Sequential steps, same-step nodes in parallel, background runs with retries, persisted results and notifications. See docs for full execution model.

### Checkpoints and decision model

Every tool call is recorded in SQLite before it runs and confirmed on commit, so a cut flow resumes instead of repeating work. An optional decision model adds guardrail, final-answer and pending-work checks. See docs for details.

### Frontend

React/Vite/TypeScript SPA with Tailwind v4 and shadcn/ui. Chat, creation pages (skill, tool, agent, workflow), RAG management, docs. SSE streaming, tool visualization, context gauge, scheduled tasks, usage/billing, metrics and trace dashboards, Telegram toggle. See docs for user guide.

### Per-session chat and agents

Each session stores its own target (Router or an agent), provider, model, parameters and resources. Direct agents use their YAML permissions unless the session overrides them. See docs for session and Resources guide.

### Providers

| Provider | Type | Notes |
|----------|------|-------|
| Ollama | Local | Optional, requires local install; listed only while running |
| Google | Cloud | Gemini models + RAG embeddings; free tier |
| Anthropic | Cloud | Native API; free tier |
| OpenAI-compatible | Cloud | Groq, OpenRouter, OpenAI, DeepSeek, xAI, Together AI, Fireworks AI, Cerebras, Mistral AI, Perplexity, Meta, Moonshot AI, Zhipu AI, Alibaba; free tiers |

Cloud providers are curated in-app: each API key is validated live and stored encrypted in SQLite. No environment variables needed. Models come from the models.dev catalog cached in SQLite.

### Multimedia output

Text models offer **Text** or **JSON** output; image, audio and video models generate their modality inline in chat and Telegram. See docs for voice options and formats.

### Email accounts

Multiple IMAP/SMTP accounts encrypted in SQLite. Auto-detection per domain (Thunderbird ISPDB → autoconfig → MX → port probing) cached per domain. Tools `check_email` / `send_email` with `account` selector.

### Knowledge base (RAG)

ChromaDB with Gemini embeddings (`gemini-embedding-2`, 3072 dims) via the Google provider. Text chunking defaults: 500 chars with 60 overlap; images = 1 chunk, videos = 30s segments. Requires a Google key.

### Telegram

Remote control for the agent. Send messages, switch models, create skills/tools, manage scheduled tasks — all through Telegram. The bot bridges to the same chat flow the frontend uses. Generated images arrive as photos, audio and video as attachments; `/archivo` requests a generated file by name (no server paths).

### Scheduled tasks

A scheduled task is a workflow whose YAML has a `schedule` block (time `HH:MM` + weekdays). Tasks are created with the workflow creator — from the header Agenda (name, description, schedules and the resources the workflow will use) or with `/agendar` on Telegram — and run in the workflow engine like any run (retries, judge, notifications). The Agenda panel also edits schedules, runs tasks with play, cancels them and deletes them (workflow + runs + notifications). The backend checks every 20 seconds for schedules matching the current minute; the system timezone is used, with no configuration.

### Usage and billing

The header has two buttons: **Usage** and **Billing**, with the current month's data.

**Usage** shows the month's consumption: requests, total tokens, spend in USD and the input/output token breakdown, plus per-provider detail and configured limits.

**Billing** shows the month's spend per provider and model, with provider and model filters. Each model shows input and output tokens with their rate and cost, total cost and request count. It also configures spend limits per provider or model: when a limit is reached, requests are blocked until it is raised.

All cloud model activity is tracked: chat, tools, creators, agenda, embeddings and transcriptions. Image, audio and video generations are also recorded (request counts) with zero token cost. Local models (Ollama) have no cost and are not counted.

---

## Project structure

```plaintext
synapseForge/
├─ synapseforge/              # CLI + tkinter GUIs
├─ pipeline/                  # init / update / launch pipelines + template.zip
├─ backend/                   # FastAPI + Agent Framework
│  ├─ agent/                  #   Agent, loop, LLM calls, tools, sessions, permissions
│  ├─ routes/                 #   API endpoints, one module per topic
│  └─ telegram/               #   Telegram bot (polling, dispatch, commands)
├─ frontend/                  # React/Vite/TypeScript SPA
├─ config/                    # Project placeholder values (replace.json)
├─ src/                       # Template assets (company logo, project README template)
├─ store/                     # Skills and tools store
├─ .commands/                 # Local dev commands (sync, push, template, test)
├─ on_boarding/               # Contributor guides and Git workflow
├─ tests/                     # Declarative E2E suites (YAML) and unit tests
├─ evals/                     # Creator evals (agents, skills, tools, workflows)
└─ pyproject.toml             # Package config
```

`pipeline/template.zip` is the project template that `synapseForge init` and `synapseForge update` download. It is regenerated from `backend/` and `frontend/` (without `node_modules`, `__pycache__` or the local database) with the `template` quick command.

---

## User configuration

```plaintext
~/.config/synapseForge/
├─ skills/            # Installed skills
├─ tools/             # Custom tools (.py)
├─ agents/            # Agent definitions (.md)
├─ workflows/         # Deterministic workflows (<name>.yaml)
├─ knowledge/         # RAG collections (ChromaDB)
├─ mcp.json           # MCP servers
└─ .secret_key        # Key that encrypts the stored API keys (generated)
```

---

## Testing

Declarative E2E suite in `tests/e2e/`. YAML scenarios drive the real backend — chat via SSE, direct API calls — asserting on contracts and structure.

Creator evals in `evals/` (agents, skills, tools, workflows) with fixed datasets and real-browser runner — see `evals/README.md`.

```bash
python -m tests.e2e.runner                # all scenarios
python -m tests.e2e.runner --only rag     # filter by name
```

Other suites:

```bash
python -m tests.workflows.runner          # workflow validation and execution (running backend)
python -m tests.checkpoints.runner        # checkpoints against the real agent.db (running backend + LLM)
pytest tests/frontier                     # checkpoint unit tests
pytest tests/prompts                      # Jinja prompts, permission format and security rules
pytest tests/mcp                          # MCP servers over stdio, HTTP and SSE, and the on/off switch
pytest tests/loop                         # early exits of the agent loop
pytest tests/feedback                     # thumbs up / down on answers
python -m tests.decisor.decision_cli      # decision model, manual run
```

---

## Docker

Deploy the app as a container. Two targets are available in `docker-compose.yml`:

- **`app`** — autocontained: builds the frontend and serves it from the backend in a single container.
- **`backend`** — backend only, for separated deployments (e.g. ACI).

```bash
docker compose up --build -d
# App at http://localhost:8080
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

## Support this project

synapseForge is free and open source. If you find it useful, consider supporting its development with a [donation via Mercado Pago](https://link.mercadopago.com.ar/synapseforge).

---

## License

This project is licensed under the terms specified in the [LICENSE](./LICENSE) file.

---

Copyright (c) 2026 SYNAPSE AI SAS

---

*The forge is heating up...*
